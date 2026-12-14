"""Matching rule (doc 10 §4). Pure; unit-tested in CI."""

from __future__ import annotations

from dataclasses import dataclass, field

from harness.labels import Label


@dataclass(frozen=True)
class Prediction:
    file: str
    start: int
    end: int
    category: str
    confidence: float
    verification_status: str = "verified"
    severity: str = "medium"
    source: str = ""


@dataclass
class MatchResult:
    tp: list[tuple[Prediction, Label]] = field(default_factory=list)
    fp: list[Prediction] = field(default_factory=list)
    fn: list[Label] = field(default_factory=list)
    duplicates: list[tuple[Prediction, Label]] = field(default_factory=list)
    excluded: list[Prediction] = field(default_factory=list)  # matched an alternate


def top(category: str) -> str:
    return category.split(".", 1)[0]


def overlaps(p: Prediction, label: Label, tol: int) -> bool:
    return (
        p.file == label.file
        and p.start <= label.end + tol
        and p.end >= label.start - tol
        and top(p.category) == top(label.category)
    )


def distance(p: Prediction, label: Label) -> int:
    return abs(p.start - label.start) + abs(p.end - label.end)


def match(
    preds: list[Prediction],
    labels: list[Label],
    alternates: list[Label] | None = None,
    tol: int = 0,
) -> MatchResult:
    """Each label matches at most once: greedy by highest confidence, then smallest distance.
    Extra predictions on an already-matched label are duplicates (not FPs)."""
    res = MatchResult()
    matched: set[str] = set()
    ordered = sorted(preds, key=lambda p: -p.confidence)
    for p in ordered:
        candidates = [lb for lb in labels if overlaps(p, lb, tol)]
        free = sorted(
            (lb for lb in candidates if lb.id not in matched), key=lambda lb: distance(p, lb)
        )
        if free:
            matched.add(free[0].id)
            res.tp.append((p, free[0]))
        elif candidates:
            res.duplicates.append((p, min(candidates, key=lambda lb: distance(p, lb))))
        elif any(overlaps(p, a, tol) for a in alternates or []):
            res.excluded.append(p)
        else:
            res.fp.append(p)
    res.fn = [lb for lb in labels if lb.id not in matched]
    return res
