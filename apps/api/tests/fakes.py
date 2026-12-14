"""Scripted LLM used by tests: behavior is chosen per agent from the prompt."""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from codeguardian.llm.providers import (
    FakeLLMClient,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
)

LINE_RE = re.compile(r"^\s*(\d+) \| (.*)$", re.M)


def code_lines(prompt: str) -> dict[int, str]:
    return {int(n): text for n, text in LINE_RE.findall(prompt)}


def finding(
    start: int,
    end: int,
    category: str,
    quote: str,
    severity: str = "high",
    title: str = "Issue",
    conf: float = 0.8,
) -> dict:
    return {
        "start_line": start,
        "end_line": end,
        "category": category,
        "severity": severity,
        "title": title,
        "explanation": "explanation",
        "why_it_matters": "why",
        "recommended_fix": "fix it",
        "suggested_code": "",
        "evidence_quote": quote,
        "rule_or_cwe": "",
        "self_confidence": conf,
    }


def default_behavior(req: ProviderRequest) -> ProviderResponse | Exception:
    """security: finds the f-string SQL line with a correct quote.
    bug: hallucinates a quote that doesn't exist (must be rejected).
    others: no findings."""
    if req.agent == "conflict_resolver":
        return ProviderResponse(
            json.dumps({"verdict": "a_correct", "severity": "high", "reasoning": "A is right"}),
            50,
            10,
        )
    lines = code_lines(req.prompt)
    out: list[dict] = []
    if req.agent == "security":
        for n, text in lines.items():
            if "execute(f" in text:
                out.append(
                    finding(
                        n, n, "security.injection", text.strip(), title="SQL built with f-string"
                    )
                )
    elif req.agent == "bug":
        first = min(lines) if lines else 1
        out.append(
            finding(first, first, "bug.logic", "this_code_does_not_exist(42)", title="Invented bug")
        )
    return ProviderResponse(json.dumps({"findings": out, "false_positive_claims": []}), 1000, 200)


class ScriptedLLM(FakeLLMClient):
    def __init__(self) -> None:
        super().__init__(default_behavior)
        self.overrides: dict[str, Callable[[ProviderRequest], ProviderResponse | Exception]] = {}

    async def call(self, req: ProviderRequest) -> ProviderResponse:
        self.requests.append(req)
        fn = self.overrides.get(req.agent, default_behavior)
        out = fn(req)
        if isinstance(out, Exception):
            raise out
        return out


def invalid_json(req: ProviderRequest) -> ProviderResponse:
    return ProviderResponse("not json at all", 100, 10)


def server_error(req: ProviderRequest) -> Exception:
    return ProviderError("boom", status=500)


def daily_quota(req: ProviderRequest) -> Exception:
    return ProviderError("quota", status=429, daily_quota=True)
