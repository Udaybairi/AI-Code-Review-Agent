"""Per-review temp directory holding the *redacted* files.

Analyzers run on redacted content, so tool messages (e.g. Bandit's hardcoded
password text) can never echo a secret into the database. Because the redacted
content is also stored in `files.content_redacted`, a workspace lost to a restart
(Render's ephemeral disk) can be rebuilt from the DB, which makes resume possible.
"""

from __future__ import annotations

import shutil
import tempfile
import time
from pathlib import Path

from codeguardian.security.archive import normalize_member_name

PREFIX = "cg-review-"


def workspace_root(base: Path | None) -> Path:
    root = base or Path(tempfile.gettempdir())
    root.mkdir(parents=True, exist_ok=True)
    return root


def workspace_path(base: Path | None, review_id: str) -> Path:
    return workspace_root(base) / f"{PREFIX}{review_id}"


def materialize(base: Path | None, review_id: str, files: list[tuple[str, str]]) -> Path:
    """Write (path, content) pairs to the workspace; idempotent."""
    ws = workspace_path(base, review_id)
    ws.mkdir(parents=True, exist_ok=True)
    root = ws.resolve()
    for rel, content in files:
        rel = normalize_member_name(rel)
        target = (ws / rel).resolve()
        if root not in target.parents:
            raise ValueError("path escapes workspace")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return ws


def cleanup(base: Path | None, review_id: str) -> None:
    shutil.rmtree(workspace_path(base, review_id), ignore_errors=True)


def sweep_stale(base: Path | None, max_age_hours: float) -> int:
    root = workspace_root(base)
    cutoff = time.time() - max_age_hours * 3600
    removed = 0
    for p in root.glob(f"{PREFIX}*"):
        try:
            if p.is_dir() and p.stat().st_mtime < cutoff:
                shutil.rmtree(p, ignore_errors=True)
                removed += 1
        except OSError:
            continue
    return removed
