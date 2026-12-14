from __future__ import annotations

import json
from decimal import Decimal

import pytest

from codeguardian.db.session import Database
from codeguardian.llm.providers import (
    FakeLLMClient,
    GeminiClient,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
)
from codeguardian.llm.schemas import AgentResponse
from codeguardian.llm.service import InvalidOutput, LLMCallFailed, LLMService, QuotaExhausted

OK = json.dumps({"findings": [], "false_positive_claims": []})


async def _svc(settings, script):  # type: ignore[no-untyped-def]
    db = Database(settings)
    sleeps: list[float] = []

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)

    svc = LLMService(FakeLLMClient(script), db, settings, sleep=fake_sleep)
    return svc, sleeps, db


def _gen(svc: LLMService, sha: str | None = "abc"):  # type: ignore[no-untyped-def]
    return svc.generate(
        agent="security",
        model="gemini-3.5-flash-lite",
        prompt_version="security@1.0.0",
        system="s",
        prompt="p",
        schema=AgentResponse,
        content_sha=sha,
    )


async def test_cache_hit_costs_nothing(settings) -> None:
    settings.llm_cache_enabled = True
    svc, _, db = await _svc(settings, lambda r: ProviderResponse(OK, 1000, 100))
    first = await _gen(svc)
    second = await _gen(svc)
    assert first.status == "ok" and first.cost_usd > 0
    assert second.status == "cached" and second.cost_usd == 0
    assert len(svc.provider.requests) == 1  # type: ignore[attr-defined]
    await db.dispose()


async def test_retries_429_with_backoff_then_succeeds(settings) -> None:
    calls = {"n": 0}

    def script(req: ProviderRequest):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] < 3:
            return ProviderError("rate", status=429, retry_after=None)
        return ProviderResponse(OK, 10, 10)

    svc, sleeps, db = await _svc(settings, script)
    res = await _gen(svc, None)
    assert res.attempts == 3 and len(sleeps) == 2
    assert all(0 <= s <= 60 for s in sleeps)
    await db.dispose()


async def test_server_retry_delay_is_honored(settings) -> None:
    calls = {"n": 0}

    def script(req: ProviderRequest):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        return (
            ProviderError("rate", status=429, retry_after=7.0)
            if calls["n"] == 1
            else ProviderResponse(OK, 1, 1)
        )

    svc, sleeps, db = await _svc(settings, script)
    await _gen(svc, None)
    assert sleeps == [7.0]
    await db.dispose()


async def test_gives_up_after_max_attempts(settings) -> None:
    svc, sleeps, db = await _svc(settings, lambda r: ProviderError("down", status=503))
    with pytest.raises(LLMCallFailed):
        await _gen(svc, None)
    assert len(sleeps) == 2  # 3 attempts for 5xx
    await db.dispose()


async def test_non_retryable_error_fails_fast(settings) -> None:
    svc, sleeps, db = await _svc(settings, lambda r: ProviderError("bad", status=400))
    with pytest.raises(LLMCallFailed):
        await _gen(svc, None)
    assert sleeps == []
    await db.dispose()


async def test_daily_quota_429_raises_quota_exhausted(settings) -> None:
    svc, _, db = await _svc(settings, lambda r: ProviderError("q", status=429, daily_quota=True))
    with pytest.raises(QuotaExhausted):
        await _gen(svc, None)
    await db.dispose()


async def test_our_rpd_counter_blocks_before_calling(settings) -> None:
    settings.rpd_limits = {"gemini-3.5-flash-lite": 2}  # 90% of 2 → 1 request
    svc, _, db = await _svc(settings, lambda r: ProviderResponse(OK, 1, 1))
    await _gen(svc, None)
    with pytest.raises(QuotaExhausted):
        await _gen(svc, None)
    assert len(svc.provider.requests) == 1  # type: ignore[attr-defined]
    await db.dispose()


async def test_spend_cap_kill_switch(settings) -> None:
    settings.max_daily_llm_usd = 0.000001
    svc, _, db = await _svc(settings, lambda r: ProviderResponse(OK, 100_000, 10_000))
    await _gen(svc, None)  # first call spends past the cap
    assert await svc.spent_today() > Decimal("0.000001")
    with pytest.raises(QuotaExhausted):
        await _gen(svc, None)
    await db.dispose()


async def test_invalid_output_after_one_repair(settings) -> None:
    svc, _, db = await _svc(settings, lambda r: ProviderResponse('{"findings": "nope"}', 5, 5))
    with pytest.raises(InvalidOutput):
        await _gen(svc, None)
    assert len(svc.provider.requests) == 2  # type: ignore[attr-defined]
    await db.dispose()


def test_gemini_client_refuses_test_env() -> None:
    with pytest.raises(RuntimeError, match="never be constructed in tests"):
        GeminiClient("key", env="test")
