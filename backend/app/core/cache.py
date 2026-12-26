"""A small in-memory cache for things read on almost every request. One backend process runs, so clearing it here
clears it everywhere; the time limit is only a safety net."""
import asyncio
import time


class Cache:
    def __init__(self, seconds, size=2000):
        self.seconds, self.size = seconds, size
        self._data, self._locks, self._version = {}, {}, 0

    def get(self, key):
        hit = self._data.get(key)
        if hit and time.monotonic() - hit[0] < self.seconds:
            return hit[1]
        return None

    def put(self, key, value):
        if len(self._data) >= self.size:  # drop the oldest tenth
            for k in sorted(self._data, key=lambda k: self._data[k][0])[: self.size // 10 or 1]:
                self._data.pop(k, None)
        self._data[key] = (time.monotonic(), value)
        return value

    def drop(self, key):
        self._version += 1
        self._data.pop(key, None)

    def clear(self):
        self._version += 1
        self._data.clear()

    async def fetch(self, key, load):
        """The cached value, or the result of load(); when many ask at once only one of them loads it."""
        hit = self.get(key)
        if hit is not None:
            return hit
        lock = self._locks.setdefault(key, asyncio.Lock())
        try:
            async with lock:
                hit = self.get(key)
                if hit is not None:
                    return hit
                version = self._version
                value = await load()
                if version == self._version:  # not when something changed while it was being read
                    self.put(key, value)
                return value
        finally:
            if not lock.locked():
                self._locks.pop(key, None)
