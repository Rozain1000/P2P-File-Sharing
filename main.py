"""Live demo screen.   python demo.py   then open http://127.0.0.1:8000

Starts a tracker and some peers, each in its own process, and shows the
download in the browser: which peer delivered each chunk, the speed, and
buttons to add a peer or to kill one in the middle of a download.
"""
import argparse
import json
import os
import signal
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from bench.common import ROOT, PeerProcess, make_file
from p2p import manifest as mf
from p2p.download import Downloader, DownloadError
from p2p.tracker import Tracker

MAX_PEERS = 8


class Demo:
    def __init__(self, path, rate):
        self.path, self.rate = path, rate
        self.manifest = mf.build(path)
        self.out = os.path.join(ROOT, "downloads", "demo_copy.bin")
        os.makedirs(os.path.dirname(self.out), exist_ok=True)
        self.tracker = Tracker(("127.0.0.1", 0)).start()
        self.lock = threading.Lock()   # browser requests come in parallel
        self.peers = {}                # number -> PeerProcess
        self.numbers = {}              # address -> number
        self.d = None
        self.status, self.message = "ready", "Press Start download"
        self.last = None               # (peers used, seconds) of finished runs
        self.history = []

    def add_peer(self):
        with self.lock:
            free = [n for n in range(1, MAX_PEERS + 1) if n not in self.peers]
            if not free:
                return
            port = self.tracker.server_address[1]
            p = PeerProcess(self.path, self.rate, tracker=f"127.0.0.1:{port}").wait_ready()
            self.peers[free[0]] = p
            self.numbers[p.addr] = free[0]

    def kill_peer(self, number):
        with self.lock:
            p = self.peers.pop(number, None)
        if p:
            p.kill()

    def start(self):
        with self.lock:
            if self.status == "downloading":
                return
            self.status, self.message = "downloading", ""
            self.d = Downloader(self.manifest, self.out, patience=6,
                                peers=[p.addr for p in self.peers.values()],
                                tracker=self.tracker.server_address)
            self.d.start_time = time.perf_counter()
        threading.Thread(target=self._run, args=(self.d, len(self.peers)), daemon=True).start()

    def _run(self, d, peers_at_start):
        try:
            secs = d.run()
            ok = mf.sha256_file(self.out) == self.manifest["sha256"]
            speed = self.manifest["size"] / 1e6 / secs
            self.message = (f"Finished in {secs:.2f} s at {speed:.1f} MB/s. "
                            + ("SHA-256 matches the original." if ok else "SHA-256 IS WRONG."))
            changed = len(d.chunks_per_peer()) != peers_at_start or d.sched.retries > 0
            self.history.append({"peers": peers_at_start, "seconds": round(secs, 2),
                                 "speed": round(speed, 1), "retries": d.sched.retries,
                                 "changed": changed})
            self.status = "finished" if ok else "failed"
        except DownloadError as e:
            self.message = f"Stopped: {e}"
            self.status = "failed"

    def state(self):
        d = self.d
        total = len(self.manifest["hashes"])
        cells = [0] * total            # 0 waiting, +n from peer n, -n in flight
        rate = {}
        events = []
        elapsed = 0.0
        if d:
            elapsed = d.seconds or time.perf_counter() - d.start_time
            for t, kind, addr, i in list(d.log):
                n = self.numbers.get(addr, 0)
                if kind == "start":
                    cells[i] = -n
                elif kind == "done":
                    cells[i] = n
                    if t > elapsed - 1.5 and self.status == "downloading":
                        rate[n] = rate.get(n, 0) + mf.chunk_length(self.manifest, i)
                elif kind in ("lost", "bad"):
                    cells[i] = 0
                    events.append([round(t, 2), f"Peer {n} failed on chunk {i}. Chunk back in the queue."])
                elif kind == "join":
                    events.append([round(t, 2), f"Peer {n} connected."])
                elif kind == "dropped":
                    events.append([round(t, 2), f"Peer {n} dropped after 3 failed tries."])
            window = min(1.5, max(elapsed, 0.3))
            rate = {n: b / window / 1e6 for n, b in rate.items()}
        with self.lock:
            alive = sorted(self.peers)
        got = [c for c in cells if c > 0]
        return {"name": self.manifest["name"], "mb": self.manifest["size"] / 1e6,
                "total": total, "cells": cells, "status": self.status,
                "message": self.message, "elapsed": round(elapsed, 2), "limit": self.rate,
                "max_peers": MAX_PEERS, "events": events[-7:], "history": self.history[-5:],
                "peers": [{"n": n, "alive": n in alive, "rate": round(rate.get(n, 0), 1),
                           "chunks": got.count(n)}
                          for n in range(1, MAX_PEERS + 1) if n in alive or n in got],
                "speed": round(sum(rate.values()), 1)}


class Page(BaseHTTPRequestHandler):
    demo = None

    def log_message(self, *args):
        pass

    def reply(self, body, kind="application/json"):
        body = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/state":
            self.reply(json.dumps(self.demo.state()))
        elif self.path == "/":
            with open(os.path.join(ROOT, "demo.html"), encoding="utf-8") as f:
                self.reply(f.read(), "text/html")
        elif self.path == "/viz.js":
            with open(os.path.join(ROOT, "viz.js"), encoding="utf-8") as f:
                self.reply(f.read(), "text/javascript")
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == "/start":
            self.demo.start()
        elif self.path == "/add":
            self.demo.add_peer()
        elif self.path.startswith("/kill/") and self.path[6:].isdigit():
            self.demo.kill_peer(int(self.path[6:]))
        else:
            self.send_error(404)
            return
        self.reply("{}")


def main():
    ap = argparse.ArgumentParser(description="Live demo in the browser")
    ap.add_argument("--file", help="file to share (default: a random test file)")
    ap.add_argument("--mb", type=float, default=150, help="size of the test file")
    ap.add_argument("--rate", type=float, default=5, help="upload limit per peer, MB/s")
    ap.add_argument("--peers", type=int, default=1, help="peers at the start")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    path = os.path.abspath(a.file) if a.file else make_file(
        os.path.join(ROOT, "demo_data", "lecture_video.bin"), a.mb)
    demo = Demo(path, a.rate)
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # stop peers too
    Page.demo = demo
    try:
        for _ in range(min(a.peers, MAX_PEERS)):
            demo.add_peer()
        server = ThreadingHTTPServer(("127.0.0.1", a.port), Page)
        url = f"http://127.0.0.1:{a.port}"
        print(f"demo running at {url}  (Ctrl+C to stop)", flush=True)
        if not a.no_browser:
            webbrowser.open(url)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for n in list(demo.peers):
            demo.kill_peer(n)


if __name__ == "__main__":
    main()
