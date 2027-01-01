"""A peer: a TCP server that hands out the file chunks it holds.

One thread serves each connected downloader. All of them share one upload
rate limiter, because a real peer has one uplink however many people use it.
"""
import argparse
import os
import socket
import socketserver
import threading
import time

from . import manifest as mf
from .protocol import ask, recv_msg, send_msg

HEARTBEAT = 2.0


class RateLimiter:
    """Limits upload speed to `rate` bytes per second (0 = no limit).

    Each send books its slot on a shared timeline and sleeps until that slot
    has passed. The lock covers only the booking, never the sleep. Up to CREDIT
    seconds of unused time carry over, because sleep() often wakes up late.
    """
    CREDIT = 0.02

    def __init__(self, rate):
        self.rate = rate
        self.lock = threading.Lock()
        self.free_at = 0.0

    def wait(self, nbytes):
        if not self.rate:
            return
        with self.lock:
            now = time.monotonic()
            self.free_at = max(self.free_at, now - self.CREDIT) + nbytes / self.rate
            due = self.free_at
        time.sleep(max(0.0, due - now))


class ChunkStore:
    """A file on disk plus the set of chunks that are present and verified."""

    def __init__(self, path, manifest, complete):
        self.path = path
        self.manifest = manifest
        self.lock = threading.Lock()
        self.have = set(range(len(manifest["hashes"]))) if complete else set()

    def mark(self, index):
        with self.lock:
            self.have.add(index)

    def indexes(self):
        with self.lock:
            return sorted(self.have)

    def read(self, index):
        with self.lock:
            if index not in self.have:
                return None
        with open(self.path, "rb") as f:
            f.seek(index * self.manifest["chunk_size"])
            return f.read(mf.chunk_length(self.manifest, index))


class Handler(socketserver.BaseRequestHandler):
    PIECE = 64 * 1024                  # send in small pieces so the rate is smooth

    def handle(self):
        srv, sock = self.server, self.request
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        srv.live.add(sock)
        try:
            while True:
                msg, _ = recv_msg(sock)
                if msg.get("file_id") != srv.store.manifest["file_id"]:
                    send_msg(sock, {"type": "error", "error": "wrong file"})
                elif msg["type"] == "have":
                    send_msg(sock, {"type": "have", "chunks": srv.store.indexes()})
                elif msg["type"] == "get":
                    self.send_chunk(sock, int(msg["index"]))
        except (OSError, ValueError, KeyError):
            pass                       # downloader finished or went away
        finally:
            srv.live.discard(sock)

    def send_chunk(self, sock, index):
        srv = self.server
        data = srv.store.read(index)
        if data is None:
            send_msg(sock, {"type": "missing", "index": index})
            return
        if srv.corrupt:                # test switch: behave like a bad peer
            data = b"\x00" * len(data)
        send_msg(sock, {"type": "chunk", "index": index, "size": len(data)})
        if not srv.limiter.rate:
            sock.sendall(data)
            return
        view = memoryview(data)
        for i in range(0, len(view), self.PIECE):
            piece = view[i:i + self.PIECE]
            srv.limiter.wait(len(piece))
            sock.sendall(piece)


class Peer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, store, host="127.0.0.1", port=0, tracker=None, rate=0, corrupt=False):
        super().__init__((host, port), Handler)
        self.store = store
        self.tracker = tracker
        self.limiter = RateLimiter(rate)
        self.corrupt = corrupt
        self.port = self.server_address[1]
        self.stopping = threading.Event()
        self.live = set()              # open connections

    def start(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        if self.tracker:
            self.announce()
            threading.Thread(target=self._heartbeat, daemon=True).start()
        return self

    def announce(self):
        ask(self.tracker, {"type": "announce", "port": self.port,
                           "manifest": self.store.manifest})

    def _heartbeat(self):
        while not self.stopping.wait(HEARTBEAT):
            try:
                self.announce()
            except OSError:
                pass                   # tracker is down; keep serving, try again

    def stop(self):
        self.stopping.set()
        if self.tracker:
            try:
                ask(self.tracker, {"type": "leave", "port": self.port,
                                   "file_id": self.store.manifest["file_id"]})
            except OSError:
                pass
        self.shutdown()
        self.server_close()


def parse_addr(text):
    host, port = text.rsplit(":", 1)
    return host, int(port)


def main():
    ap = argparse.ArgumentParser(description="Share a file")
    ap.add_argument("file")
    ap.add_argument("--tracker", default="127.0.0.1:9000", help='"" = run without one')
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to allow other laptops")
    ap.add_argument("--port", type=int, default=0, help="0 = pick a free port")
    ap.add_argument("--rate", type=float, default=0, help="upload limit in MB/s, 0 = none")
    ap.add_argument("--chunk-kb", type=int, default=1024)
    ap.add_argument("--corrupt", action="store_true", help="send bad data (for testing)")
    a = ap.parse_args()
    manifest = mf.build(a.file, a.chunk_kb * 1024)
    peer = Peer(ChunkStore(os.path.abspath(a.file), manifest, True), a.host, a.port,
                parse_addr(a.tracker) if a.tracker else None, a.rate * 1e6, a.corrupt).start()
    print(f"sharing {manifest['name']} ({len(manifest['hashes'])} chunks) "
          f"on port {peer.port}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        peer.stop()


if __name__ == "__main__":
    main()
