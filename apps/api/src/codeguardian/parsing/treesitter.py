"""Tree-sitter access for JS/TS (and Python chunk boundaries). Degrades gracefully."""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

logger = logging.getLogger(__name__)


@lru_cache(maxsize=8)
def _parser(lang: str) -> Any | None:
    try:
        import tree_sitter as ts
        import tree_sitter_language_pack as tslp

        return ts.Parser(tslp.get_language(lang))  # type: ignore[arg-type]
    except Exception:  # grammar not available offline, etc.
        logger.warning("tree-sitter grammar unavailable", extra={"fields": {"lang": lang}})
        return None


def grammar_for(path: str, language: str) -> str | None:
    if language == "python":
        return "python"
    if language == "typescript":
        return "tsx" if path.endswith(".tsx") else "typescript"
    if language == "javascript":
        return "javascript"
    return None


def parse(path: str, language: str, text: str) -> Any | None:
    g = grammar_for(path, language)
    if g is None:
        return None
    p = _parser(g)
    if p is None:
        return None
    return p.parse(text.encode("utf-8"))


def top_level_spans(tree: Any) -> list[tuple[int, int, str]]:
    """(start_line, end_line, node_type) for each top-level statement, 1-based inclusive."""
    spans = []
    for node in tree.root_node.children:
        spans.append((node.start_point[0] + 1, node.end_point[0] + 1, node.type))
    return spans


def first_error_line(tree: Any) -> int | None:
    root = tree.root_node
    if not root.has_error:
        return None
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "ERROR" or node.is_missing:
            return node.start_point[0] + 1
        stack.extend(reversed(node.children))
    return root.start_point[0] + 1
