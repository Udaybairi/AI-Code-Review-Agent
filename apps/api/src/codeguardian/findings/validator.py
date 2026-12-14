"""Deterministic validator for LLM findings (doc 04 §6). Pure functions, no I/O, no LLM."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

from codeguardian.findings.taxonomy import SEVERITIES, cap_severity, is_valid_category, top_level

MAX_RANGE_LINES = 30
FUZZY_THRESHOLD = 0.9
QUOTE_WINDOW = 2
REPAIR_SEARCH_RADIUS = 15

RejectionReason = Literal[
    "unknown_file",
    "bad_line_range",
    "quote_mismatch",
    "invalid_category",
    "invalid_severity",
    "category_not_allowed",
    "range_too_wide",
]


@dataclass
class Candidate:
    file_id: str
    start_line: int
    end_line: int
    category: str
    severity: str
    quote: str | None
    agent: str | None = None


@dataclass
class ValidationResult:
    ok: bool
    start_line: int
    end_line: int
    severity: str
    verification_status: str  # evidence_backed | uncertain
    evidence_match: str  # exact | fuzzy | none
    rejection_reason: RejectionReason | None = None


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _window(lines: list[str], start: int, end: int, pad: int) -> str:
    lo = max(1, start - pad)
    hi = min(len(lines), end + pad)
    return normalize(" ".join(lines[lo - 1 : hi]))


def _fuzzy_locate(
    lines: list[str], quote_n: str, start: int, span: int
) -> tuple[int, int, float] | None:
    """Find the best window near `start` whose text is ≥ FUZZY_THRESHOLD similar to the quote."""
    best: tuple[int, int, float] | None = None
    q_lines = max(1, span)
    lo = max(1, start - REPAIR_SEARCH_RADIUS)
    hi = min(len(lines), start + REPAIR_SEARCH_RADIUS)
    for s in range(lo, hi + 1):
        for width in {q_lines, q_lines + 1, max(1, q_lines - 1)}:
            e = min(len(lines), s + width - 1)
            text = normalize(" ".join(lines[s - 1 : e]))
            if not text:
                continue
            if quote_n in text:
                ratio = 1.0
            else:
                ratio = SequenceMatcher(None, quote_n, text, autojunk=False).ratio()
            if (
                best is None
                or ratio > best[2]
                or (ratio == best[2] and abs(s - start) < abs(best[0] - start))
            ):
                best = (s, e, ratio)
    if best and best[2] >= FUZZY_THRESHOLD:
        return best
    return None


def validate(
    cand: Candidate,
    file_lines: dict[str, list[str]],
    allowed_top_level: str | None = None,
) -> ValidationResult:
    """Rules, in order: file → lines → quote → enums → severity cap (doc 04 §6)."""

    def reject(reason: RejectionReason) -> ValidationResult:
        return ValidationResult(
            False, cand.start_line, cand.end_line, cand.severity, "uncertain", "none", reason
        )

    # 1. file exists in this review
    lines = file_lines.get(cand.file_id)
    if lines is None:
        return reject("unknown_file")
    n = len(lines)
    # 2. line range sane
    start, end = cand.start_line, cand.end_line
    if not (1 <= start <= end <= n):
        return reject("bad_line_range")
    if end - start + 1 > MAX_RANGE_LINES:
        return reject("range_too_wide")
    # 4 (checked before quote so we don't spend time on garbage). Enums.
    if not is_valid_category(cand.category):
        return reject("invalid_category")
    if allowed_top_level and top_level(cand.category) != allowed_top_level:
        return reject("category_not_allowed")
    if cand.severity not in SEVERITIES:
        return reject("invalid_severity")
    # 3. quote check
    severity = cand.severity
    quote_n = normalize(cand.quote or "")
    if not quote_n:
        status, match = "uncertain", "none"
    elif quote_n in _window(lines, start, end, QUOTE_WINDOW):
        status, match = "evidence_backed", "exact"
    else:
        located = _fuzzy_locate(lines, quote_n, start, end - start + 1)
        if located is None:
            # A quote that doesn't exist in the code is a fabrication.
            return reject("quote_mismatch")
        start, end, ratio = located
        status, match = "evidence_backed", "exact" if ratio == 1.0 else "fuzzy"
    # 5. severity cap for uncertain findings
    if status == "uncertain":
        severity = cap_severity(severity, "medium")
    return ValidationResult(True, start, end, severity, status, match)
