"""The downloader: one worker thread per peer, all filling the same file."""
import argparse
import hashlib
import os
import threading
import time

from . import manifest as mf
from .peer import ChunkStore, Peer, parse_addr
from .protocol import ask, connect, recv_msg, send_msg
from .scheduler import DONE, WAIT, Scheduler


class DownloadError(Exception):
    pass


class BadChunk(Exception):
    """The peer answered, but the data does not match its SHA-256."""


def fetch_chunk(sock, manifest, index):
    """Ask one peer for one chunk and check it. Used by both versions."""
    send_msg(sock, {"type": "get", "file_id": manifest["file_id"], "index": index})
    head, data = recv_msg(sock)
    if head.get("type") != "chunk" or head.get("index") != index:
        raise ConnectionError(f"peer cannot give chunk {index}")
    if hashlib.sha256(data).hexdigest() != manifest["hashes"][index]:
        raise BadChunk(index)
    return data


def make_empty(path, size):
    """Create the file at full size so that any chunk can be written any time."""
    with open(path, "wb") as f:
        f.truncate(size)


def serial_download(manifest, addr, out):
    """Serial baseline: one peer, one connection, one chunk after another.

    No threads, no queue and no locks. Returns the time in seconds.
    """
    make_empty(out, manifest["size"])
    start = time.perf_counter()
    with connect(addr) as sock, open(out, "r+b", buffering=0) as f:
        for i in range(len(manifest["hashes"])):
            data = fetch_chunk(sock, manifest, i)
            f.seek(i * manifest["chunk_size"])
            f.write(data)
    return time.perf_counter() - start


class Downloader:
    """Parallel version: one thread per peer, chunks handed out by Scheduler.

    peers    fixed list of (host, port); or leave empty and give a tracker,
             then peers that appear during the download are used as well
    policy   "dynamic" or "static" (see scheduler.py)
    share    also upload the finished chunks to others while downloading
    """

    MAX_FAILS = 3                      # failures in a row before we drop a peer
    PEER_TIMEOUT = 5.0                 # a silent peer counts as failed after this
    RETRY_PEER_AFTER = 2.0             # do not hammer a peer that just failed

    def __init__(self, manifest, out, peers=(), tracker=None, max_peers=0,
                 policy="dynamic", share=False, host="127.0.0.1", patience=10.0,
                 on_event=None):
        mf.check(manifest)
        self.manifest = manifest
        self.out = out
        self.first_peers = [tuple(p) for p in peers]
        self.tracker = tracker
        self.max_peers = max_peers
        self.patience = patience
        self.on_event = on_event
        # When sharing, take chunks in random order. If every downloader took
        # 0, 1, 2, ... they would all hold the same chunks and have nothing to
        # give each other.
        self.sched = Scheduler(len(manifest["hashes"]), self.first_peers, policy,
                               shuffle=share)
        self.store = ChunkStore(out + ".part", manifest, complete=False)
        self.server = (Peer(self.store, host, 0, tracker) if share else None)
        self.workers = {}              # addr -> thread
        self.left_at = {}              # addr -> when its worker gave up
        self.banned = set()
        self.log = []                  # (time, event, addr, chunk)
        self.seconds = None
        self.start_time = None

    # ---- called by worker threads -------------------------------------------
    def _event(self, kind, addr, index=None):
        item = (time.perf_counter() - self.start_time, kind, addr, index)
        self.log.append(item)          # list.append is atomic in CPython
        if self.on_event:
            self.on_event(*item)

    def _ask_have(self, sock):
        """Which chunks does this peer hold? None means all of them."""
        send_msg(sock, {"type": "have", "file_id": self.manifest["file_id"]})
        head, _ = recv_msg(sock)
        if head.get("type") != "have":
            raise ConnectionError("peer does not share this file")
        have = set(head["chunks"])
        return None if len(have) == self.sched.total else have

    def _session(self, addr):
        """One connection to one peer. Returns when the download is over."""
        with connect(addr, self.PEER_TIMEOUT) as sock, \
                open(self.store.path, "r+b", buffering=0) as f:
            have = self._ask_have(sock)
            while True:
                i = self.sched.take(addr, have)
                if i is DONE:
                    return
                if i is WAIT:
                    if have is not None:       # it may hold more chunks by now
                        have = self._ask_have(sock)
                    continue
                self._event("start", addr, i)
                try:
                    data = fetch_chunk(sock, self.manifest, i)
                    # Each worker has its own file handle and each chunk its own
                    # byte range, so writes never overlap and need no lock.
                    f.seek(i * self.manifest["chunk_size"])
                    f.write(data)
                except Exception as e:
                    self.sched.give_back(i)
                    self._event("bad" if isinstance(e, BadChunk) else "lost", addr, i)
                    raise
                self.store.mark(i)
                self._event("done", addr, i)
                self.sched.complete(i)
                self.fails[addr] = 0

    def _worker(self, addr):
        self.fails[addr] = 0
        self._event("join", addr)
        while self.fails[addr] < self.MAX_FAILS:
            try:
                self._session(addr)
                break
            except BadChunk:
                self.banned.add(addr)          # it sends wrong data: never again
                break
            except OSError:
                self.fails[addr] += 1
                if self.sched.is_finished():
                    break
                time.sleep(0.05 * self.fails[addr])
        else:
            self._event("dropped", addr)
        if addr in self.banned:
            self._event("banned", addr)
        self.sched.worker_left(addr)
        self.left_at[addr] = time.monotonic()

    # ---- called by the main thread ------------------------------------------
    def _add(self, addr):
        alive = sum(t.is_alive() for t in self.workers.values())
        old = self.workers.get(addr)
        recent = time.monotonic() - self.left_at.get(addr, -1e9) < self.RETRY_PEER_AFTER
        if (addr in self.banned or recent or (old and old.is_alive())
                or (self.max_peers and alive >= self.max_peers)
                or (self.server and addr[1] == self.server.port)):
            return
        t = threading.Thread(target=self._worker, args=(addr,), daemon=True)
        self.workers[addr] = t
        t.start()

    def _discover(self):
        try:
            reply = ask(self.tracker, {"type": "find", "name": self.manifest["file_id"]})
        except OSError:
            return                     # tracker down: carry on with known peers
        for addr in reply.get("peers", []):
            self._add(tuple(addr))

    def run(self):
        """Download the file. Returns the time taken in seconds."""
        make_empty(self.store.path, self.manifest["size"])
        self.fails = {}
        self.start_time = time.perf_counter()
        if self.server:
            self.server.start()
        for addr in self.first_peers:
            self._add(addr)
        alone_since = None
        next_poll = 0.0
        while not self.sched.is_finished():
            if self.tracker and time.monotonic() >= next_poll:
                self._discover()
                next_poll = time.monotonic() + 1.0
            if any(t.is_alive() for t in self.workers.values()):
                alone_since = None
            else:
                alone_since = alone_since or time.monotonic()
                waited = time.monotonic() - alone_since
                if not self.tracker or waited > self.patience:
                    self.sched.stop()
                    raise DownloadError(
                        f"no working peer left, {self.sched.finished} of "
                        f"{self.sched.total} chunks received")
            with self.sched.cond:      # woken at once when the last chunk lands
                if not self.sched.is_finished():
                    self.sched.cond.wait(0.2)
        self.seconds = time.perf_counter() - self.start_time
        for t in self.workers.values():
            t.join(timeout=2)
        self._finish_file()
        return self.seconds

    def _finish_file(self):
        for attempt in range(20):
            try:
                os.replace(self.store.path, self.out)
                break
            except PermissionError:    # Windows: someone is reading it right now
                if attempt == 19:
                    raise
                time.sleep(0.05)
        self.store.path = self.out

    def chunks_per_peer(self):
        count = {}
        for _, kind, addr, _ in self.log:
            if kind == "done":
                count[addr] = count.get(addr, 0) + 1
        return count


