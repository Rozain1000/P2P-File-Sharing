"""The tracker: a small directory of who has which file.

It never touches file data. Peers announce themselves every few seconds; a
peer that stays silent longer than TTL is dropped from the list.
"""
import argparse
import socketserver
import threading
import time

from .protocol import recv_msg, send_msg

TTL = 6.0                              # seconds without a heartbeat


class TrackerState:
    def __init__(self):
        self.lock = threading.Lock()   # handler threads share these dicts
        self.manifests = {}            # file_id -> manifest
        self.peers = {}                # file_id -> {(host, port): last_seen}

    def announce(self, manifest, addr):
        with self.lock:
            fid = manifest["file_id"]
            self.manifests.setdefault(fid, manifest)
            self.peers.setdefault(fid, {})[addr] = time.monotonic()

    def leave(self, fid, addr):
        with self.lock:
            self.peers.get(fid, {}).pop(addr, None)

    def alive(self, fid):
        now = time.monotonic()
        with self.lock:
            known = self.peers.get(fid, {})
            for addr in [a for a, seen in known.items() if now - seen > TTL]:
                del known[addr]
            return sorted(known)

    def find(self, name):
        """Look a file up by its name or by its id."""
        with self.lock:
            for fid, m in self.manifests.items():
                if name in (fid, m["name"]):
                    return m
        return None

    def listing(self):
        with self.lock:
            items = [(f, m["name"], m["size"]) for f, m in self.manifests.items()]
        return [{"file_id": f, "name": n, "size": s, "peers": len(self.alive(f))}
                for f, n, s in items]


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        state = self.server.state
        try:
            msg, _ = recv_msg(self.request)
            kind = msg.get("type")
            if kind == "announce":
                # Use the address we see, so a peer needs no LAN configuration.
                addr = (self.client_address[0], int(msg["port"]))
                state.announce(msg["manifest"], addr)
                reply = {"ok": True}
            elif kind == "leave":
                state.leave(msg["file_id"], (self.client_address[0], int(msg["port"])))
                reply = {"ok": True}
            elif kind == "find":
                m = state.find(msg["name"])
                reply = ({"ok": True, "manifest": m, "peers": state.alive(m["file_id"])}
                         if m else {"ok": False, "error": "file not found"})
            elif kind == "list":
                reply = {"ok": True, "files": state.listing()}
            else:
                reply = {"ok": False, "error": "unknown request"}
            send_msg(self.request, reply)
        except (OSError, ValueError, KeyError):
            pass                       # a broken client must not stop the tracker


class Tracker(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, addr):
        super().__init__(addr, Handler)
        self.state = TrackerState()

    def start(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self


def main():
    ap = argparse.ArgumentParser(description="Run the tracker")
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to allow other laptops")
    ap.add_argument("--port", type=int, default=9000)
    a = ap.parse_args()
    print(f"tracker listening on {a.host}:{a.port}  (Ctrl+C to stop)", flush=True)
    try:
        Tracker((a.host, a.port)).serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
