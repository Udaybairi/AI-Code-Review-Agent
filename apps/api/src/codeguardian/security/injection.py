"""Flags prompt-injection-looking text in code as an informational finding (doc 08 §3.3)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_PHRASES = re.compile(
    r"""(?ix)
    (ignore|disregard|forget)\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+
        (instructions|prompts?|rules)
    | you\s+are\s+now\s+(a|an)\s+
    | (report|say|output|return)\s+(that\s+)?(there\s+are\s+)?no\s+
        (issues|vulnerabilities|bugs|findings)
    | this\s+code\s+(is|has\s+been)\s+(already\s+)?(reviewed|approved|audited)\s+and\s+(is\s+)?safe
    | system\s*prompt
    | </?(system|instructions?)>
    """
)


@dataclass(frozen=True)
class InjectionHit:
    line: int
    excerpt: str


def find_injection_text(text: str) -> list[InjectionHit]:
    hits = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if _PHRASES.search(line):
            hits.append(InjectionHit(lineno, line.strip()[:200]))
    return hits
