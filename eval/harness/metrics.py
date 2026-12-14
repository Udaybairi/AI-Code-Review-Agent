"""Metrics (doc 10 §5). Every number in a report comes from here."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from harness.matcher import MatchResult, top

BUCKETS = [(0.0, 0.5), (0.5, 0.7), (0.7, 0.85), (0.85, 1.01)]
SEV = ["low", "medium", "high", "critical"]


def prf(tp: int, fp: int, fn: int) -> dict[str, Any]:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f1 = 2 * p * r / (p + r) if p is not None and r is not None and p + r else None
    rnd = lambda x: round(x, 3) if x is not None else None  # noqa: E731
    return {"tp": tp, "fp": fp, "fn": fn, "precision": rnd(p), "recall": rnd(r), "f1": rnd(f1)}


def summarize(results: list[MatchResult]) -> dict[str, Any]:
    tp = sum(len(r.tp) for r in results)
    fp = sum(len(r.fp) for r in results)
    fn = sum(len(r.fn) for r in results)
    per: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for r in results:
        for _, lb in r.tp:
            per[top(lb.category)][0] += 1
        for p in r.fp:
            per[top(p.category)][1] += 1
        for lb in r.fn:
            per[top(lb.category)][2] += 1
    sev_exact = sev_close = 0
    sub_exact = 0
    widths = []
    for r in results:
        for p, lb in r.tp:
            d = abs(SEV.index(p.severity) - SEV.index(lb.severity)) if p.severity in SEV else 9
            sev_exact += d == 0
            sev_close += d <= 1
            sub_exact += p.category == lb.category
        for p in [p for p, _ in r.tp] + r.fp:
            widths.append(p.end - p.start + 1)
    return {
        "overall": prf(tp, fp, fn),
        "per_category": {k: prf(*v) for k, v in sorted(per.items())},
        "duplicates": sum(len(r.duplicates) for r in results),
        "excluded_alternates": sum(len(r.excluded) for r in results),
        "severity_agreement": {"exact": sev_exact, "within_1": sev_close, "of": tp},
        "subcategory_exact": {"matched": sub_exact, "of": tp},
        "avg_predicted_range_width": round(sum(widths) / len(widths), 2) if widths else None,
    }


def calibration(results: list[MatchResult]) -> list[dict[str, Any]]:
    out = []
    for lo, hi in BUCKETS:
        tp = sum(1 for r in results for p, _ in r.tp if lo <= p.confidence < hi)
        fp = sum(1 for r in results for p in r.fp if lo <= p.confidence < hi)
        out.append(
            {
                "bucket": [lo, min(hi, 1.0)],
                "tp": tp,
                "fp": fp,
                "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            }
        )
    return out


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 3)
