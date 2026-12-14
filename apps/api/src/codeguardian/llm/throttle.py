"""Per-model concurrency semaphore + token bucket (RPM). Bounds fan-out, not LangGraph."""

from __future__ import annotations

import asyncio
import time


class TokenBucket:
    def __init__(self, rate_per_minute: float, capacity: float | None = None) -> None:
        self.rate = rate_per_minute / 60.0
        self.capacity = capacity if capacity is not None else max(1.0, rate_per_minute / 4)
        self.tokens = self.capacity
        self.updated = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                await asyncio.sleep((1 - self.tokens) / self.rate)


class Throttle:
    def __init__(self, rpm: dict[str, int], concurrency: int) -> None:
        self._rpm = rpm
        self._concurrency = concurrency
        self._buckets: dict[str, TokenBucket] = {}
        self._sems: dict[str, asyncio.Semaphore] = {}

    def bucket(self, model: str) -> TokenBucket:
        if model not in self._buckets:
            self._buckets[model] = TokenBucket(self._rpm.get(model, 10))
        return self._buckets[model]

    def semaphore(self, model: str) -> asyncio.Semaphore:
        if model not in self._sems:
            self._sems[model] = asyncio.Semaphore(self._concurrency)
        return self._sems[model]
