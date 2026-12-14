"""Shared category taxonomy for findings and evaluation labels (doc 10 §3)."""

from __future__ import annotations

from typing import Literal

TOP_LEVEL = ("security", "bug", "performance", "quality", "testing", "syntax", "informational")

SUBCATEGORIES: dict[str, tuple[str, ...]] = {
    "security": (
        "injection",
        "secrets",
        "hardcoded_secret",
        "crypto",
        "deserialization",
        "authz",
        "xss",
        "path_traversal",
        "ssrf",
        "other",
    ),
    "bug": ("logic", "null_handling", "async", "exception", "type", "resource_leak"),
    "performance": ("complexity", "io_in_loop", "memory", "blocking_call"),
    "quality": ("complexity", "duplication", "naming", "dead_code", "style"),
    "testing": ("missing_test", "untestable", "weak_assertion"),
    "syntax": ("parse_error",),
    "informational": ("suppression", "prompt_injection", "skipped"),
}

ALL_CATEGORIES: frozenset[str] = frozenset(
    f"{top}.{sub}" for top, subs in SUBCATEGORIES.items() for sub in subs
)

Severity = Literal["critical", "high", "medium", "low"]
SEVERITIES: tuple[str, ...] = ("critical", "high", "medium", "low")
SEVERITY_RANK = {s: i for i, s in enumerate(reversed(SEVERITIES))}  # low=0 .. critical=3

VerificationStatus = Literal["verified", "evidence_backed", "uncertain"]
SourceType = Literal["tool", "agent", "ast"]
FindingState = Literal["candidate", "shown", "rejected", "merged"]

AgentName = Literal["security", "bug", "quality", "performance", "testing"]
AGENT_NAMES: tuple[str, ...] = ("security", "bug", "quality", "performance", "testing")
# Priority order for the degradation ladder (doc 09 §3): most valuable agents first.
AGENT_PRIORITY: tuple[str, ...] = ("security", "bug", "performance", "quality", "testing")


def top_level(category: str) -> str:
    return category.split(".", 1)[0]


def is_valid_category(category: str) -> bool:
    return category in ALL_CATEGORIES


def cap_severity(severity: str, cap: str) -> str:
    return severity if SEVERITY_RANK[severity] <= SEVERITY_RANK[cap] else cap
