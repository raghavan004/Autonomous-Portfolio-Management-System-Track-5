"""LRU cache with a background warm-up queue. Concurrent requests share one computation."""
import queue
import threading
from collections import OrderedDict
from concurrent.futures import Future


class WarmCache:
    def __init__(self, compute, capacity=64):
        self.compute, self.capacity = compute, capacity
        self.items = OrderedDict()  # key -> Future
        self.lock = threading.Lock()
        self.jobs = queue.Queue()
        self.hits = self.misses = 0
        self.worker = None

    def _claim(self, key):
        """Return (future, True if the caller must compute it)."""
        with self.lock:
            future = self.items.get(key)
            if future is not None:
                self.items.move_to_end(key)
                return future, False
            future = self.items[key] = Future()
            while len(self.items) > self.capacity:
                self.items.popitem(last=False)
            return future, True

    def _fill(self, key, future):
        try:
            future.set_result(self.compute(key))
        except Exception as exc:
            with self.lock:
                self.items.pop(key, None)  # do not cache failures
            future.set_exception(exc)

    def get(self, key):
        future, mine = self._claim(key)
        with self.lock:
            self.misses += mine
            self.hits += not mine
        if mine:
            self._fill(key, future)
        return future.result()

    def warm(self, keys):
        for key in keys:
            self.jobs.put(key)
        if self.worker is None:
            self.worker = threading.Thread(target=self._drain, daemon=True)
            self.worker.start()

    def _drain(self):
        while True:
            key = self.jobs.get()
            future, mine = self._claim(key)
            if mine:
                self._fill(key, future)
            self.jobs.task_done()

    def stats(self):
        with self.lock:
            return dict(hits=self.hits, misses=self.misses, cached=len(self.items),
                        capacity=self.capacity, queued=self.jobs.qsize())
