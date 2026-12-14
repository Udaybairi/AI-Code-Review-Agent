"""Secret detection and same-line redaction, run before any LLM call (doc 08 §3.4).

Each secret value is replaced by `<<REDACTED_SECRET_n>>` on the same line, so line
numbers never shift. We report the secret *type*, never the value or a prefix of it.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

PLACEHOLDER = "<<REDACTED_SECRET_{n}>>"
PLACEHOLDER_RE = re.compile(r"<<REDACTED_SECRET_\d+>>")


@dataclass(frozen=True)
class SecretHit:
    line: int  # 1-based
    kind: str
    start: int  # column offsets within the line
    end: int


_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("Stripe secret key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,}\b")),
    ("OpenAI-style API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{32,}\b")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{32,}\b")),
    (
        "JSON Web Token",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ),
    (
        "Private key",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY(?: BLOCK)?-----"),
    ),
    (
        "Credentials in URL",
        re.compile(
            r"[a-zA-Z][a-zA-Z0-9+.-]{1,20}://[^/\s:@'\"]{1,64}:(?P<secret>[^/\s@'\"]{3,128})@"
        ),
    ),
]

# name = "value" assignments where the name suggests a secret; value checked for entropy.
_ASSIGN = re.compile(
    r"""(?ix)
    (?P<name>\b[A-Za-z0-9_\-]*(?:secret|passw(?:or)?d|pwd|token|api[_-]?key|apikey|
        access[_-]?key|private[_-]?key|client[_-]?secret|auth)[A-Za-z0-9_\-]*)
    ["']?\s*(?::=|=|:)\s*
    (?P<q>["'`])(?P<value>[^"'`\n]{6,})(?P=q)
    """
)

_PLACEHOLDER_VALUES = {
    "changeme",
    "password",
    "your-api-key",
    "xxxxxx",
    "example",
    "secret",
    "dummy",
    "test",
    "todo",
    "<password>",
    "placeholder",
    "none",
    "null",
}


def shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    counts = {c: s.count(c) for c in set(s)}
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _looks_secret(value: str) -> bool:
    v = value.strip()
    if v.lower() in _PLACEHOLDER_VALUES or PLACEHOLDER_RE.search(v):
        return False
    if v.startswith(("${", "{{", "%(", "os.environ", "process.env")) or " " in v:
        return False
    if len(v) >= 16 and shannon_entropy(v) >= 3.0:
        return True
    # Short but non-trivial literals assigned to password-like names still count.
    return len(v) >= 6 and any(ch.isdigit() for ch in v) and any(ch.isalpha() for ch in v)


def find_secrets(text: str) -> list[SecretHit]:
    hits: list[SecretHit] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if len(line) > 5000:  # minified/generated: skip expensive scanning
            continue
        spans: list[tuple[int, int, str]] = []
        for kind, pat in _PATTERNS:
            for m in pat.finditer(line):
                # Patterns with a `secret` group redact only that part (e.g. a URL password).
                grp = "secret" if "secret" in pat.groupindex else 0
                spans.append((m.start(grp), m.end(grp), kind))
        for m in _ASSIGN.finditer(line):
            if _looks_secret(m.group("value")):
                spans.append((m.start("value"), m.end("value"), "Hardcoded credential"))
        # drop overlapping spans (keep the first/longest)
        spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
        last_end = -1
        for start, end, kind in spans:
            if start < last_end:
                continue
            hits.append(SecretHit(lineno, kind, start, end))
            last_end = end
    return hits


def redact(text: str) -> tuple[str, list[SecretHit]]:
    """Return redacted text (same number of lines) and the hits found."""
    hits = find_secrets(text)
    if not hits:
        return text, []
    by_line: dict[int, list[SecretHit]] = {}
    for h in hits:
        by_line.setdefault(h.line, []).append(h)
    lines = text.split("\n")
    counter = 0
    for lineno in sorted(by_line):
        line = lines[lineno - 1]
        # replace right-to-left so offsets stay valid
        for h in sorted(by_line[lineno], key=lambda x: x.start, reverse=True):
            counter += 1
            line = line[: h.start] + PLACEHOLDER.format(n=counter) + line[h.end :]
        lines[lineno - 1] = line
    return "\n".join(lines), hits
