import asyncio
import time

from codeguardian.llm.throttle import TokenBucket


async def test_token_bucket_spaces_requests() -> None:
    b = TokenBucket(rate_per_minute=600, capacity=1)  # 10/s
    t0 = time.monotonic()
    for _ in range(4):
        await b.acquire()
    assert time.monotonic() - t0 >= 0.25


async def test_token_bucket_allows_burst_up_to_capacity() -> None:
    b = TokenBucket(rate_per_minute=60, capacity=3)
    t0 = time.monotonic()
    await asyncio.gather(*(b.acquire() for _ in range(3)))
    assert time.monotonic() - t0 < 0.1
