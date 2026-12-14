from __future__ import annotations

import hashlib
import re

LINE_BUCKET = 5


def normalize_rule(rule_id: str | None) -> str:
    if not rule_id:
        return ""
    return re.sub(r"[^a-z0-9]", "", rule_id.lower())


def line_bucket(start_line: int) -> int:
    return (start_line - 1) // LINE_BUCKET


def fingerprint(file_id: str, category: str, start_line: int, rule_id: str | None = None) -> str:
    """sha256(file, category, normalized rule/CWE, line bucket) (doc 04 §6 rule 6).

    The rule is deliberately *not* included for cross-source matching: Bandit says
    "B608" while an agent says "CWE-89". Dedup therefore keys on (file, category,
    bucket); the rule-specific variant is used only to collapse same-source repeats.
    """
    raw = f"{file_id}|{category}|{line_bucket(start_line)}"
    if rule_id:
        raw += f"|{normalize_rule(rule_id)}"
    return hashlib.sha256(raw.encode()).hexdigest()
