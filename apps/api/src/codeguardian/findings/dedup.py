"""Group findings that describe the same issue, and detect conflicts (doc 04 §7). Pure."""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher

from codeguardian.findings.fingerprint import line_bucket
from codeguardian.findings.taxonomy import SEVERITY_RANK, top_level

EVIDENCE_RANK = {"verified": 3, "evidence_backed": 2, "uncertain": 1}


@dataclass
class DedupItem:
    id: str
    file_id: str
    start_line: int
    end_line: int
    category: str
    severity: str
    source_type: str  # tool|agent|ast
    source_name: str
    verification_status: str
    title: str
    confidence_hint: float = 0.0


@dataclass
class Group:
    primary: DedupItem
    members: list[DedupItem] = field(default_factory=list)  # excluding primary

    @property
    def all(self) -> list[DedupItem]:
        return [self.primary, *self.members]

    @property
    def tool_corroborated(self) -> bool:
        return any(m.source_type in ("tool", "ast") for m in self.all) and any(
            m.source_type == "agent" for m in self.all
        )

    @property
    def agent_names(self) -> set[str]:
        return {m.source_name for m in self.all if m.source_type == "agent"}


@dataclass
class ConflictPair:
    a: DedupItem
    b: DedupItem
    kind: str  # severity_disagreement | false_positive_claim
    note: str = ""


def _overlap(a: DedupItem, b: DedupItem, tol: int = 1) -> bool:
    return a.start_line <= b.end_line + tol and a.end_line >= b.start_line - tol


def _same_issue(a: DedupItem, b: DedupItem) -> bool:
    if a.file_id != b.file_id:
        return False
    if a.category == b.category and line_bucket(a.start_line) == line_bucket(b.start_line):
        return True
    if top_level(a.category) != top_level(b.category) or not _overlap(a, b):
        return False
    # Adjacent buckets / sibling subcategories: merge only when the claims look alike.
    if a.category == b.category:
        return True
    sim = SequenceMatcher(None, a.title.lower(), b.title.lower()).ratio()
    return sim >= 0.6


def _primary_key(item: DedupItem) -> tuple[int, int, int, float, int, str]:
    """Deterministic primary choice: strongest evidence, static over LLM, then the highest
    severity (so a group is never shown below its most severe tool finding), then a stable
    tie-break. Without the tie-break the result depended on DB row order."""
    src = 1 if item.source_type in ("tool", "ast") else 0  # static findings anchor groups
    return (
        EVIDENCE_RANK.get(item.verification_status, 0),
        src,
        SEVERITY_RANK[item.severity],
        item.confidence_hint,
        -item.start_line,
        item.id,
    )


def group_findings(items: list[DedupItem]) -> list[Group]:
    """Greedy grouping; static findings are preferred as primaries and are never dropped."""
    ordered = sorted(items, key=_primary_key, reverse=True)
    groups: list[Group] = []
    for item in ordered:
        for g in groups:
            if _same_issue(g.primary, item):
                # Two findings from the same tool with different rules are distinct issues.
                if (
                    item.source_type != "agent"
                    and g.primary.source_type != "agent"
                    and item.category != g.primary.category
                ):
                    continue
                g.members.append(item)
                break
        else:
            groups.append(Group(item))
    return groups


def detect_conflicts(groups: list[Group]) -> list[ConflictPair]:
    """Severity disagreements of ≥ 2 levels inside a group are conflicts."""
    out: list[ConflictPair] = []
    for g in groups:
        for m in g.members:
            gap = abs(SEVERITY_RANK[g.primary.severity] - SEVERITY_RANK[m.severity])
            if gap >= 2:
                out.append(ConflictPair(g.primary, m, "severity_disagreement"))
    return out
