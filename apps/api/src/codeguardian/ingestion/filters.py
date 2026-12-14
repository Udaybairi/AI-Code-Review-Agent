"""Which files we review, and normalization of their content (doc 08 §3.2, §3.7)."""

from __future__ import annotations

from codeguardian.core.config import Settings
from codeguardian.ingestion.models import IngestedFile, sha256_bytes
from codeguardian.security.redaction import redact

LANG_BY_EXT = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
}

SKIP_DIRS = {
    "node_modules",
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "dist",
    "build",
    ".next",
    "vendor",
    "third_party",
    "site-packages",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    "coverage",
    ".idea",
    ".vscode",
}
# Analyzer configs inside submitted code are never used (doc 08 §3.1); we don't extract them.
SKIP_NAMES_PREFIX = (".eslintrc", "eslint.config.", ".semgrepignore", ".bandit", "ruff.toml")


def language_for(path: str) -> str | None:
    lower = path.lower()
    for ext, lang in LANG_BY_EXT.items():
        if lower.endswith(ext):
            return lang
    return None


def accept_path(path: str) -> str | None:
    """None if we should extract/review the file, else the skip reason."""
    parts = path.split("/")
    if any(p in SKIP_DIRS for p in parts[:-1]):
        return "vendored_or_generated_dir"
    name = parts[-1]
    if name.startswith(SKIP_NAMES_PREFIX):
        return "analyzer_config_ignored"
    if name.endswith((".min.js", ".bundle.js", ".d.ts")):
        return "minified_or_generated"
    if language_for(path) is None:
        return "unsupported_file_type"
    return None


def build_file(path: str, raw: bytes, settings: Settings) -> IngestedFile:
    """Decode, sanity-check and redact one file. Raw bytes are never persisted."""
    language = language_for(path) or "other"
    sha = sha256_bytes(raw)

    def skipped(reason: str, lines: int = 0) -> IngestedFile:
        return IngestedFile(path, language, None, sha, len(raw), lines, True, reason)

    if b"\x00" in raw:
        return skipped("binary_content")
    text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    line_count = len(lines) - (1 if text.endswith("\n") else 0)
    line_count = max(line_count, 1)
    if line_count > settings.max_lines_per_file:
        return skipped("too_many_lines", line_count)
    if len(text) / line_count > 1000:
        return skipped("minified", line_count)
    redacted, hits = redact(text)
    return IngestedFile(path, language, redacted, sha, len(raw), line_count, False, None, hits)
