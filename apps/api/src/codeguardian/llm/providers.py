"""Model providers. `GeminiClient` is the only module that imports the Gemini SDK."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel


@dataclass
class ProviderRequest:
    model: str
    system: str
    prompt: str
    schema: type[BaseModel]
    agent: str
    thinking_budget: int = 0
    timeout_s: float = 60.0


@dataclass
class ProviderResponse:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0


class ProviderError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
        daily_quota: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.daily_quota = daily_quota

    @property
    def retryable(self) -> bool:
        return self.status is None or self.status == 429 or self.status >= 500


class LLMProvider(Protocol):
    name: str

    async def call(self, req: ProviderRequest) -> ProviderResponse: ...


class GeminiClient:
    name = "gemini"

    def __init__(self, api_key: str, env: str) -> None:
        if env == "test":
            raise RuntimeError("GeminiClient must never be constructed in tests (ENV=test).")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set.")
        from google import genai

        self._client = genai.Client(api_key=api_key)

    async def call(self, req: ProviderRequest) -> ProviderResponse:
        from google.genai import errors, types

        config = types.GenerateContentConfig(
            system_instruction=req.system,
            response_mime_type="application/json",
            response_schema=req.schema,
            temperature=0.1,
            thinking_config=types.ThinkingConfig(thinking_budget=req.thinking_budget),
            http_options=types.HttpOptions(timeout=int(req.timeout_s * 1000)),
        )
        try:
            resp = await self._client.aio.models.generate_content(
                model=req.model, contents=req.prompt, config=config
            )
        except errors.APIError as e:
            raise _map_error(e) from e
        usage = resp.usage_metadata
        return ProviderResponse(
            text=resp.text or "",
            input_tokens=(usage.prompt_token_count or 0) if usage else 0,
            output_tokens=(usage.candidates_token_count or 0) if usage else 0,
            thinking_tokens=(usage.thoughts_token_count or 0) if usage else 0,
        )

    async def list_models(self) -> set[str]:
        names = set()
        async for m in await self._client.aio.models.list():
            names.add((m.name or "").removeprefix("models/"))
        return names


def _map_error(e: Any) -> ProviderError:
    code = getattr(e, "code", None)
    text = str(e)
    retry_after = None
    daily = False
    details = getattr(e, "details", None) or {}
    try:
        for d in (details.get("error", {}) or {}).get("details", []):
            if "retryDelay" in d:
                retry_after = float(str(d["retryDelay"]).rstrip("s"))
            for v in d.get("violations", []) or []:
                if "PerDay" in str(v.get("quotaId", "")):
                    daily = True
    except (AttributeError, TypeError, ValueError):
        pass
    return ProviderError(text[:500], status=code, retry_after=retry_after, daily_quota=daily)


Script = Callable[[ProviderRequest], ProviderResponse | Exception]


class FakeLLMClient:
    """Scripted provider for tests and offline demos. Records every outbound request."""

    name = "fake"

    def __init__(self, script: Script | None = None) -> None:
        self.script = script or (lambda req: ProviderResponse('{"findings": []}', 100, 10))
        self.requests: list[ProviderRequest] = []

    async def call(self, req: ProviderRequest) -> ProviderResponse:
        self.requests.append(req)
        out = self.script(req)
        if isinstance(out, Exception):
            raise out
        return out


class RecordingClient:
    """Wraps a real provider and saves raw responses to disk (eval/recordings/), keyed by a
    hash of the request, so results can be re-scored without spending quota."""

    name = "recording"

    def __init__(self, inner: LLMProvider, directory: Path, replay_only: bool = False) -> None:
        self.inner = inner
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self.replay_only = replay_only

    @staticmethod
    def key(req: ProviderRequest) -> str:
        h = hashlib.sha256(f"{req.model}|{req.agent}|{req.system}|{req.prompt}".encode())
        return h.hexdigest()

    async def call(self, req: ProviderRequest) -> ProviderResponse:
        path = self.dir / f"{self.key(req)}.json"
        if path.exists():
            return ProviderResponse(**json.loads(path.read_text()))
        if self.replay_only:
            raise ProviderError("no recording for request", status=404)
        resp = await self.inner.call(req)
        path.write_text(json.dumps(asdict(resp)))
        return resp
