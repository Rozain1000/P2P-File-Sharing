"""Correctness tests. Run:  python -m unittest -v

The main one is test_parallel_equals_serial: the parallel download must give
exactly the same bytes as the serial baseline, for every number of peers.
"""
import filecmp
import os
import random
import tempfile
import threading
import time
import unittest

from p2p import manifest as mf
from p2p.download import Downloader, DownloadError, serial_download
from p2p.peer import ChunkStore, Peer
from p2p.protocol import ask
from p2p.scheduler import DONE, WAIT, Scheduler
from p2p.tracker import Tracker

KB = 1024


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.open_peers = []
        self.addCleanup(lambda: [p.stop() for p in self.open_peers])

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def make_file(self, size, chunk=64 * KB, name="original.bin"):
        with open(self.path(name), "wb") as f:
            f.write(random.Random(size).randbytes(size))
        return mf.build(self.path(name), chunk)

    def peer(self, manifest, **kw):
        store = ChunkStore(self.path(manifest["name"]), manifest, True)
        p = Peer(store, **kw).start()
        self.open_peers.append(p)
        return p

    def drop(self, peer):
        """Close a peer the hard way: stop listening and cut its connections."""
        self.open_peers.remove(peer)
        peer.shutdown()
        peer.server_close()
        for s in list(peer.live):
            try:
                s.shutdown(2)
            except OSError:
                pass

    def assertSame(self, a, b):
        self.assertTrue(filecmp.cmp(self.path(a), self.path(b), shallow=False))


class ParallelMatchesSerial(Base):
    def test_parallel_equals_serial(self):
        m = self.make_file(5 * KB * KB + 12345)      # last chunk is a short one
        peers = [self.peer(m) for _ in range(16)]
        addrs = [("127.0.0.1", p.port) for p in peers]
        serial_download(m, addrs[0], self.path("serial.bin"))
        self.assertSame("serial.bin", "original.bin")
        for policy in ("dynamic", "static"):
            for p in (1, 2, 4, 8, 16):
                with self.subTest(policy=policy, p=p):
                    d = Downloader(m, self.path("par.bin"), addrs[:p], policy=policy)
                    d.run()
                    self.assertSame("par.bin", "serial.bin")
                    done = [i for _, k, _, i in d.log if k == "done"]
                    self.assertEqual(sorted(done), list(range(len(m["hashes"]))))

    def test_edge_sizes(self):
        for size in (0, 1, 64 * KB - 1, 64 * KB, 64 * KB + 1):
            with self.subTest(size=size):
                m = self.make_file(size, name=f"f{size}")
                addrs = [("127.0.0.1", self.peer(m).port) for _ in range(3)]
                Downloader(m, self.path("out"), addrs).run()
                self.assertSame("out", f"f{size}")


class Failures(Base):
    def test_peer_drops_out_midway(self):
        m = self.make_file(4 * KB * KB)
        peers = [self.peer(m, rate=2e6) for _ in range(3)]
        d = Downloader(m, self.path("out"), [("127.0.0.1", p.port) for p in peers])
        threading.Timer(0.3, self.drop, [peers[0]]).start()
        d.run()
        self.assertSame("out", "original.bin")
        self.assertIn("dropped", [k for _, k, _, _ in d.log])
        self.assertGreaterEqual(d.sched.retries, 1)

    def test_peer_dead_from_the_start(self):
        m = self.make_file(1 * KB * KB)
        good = self.peer(m)
        gone = self.peer(m)
        port = gone.port
        self.drop(gone)
        Downloader(m, self.path("out"), [("127.0.0.1", port), ("127.0.0.1", good.port)]).run()
        self.assertSame("out", "original.bin")

    def test_all_peers_dead_gives_error_not_a_hang(self):
        m = self.make_file(4 * KB * KB)
        p = self.peer(m, rate=2e6)
        threading.Timer(0.2, self.drop, [p]).start()
        t = time.monotonic()
        with self.assertRaises(DownloadError):
            Downloader(m, self.path("out"), [("127.0.0.1", p.port)]).run()
        self.assertLess(time.monotonic() - t, 10)
        self.assertFalse(os.path.exists(self.path("out")))

    def test_corrupt_peer_is_caught_and_banned(self):
        m = self.make_file(2 * KB * KB)
        bad, good = self.peer(m, corrupt=True), self.peer(m)
        d = Downloader(m, self.path("out"), [("127.0.0.1", bad.port), ("127.0.0.1", good.port)])
        d.run()
        self.assertSame("out", "original.bin")
        self.assertEqual(d.banned, {("127.0.0.1", bad.port)})


class Swarm(Base):
    def test_tracker_and_peer_joining_late(self):
        tr = Tracker(("127.0.0.1", 0)).start()
        self.addCleanup(tr.server_close)
        self.addCleanup(tr.shutdown)
        m = self.make_file(4 * KB * KB)
        self.peer(m, tracker=tr.server_address, rate=1e6)
        found = ask(tr.server_address, {"type": "find", "name": "original.bin"})
        self.assertEqual(found["manifest"], m)
        threading.Timer(0.5, lambda: self.peer(m, tracker=tr.server_address, rate=2e6)).start()
        d = Downloader(found["manifest"], self.path("out"), tracker=tr.server_address)
        d.run()
        self.assertSame("out", "original.bin")
        self.assertEqual(len(d.chunks_per_peer()), 2)     # the late peer helped

    def test_downloader_shares_while_downloading(self):
        tr = Tracker(("127.0.0.1", 0)).start()
        self.addCleanup(tr.server_close)
        self.addCleanup(tr.shutdown)
        m = self.make_file(4 * KB * KB)
        self.peer(m, tracker=tr.server_address, rate=2e6)
        ds = [Downloader(m, self.path(f"out{k}"), tracker=tr.server_address, share=True)
              for k in range(2)]
        ts = [threading.Thread(target=d.run) for d in ds]
        [t.start() for t in ts]
        [t.join(30) for t in ts]
        self.open_peers += [d.server for d in ds]
        for k in range(2):
            self.assertSame(f"out{k}", "original.bin")
        # at least one of them got chunks from the other, not only from the seed
        self.assertGreater(max(len(d.chunks_per_peer()) for d in ds), 1)


class SchedulerRules(unittest.TestCase):
    def test_no_chunk_lost_or_doubled_under_contention(self):
        s, got, lock = Scheduler(5000), [], threading.Lock()

        def work(w):
            rnd = random.Random(w)
            while (i := s.take(w)) is not DONE:
                if i is WAIT:
                    continue
                if rnd.random() < 0.1:
                    s.give_back(i)                 # pretend the peer failed
                else:
                    with lock:
                        got.append(i)
                    s.complete(i)

        ts = [threading.Thread(target=work, args=(w,)) for w in range(16)]
        [t.start() for t in ts]
        [t.join(30) for t in ts]
        self.assertEqual(sorted(got), list(range(5000)))
        self.assertEqual(s.in_flight, {})


if __name__ == "__main__":
    unittest.main()
