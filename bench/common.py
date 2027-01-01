"""Helpers shared by the benchmark and the demo: peers as separate processes."""
import os
import random
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make_file(path, mb):
    """Random bytes, so nothing can be compressed or guessed. Same every time."""
    size = int(mb * 1e6)
    if os.path.exists(path) and os.path.getsize(path) == size:
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rnd = random.Random(4106)
    with open(path, "wb") as f:
        left = size
        while left:
            n = min(left, 4_000_000)
            f.write(rnd.randbytes(n))
            left -= n
    return path


class PeerProcess:
    """A peer running in its own OS process, so killing it is a real crash."""

    def __init__(self, path, rate=0, chunk_kb=1024, tracker="", port=0):
        self.rate = rate
        self.proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "p2p.peer", path, "--rate", str(rate),
             "--chunk-kb", str(chunk_kb), "--tracker", tracker, "--port", str(port)],
            cwd=ROOT, stdout=subprocess.PIPE, text=True)

    def wait_ready(self):
        line = self.proc.stdout.readline()
        found = re.search(r"on port (\d+)", line)
        if not found:
            raise RuntimeError("peer did not start")
        self.addr = ("127.0.0.1", int(found.group(1)))
        return self

    def kill(self):
        """No goodbye message: the same as pulling the plug."""
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()