def main():
    ap = argparse.ArgumentParser(description="Download a file from all its peers")
    ap.add_argument("name", help="file name or file id")
    ap.add_argument("--tracker", default="127.0.0.1:9000")
    ap.add_argument("--out", default="downloads")
    ap.add_argument("--max-peers", type=int, default=0, help="0 = use every peer")
    ap.add_argument("--serial", action="store_true", help="use the serial baseline")
    ap.add_argument("--share", action="store_true", help="upload while downloading, "
                    "and keep sharing afterwards")
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to share on the LAN")
    a = ap.parse_args()

    tracker = parse_addr(a.tracker)
    reply = ask(tracker, {"type": "find", "name": a.name})
    if not reply["ok"]:
        raise SystemExit(f"tracker says: {reply['error']}")
    m = reply["manifest"]
    os.makedirs(a.out, exist_ok=True)
    out = os.path.join(a.out, os.path.basename(m["name"].replace("\\", "/")))
    print(f"{m['name']}: {m['size'] / 1e6:.1f} MB, {len(m['hashes'])} chunks, "
          f"{len(reply['peers'])} peer(s)")

    if a.serial:
        if not reply["peers"]:
            raise SystemExit("no peer has this file right now")
        secs = serial_download(m, reply["peers"][0], out)
    else:
        def show(t, kind, addr, index):
            if kind in ("join", "dropped", "banned", "lost", "bad"):
                extra = "" if index is None else f" chunk {index}"
                print(f"  {t:7.2f}s  {kind:8s} {addr[0]}:{addr[1]}{extra}", flush=True)
        d = Downloader(m, out, tracker=tracker, max_peers=a.max_peers,
                       share=a.share, host=a.host, on_event=show)
        try:
            secs = d.run()
        except DownloadError as e:
            raise SystemExit(f"failed: {e}")
        for addr, n in sorted(d.chunks_per_peer().items()):
            print(f"  {addr[0]}:{addr[1]} gave {n} chunks")

    ok = mf.sha256_file(out) == m["sha256"]
    print(f"done in {secs:.2f} s, {m['size'] / 1e6 / secs:.1f} MB/s, "
          f"SHA-256 {'matches' if ok else 'DOES NOT MATCH'} -> {out}")
    if a.share and not a.serial:
        print("still sharing, press Ctrl+C to stop")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            d.server.stop()


if __name__ == "__main__":
    main()
