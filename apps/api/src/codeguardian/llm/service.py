"""LLMService: the single path for model calls (doc 09 §3).

cache lookup → budget check → throttle (semaphore + token bucket) → call with timeout
→ retry 429/5xx with backoff + full jitter → parse + 1 repair retry → record usage.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from codeguardian.core.config import Settings
from codeguardian.db.models import LLMCacheEntry, QuotaUsage
from codeguardian.db.session import Database
from codeguardian.llm.pricing import cost_usd
from codeguardian.llm.providers import LLMProvider, ProviderError, ProviderRequest
from codeguardian.llm.schemas import SCHEMA_VERSION
from codeguardian.llm.throttle import Throttle

logger = logging.getLogger(__name__)
PACIFIC = ZoneInfo("America/Los_Angeles")


class QuotaExhausted(Exception):
    pass


class InvalidOutput(Exception):
    pass


class LLMCallFailed(Exception):
    pass


@dataclass
class LLMResult:
    parsed: BaseModel
    status: str  # ok | cached
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    latency_ms: int = 0
    attempts: int = 0


def pacific_today() -> date:
    return datetime.now(PACIFIC).date()


def cache_key(content_sha: str, agent: str, prompt_version: str, model: str) -> str:
    raw = f"{content_sha}|{agent}|{prompt_version}|{model}|{SCHEMA_VERSION}"
    return hashlib.sha256(raw.encode()).hexdigest()


class LLMService:
    def __init__(
        self, provider: LLMProvider, db: Database, settings: Settings, sleep=asyncio.sleep
    ) -> None:  # type: ignore[no-untyped-def]
        self.provider = provider
        self.db = db
        self.s = settings
        self.throttle = Throttle(settings.rpm_limits, settings.llm_max_concurrency)
        self._sleep = sleep
        self.cache_enabled = settings.llm_cache_enabled

    # ---------------------------------------------------------------- quota
    async def remaining_requests(self, model: str) -> int:
        limit = int(self.s.rpd_limits.get(model, 1000) * 0.9)
        async with self.db.session() as s:
            used = await s.scalar(
                select(QuotaUsage.requests).where(
                    QuotaUsage.day == pacific_today(), QuotaUsage.model == model
                )
            )
        return max(0, limit - (used or 0))

    async def spent_today(self) -> Decimal:
        async with self.db.session() as s:
            v = await s.scalar(
                select(func.coalesce(func.sum(QuotaUsage.cost_usd), 0)).where(
                    QuotaUsage.day == pacific_today()
                )
            )
        return Decimal(v or 0)

    async def _check_budget(self, model: str) -> None:
        if await self.remaining_requests(model) <= 0:
            raise QuotaExhausted(f"daily request budget for {model} reached")
        if await self.spent_today() >= Decimal(str(self.s.max_daily_llm_usd)):
            raise QuotaExhausted("daily LLM spend cap (MAX_DAILY_LLM_USD) reached")

    async def _record_usage(self, model: str, inp: int, out: int, cost: Decimal) -> None:
        async with self.db.session() as s:
            stmt = insert(QuotaUsage).values(
                day=pacific_today(),
                model=model,
                requests=1,
                input_tokens=inp,
                output_tokens=out,
                cost_usd=cost,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=[QuotaUsage.day, QuotaUsage.model],
                set_={
                    "requests": QuotaUsage.requests + 1,
                    "input_tokens": QuotaUsage.input_tokens + inp,
                    "output_tokens": QuotaUsage.output_tokens + out,
                    "cost_usd": QuotaUsage.cost_usd + cost,
                },
            )
            await s.execute(stmt)
            await s.commit()

    # ---------------------------------------------------------------- cache
    async def _cache_get(self, key: str) -> dict | None:
        if not self.cache_enabled:
            return None
        cutoff = datetime.now(UTC) - timedelta(days=self.s.llm_cache_ttl_days)
        async with self.db.session() as s:
            row = await s.get(LLMCacheEntry, key)
            if row is None or row.created_at < cutoff:
                return None
            row.hit_count += 1
            row.last_hit_at = datetime.now(UTC)
            await s.commit()
            return row.response

    async def _cache_put(self, key: str, response: dict, inp: int, out: int) -> None:
        if not self.cache_enabled:
            return
        async with self.db.session() as s:
            stmt = (
                insert(LLMCacheEntry)
                .values(cache_key=key, response=response, input_tokens=inp, output_tokens=out)
                .on_conflict_do_nothing()
            )
            await s.execute(stmt)
            await s.commit()

    # ---------------------------------------------------------------- call
    async def generate(
        self,
        *,
        agent: str,
        model: str,
        prompt_version: str,
        system: str,
        prompt: str,
        schema: type[BaseModel],
        content_sha: str | None,
    ) -> LLMResult:
        key = cache_key(content_sha, agent, prompt_version, model) if content_sha else None
        if key:
            hit = await self._cache_get(key)
            if hit is not None:
                try:
                    return LLMResult(schema.model_validate(hit), "cached", model)
                except ValidationError:
                    pass
        await self._check_budget(model)

        t0 = time.monotonic()
        attempts = 0
        tokens = [0, 0, 0]
        req = ProviderRequest(model, system, prompt, schema, agent, 0, self.s.llm_timeout_s)
        parsed: BaseModel | None = None
        repaired = False
        while parsed is None:
            resp, n = await self._call_with_retry(req)
            attempts += n
            tokens[0] += resp.input_tokens
            tokens[1] += resp.output_tokens
            tokens[2] += resp.thinking_tokens
            try:
                parsed = schema.model_validate(json.loads(resp.text))
            except (json.JSONDecodeError, ValidationError) as e:
                if repaired:
                    await self._record_usage(
                        model, tokens[0], tokens[1] + tokens[2], cost_usd(model, *tokens)
                    )
                    raise InvalidOutput(f"invalid structured output after repair: {e}") from e
                repaired = True
                req = ProviderRequest(
                    model,
                    system,
                    prompt + "\n\nYour previous answer was not valid JSON for the required "
                    "schema. Answer again with only valid JSON matching the schema.",
                    schema,
                    agent,
                    0,
                    self.s.llm_timeout_s,
                )
        cost = cost_usd(model, *tokens)
        await self._record_usage(model, tokens[0], tokens[1] + tokens[2], cost)
        if key:
            await self._cache_put(key, parsed.model_dump(), tokens[0], tokens[1])
        return LLMResult(
            parsed,
            "ok",
            model,
            tokens[0],
            tokens[1],
            tokens[2],
            cost,
            int((time.monotonic() - t0) * 1000),
            attempts,
        )

    async def _call_with_retry(self, req: ProviderRequest):  # type: ignore[no-untyped-def]
        attempt = 0
        while True:
            attempt += 1
            async with self.throttle.semaphore(req.model):
                await self.throttle.bucket(req.model).acquire()
                try:
                    resp = await asyncio.wait_for(self.provider.call(req), req.timeout_s + 5)
                    return resp, attempt
                except TimeoutError as e:
                    err = ProviderError("timeout", status=None)
                    err.__cause__ = e
                except ProviderError as e:
                    err = e
            if err.daily_quota:
                raise QuotaExhausted(str(err)) from err
            max_attempts = 4 if err.status == 429 else 3
            if not err.retryable or attempt >= max_attempts:
                raise LLMCallFailed(f"{err.status}: {err}") from err
            delay = err.retry_after or random.uniform(0, min(60.0, 2.0 * 2 ** (attempt - 1)))  # noqa: S311
            logger.info(
                "llm retry",
                extra={
                    "fields": {"attempt": attempt, "status": err.status, "delay_s": round(delay, 2)}
                },
            )
            await self._sleep(delay)
