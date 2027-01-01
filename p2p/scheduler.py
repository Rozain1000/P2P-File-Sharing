"""Decides which worker fetches which chunk. This is the only shared state
that the download workers fight over, so all the locking is in this file.

dynamic : one shared queue. A worker takes the next chunk when it is free, so
          a fast peer naturally ends up serving more chunks.
static  : chunk i is fixed in advance to worker i mod p. Kept only so that the
          benchmark can show what a slow peer does to a fixed split.

A chunk is always in exactly one place: waiting, in flight, or done. That is
why no chunk is ever lost or fetched twice at the same time.
"""
import random
import threading
from collections import deque

DONE = "done"                          # nothing left, worker can stop
WAIT = "wait"                          # nothing for you now, ask again


class Scheduler:
    def __init__(self, total, workers=(), policy="dynamic", shuffle=False):
        self.cond = threading.Condition()
        self.total = total
        self.finished = 0
        self.in_flight = {}            # chunk -> worker
        self.retries = 0
        self.stopped = False
        self.shared = deque()
        self.own = {}                  # static policy: worker -> its own queue
        workers = list(workers)
        if policy == "static" and workers:
            self.own = {w: deque(range(k, total, len(workers)))
                        for k, w in enumerate(workers)}
        else:
            order = list(range(total))
            if shuffle:                # see Downloader: used when sharing
                random.shuffle(order)
            self.shared.extend(order)

    def is_finished(self):
        return self.finished == self.total

    def _pick(self, worker, have):
        for queue in (self.own.get(worker), self.shared):
            if not queue:
                continue
            if have is None:           # peer holds the full file: O(1)
                return queue.popleft()
            for i in queue:            # partial peer: first chunk it holds
                if i in have:
                    queue.remove(i)
                    return i
        return None

    def take(self, worker, have=None, timeout=0.5):
        """Return a chunk number, or WAIT, or DONE.

        When the queue is empty but other chunks are still in flight the worker
        must not quit: one of those may fail and come back. It sleeps on the
        condition variable instead of spinning.
        """
        with self.cond:
            for attempt in (0, 1):
                if self.stopped or self.is_finished():
                    return DONE
                i = self._pick(worker, have)
                if i is not None:
                    self.in_flight[i] = worker
                    return i
                if attempt == 0:
                    self.cond.wait(timeout)
            return WAIT

    def complete(self, index):
        with self.cond:
            del self.in_flight[index]
            self.finished += 1
            if self.is_finished():
                self.cond.notify_all()

    def give_back(self, index):
        """The peer failed. Put the chunk first in line for another worker."""
        with self.cond:
            del self.in_flight[index]
            self.retries += 1
            self.shared.appendleft(index)
            self.cond.notify_all()

    def worker_left(self, worker):
        """Release everything that was reserved for a worker that is gone."""
        with self.cond:
            queue = self.own.pop(worker, None)
            if queue:
                self.shared.extend(queue)
            self.cond.notify_all()

    def stop(self):
        with self.cond:
            self.stopped = True
            self.cond.notify_all()
