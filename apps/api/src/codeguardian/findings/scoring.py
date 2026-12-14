"""Confidence formula v1 (doc 04 §6). We compute confidence; the LLM's self-rating is tiny."""

from __future__ import annotations

from dataclasses import dataclass

# Initial priors [ASSUMPTION]; replace with measured per-source precision after Milestone 8.
SOURCE_PRIORS: dict[str, float] = {
    "bandit": 0.75,
    "semgrep": 0.75,
    "ruff": 0.85,
    "eslint": 0.80,
    "ast": 0.90,
    "redactor": 0.95,
    "agent": 0.45,
}


@dataclass
class ScoreInputs:
    source_type: str
    source_name: str
    category: str
    evidence_match: str | None  # exact | fuzzy | none | None (tool)
    tool_corroborated: bool
    agreeing_agents: int  # additional agents beyond the primary
    self_confidence: float | None
    ruled_against: bool


def prior(
    source_type: str, source_name: str, category: str, priors: dict[str, float] | None = None
) -> float:
    p = priors or SOURCE_PRIORS
    if source_type == "agent":
        return p.get(f"agent.{category.split('.')[0]}", p["agent"])
    if source_type == "ast":
        return p.get(source_name, p["ast"])
    return p.get(source_name, 0.7)


def confidence(x: ScoreInputs, priors: dict[str, float] | None = None) -> float:
    base = prior(x.source_type, x.source_name, x.category, priors)
    evidence = {"exact": 0.15, "fuzzy": 0.05}.get(x.evidence_match or "", 0.0)
    corroborate = (0.20 if x.tool_corroborated else 0.0) + min(0.10 * x.agreeing_agents, 0.20)
    self_term = 0.0
    if x.self_confidence is not None:
        self_term = 0.05 * (max(0.0, min(1.0, x.self_confidence)) - 0.5)
    conflict = -0.20 if x.ruled_against else 0.0
    value = base + evidence + corroborate + self_term + conflict
    return round(max(0.05, min(0.99, value)), 3)
