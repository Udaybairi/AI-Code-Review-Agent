"""In-memory finding representation used by analyzers, agents and the pure functions."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class EvidenceItem:
    kind: str  # quote|tool_output|ast_fact|corroboration|note
    content: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    source_name: str | None = None
    source_type: str | None = None
    rule_id: str | None = None


@dataclass
class RawFinding:
    path: str
    start_line: int
    end_line: int
    category: str
    severity: str
    title: str
    source_type: str  # tool|agent|ast
    source_name: str
    explanation: str = ""
    why_it_matters: str | None = None
    recommended_fix: str | None = None
    suggested_code: str | None = None
    rule_id: str | None = None
    self_confidence: float | None = None
    evidence: list[EvidenceItem] = field(default_factory=list)
