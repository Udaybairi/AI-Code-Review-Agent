"""Structured-output schemas sent to Gemini (response_schema) and re-validated by Pydantic."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1"


class LLMFinding(BaseModel):
    start_line: int = Field(description="First line of the issue (file line number as shown).")
    end_line: int = Field(description="Last line of the issue (inclusive).")
    category: str = Field(description="One of the allowed categories, e.g. security.injection.")
    severity: Literal["critical", "high", "medium", "low"]
    title: str = Field(description="Short title, under 80 characters.")
    explanation: str
    why_it_matters: str
    recommended_fix: str
    suggested_code: str = Field(description="Replacement code, or an empty string.")
    evidence_quote: str = Field(
        description="Exact code copied verbatim from the given lines that shows the issue."
    )
    rule_or_cwe: str = Field(description="CWE id or rule name, or an empty string.")
    self_confidence: float = Field(ge=0.0, le=1.0)


class FalsePositiveClaim(BaseModel):
    static_finding_ref: str = Field(description="The [S#] reference of a static finding.")
    reason: str


class AgentResponse(BaseModel):
    findings: list[LLMFinding]
    false_positive_claims: list[FalsePositiveClaim] = Field(default_factory=list)


class ConflictVerdict(BaseModel):
    verdict: Literal["a_correct", "b_correct", "both_valid", "neither"]
    severity: Literal["critical", "high", "medium", "low"]
    reasoning: str
