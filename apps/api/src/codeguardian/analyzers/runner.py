"""Run all static tools concurrently over a workspace (one graph node, doc 04 §1)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from codeguardian.analyzers.adapters import run_bandit, run_eslint, run_ruff, run_semgrep
from codeguardian.analyzers.base import ToolResult
from codeguardian.core.config import Settings


async def run_static_tools(
    ws: Path, files: list[tuple[str, str]], settings: Settings
) -> list[ToolResult]:
    """files: (relative path, language)."""
    py = [p for p, lang in files if lang == "python"]
    js = [p for p, lang in files if lang in ("javascript", "typescript")]
    results = await asyncio.gather(
        run_ruff(ws, py, settings),
        run_bandit(ws, py, settings),
        run_semgrep(ws, py + js, settings),
        run_eslint(ws, js, settings),
    )
    return list(results)
