"""One adapter per tool: build argv with *our* config, parse JSON, map to RawFinding."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from codeguardian.analyzers.base import (
    NO_PHONE_HOME,
    ProcResult,
    ToolResult,
    ToolTimeout,
    minimal_env,
    rel_path,
    run_process,
    which,
)
from codeguardian.core.config import Settings
from codeguardian.findings.schema import EvidenceItem, RawFinding

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------------------
# category mapping
# ---------------------------------------------------------------------------------------
BANDIT_CATEGORY = {
    "B102": "security.injection",
    "B307": "security.injection",
    "B608": "security.injection",
    "B602": "security.injection",
    "B603": "security.injection",
    "B604": "security.injection",
    "B605": "security.injection",
    "B606": "security.injection",
    "B607": "security.injection",
    "B609": "security.injection",
    "B610": "security.injection",
    "B611": "security.injection",
    "B701": "security.xss",
    "B702": "security.xss",
    "B703": "security.xss",
    "B105": "security.hardcoded_secret",
    "B106": "security.hardcoded_secret",
    "B107": "security.hardcoded_secret",
    "B301": "security.deserialization",
    "B302": "security.deserialization",
    "B403": "security.deserialization",
    "B506": "security.deserialization",
    "B303": "security.crypto",
    "B304": "security.crypto",
    "B305": "security.crypto",
    "B311": "security.crypto",
    "B324": "security.crypto",
    "B413": "security.crypto",
    "B501": "security.crypto",
    "B502": "security.crypto",
    "B503": "security.crypto",
    "B504": "security.crypto",
    "B505": "security.crypto",
    "B310": "security.ssrf",
    "B113": "bug.resource_leak",
    "B108": "security.path_traversal",
    "B202": "security.path_traversal",
    "B201": "security.other",
    "B104": "security.other",
    "B110": "bug.exception",
    "B112": "bug.exception",
    "B101": "quality.style",
}
SEVERITY_MAP = {
    "HIGH": "high",
    "MEDIUM": "medium",
    "LOW": "low",
    "ERROR": "high",
    "WARNING": "medium",
    "INFO": "low",
    "CRITICAL": "critical",
}

RUFF_PREFIX_CATEGORY = [
    ("S", "security.other"),
    # ASYNC2xx = blocking calls inside async functions; ASYNC1xx = async API misuse.
    ("ASYNC2", "performance.blocking_call"),
    ("ASYNC", "bug.async"),
    ("B006", "bug.logic"),
    ("B008", "bug.logic"),
    ("B", "bug.logic"),
    ("F821", "bug.null_handling"),
    ("F", "quality.dead_code"),
    ("E722", "bug.exception"),
    ("BLE", "bug.exception"),
    ("PERF", "performance.complexity"),
    ("C90", "quality.complexity"),
    ("SIM", "quality.style"),
    ("PL", "quality.style"),
    ("E", "quality.style"),
    ("W", "quality.style"),
    ("N", "quality.naming"),
    ("UP", "quality.style"),
    ("RUF", "quality.style"),
]
RUFF_SEVERITY = {
    "F821": "high",
    "B006": "medium",
    "E722": "medium",
    "ASYNC": "medium",
    "S": "medium",
    "F": "low",
    "B": "medium",
}

ESLINT_CATEGORY = {
    "no-eval": "security.injection",
    "no-implied-eval": "security.injection",
    "no-new-func": "security.injection",
    "no-script-url": "security.xss",
    "no-unsafe-finally": "bug.exception",
    "no-unreachable": "quality.dead_code",
    "no-unused-vars": "quality.dead_code",
    "@typescript-eslint/no-unused-vars": "quality.dead_code",
    "eqeqeq": "bug.type",
    "no-dupe-keys": "bug.logic",
    "no-self-compare": "bug.logic",
    "no-constant-condition": "bug.logic",
    "no-cond-assign": "bug.logic",
    "no-unsafe-negation": "bug.logic",
    "use-isnan": "bug.logic",
    "valid-typeof": "bug.type",
    "no-undef": "bug.null_handling",
    "require-atomic-updates": "bug.async",
    "no-await-in-loop": "performance.io_in_loop",
    "no-async-promise-executor": "bug.async",
    "no-promise-executor-return": "bug.async",
    "no-fallthrough": "bug.logic",
    "no-empty": "bug.exception",
    "no-prototype-builtins": "bug.logic",
    "complexity": "quality.complexity",
    "max-depth": "quality.complexity",
    "no-useless-catch": "quality.style",
    "no-var": "quality.style",
    "prefer-const": "quality.style",
}
ESLINT_SEVERITY = {"security": "high", "bug": "medium", "performance": "medium", "quality": "low"}


def ruff_category(code: str) -> str:
    # Ruff's flake8-bandit rules mirror Bandit IDs (S608 == B608).
    if code.startswith("S") and code[1:].isdigit():
        return BANDIT_CATEGORY.get("B" + code[1:], "security.other")
    for prefix, cat in RUFF_PREFIX_CATEGORY:
        if code.startswith(prefix):
            return cat
    return "quality.style"


def ruff_severity(code: str) -> str:
    for prefix, sev in RUFF_SEVERITY.items():
        if code.startswith(prefix):
            return sev
    return "low"


# ---------------------------------------------------------------------------------------
# parsers (pure, unit-tested with captured tool output)
# ---------------------------------------------------------------------------------------
def parse_ruff(stdout: bytes, ws: Path) -> list[RawFinding]:
    items = json.loads(stdout or b"[]")
    out = []
    for it in items:
        code = it.get("code") or "syntax"
        start = int(it["location"]["row"])
        end = int((it.get("end_location") or it["location"])["row"])
        category = (
            "syntax.parse_error"
            if code == "syntax" or it.get("code") is None
            else ruff_category(code)
        )
        out.append(
            RawFinding(
                path=rel_path(ws, it["filename"]),
                start_line=max(start, 1),
                end_line=max(end, start, 1),
                category=category,
                severity="high" if category.startswith("syntax") else ruff_severity(code),
                title=f"{code}: {it.get('message', '')}"[:200],
                source_type="tool",
                source_name="ruff",
                rule_id=code,
                explanation=it.get("message", ""),
                recommended_fix=(it.get("fix") or {}).get("message"),
                evidence=[
                    EvidenceItem("tool_output", it.get("message"), start, end, "ruff", "tool", code)
                ],
            )
        )
    return out


def parse_bandit(stdout: bytes, ws: Path) -> list[RawFinding]:
    data = json.loads(stdout or b"{}")
    out = []
    for it in data.get("results", []):
        test_id = it.get("test_id", "")
        rng = it.get("line_range") or [it["line_number"]]
        start, end = int(min(rng)), int(max(rng))
        cwe = (it.get("issue_cwe") or {}).get("id")
        sev = SEVERITY_MAP.get(it.get("issue_severity", "LOW"), "low")
        out.append(
            RawFinding(
                path=rel_path(ws, it["filename"]),
                start_line=start,
                end_line=min(end, start + 29),
                category=BANDIT_CATEGORY.get(test_id, "security.other"),
                severity=sev,
                title=f"{test_id} {it.get('test_name', '')}: {it.get('issue_text', '')}"[:200],
                source_type="tool",
                source_name="bandit",
                rule_id=test_id,
                explanation=it.get("issue_text", ""),
                why_it_matters=f"CWE-{cwe}" if cwe else None,
                evidence=[
                    EvidenceItem(
                        "tool_output", it.get("issue_text"), start, end, "bandit", "tool", test_id
                    )
                ],
            )
        )
    return out


def parse_semgrep(stdout: bytes, ws: Path) -> list[RawFinding]:
    data = json.loads(stdout or b"{}")
    out = []
    for it in data.get("results", []):
        extra = it.get("extra", {})
        meta = extra.get("metadata", {})
        start, end = int(it["start"]["line"]), int(it["end"]["line"])
        rule = it.get("check_id", "").rsplit(".", 1)[-1]
        out.append(
            RawFinding(
                path=rel_path(ws, it["path"]),
                start_line=start,
                end_line=min(end, start + 29),
                category=meta.get("cg_category", "security.other"),
                severity=SEVERITY_MAP.get(extra.get("severity", "WARNING"), "medium"),
                title=extra.get("message", rule)[:200],
                source_type="tool",
                source_name="semgrep",
                rule_id=rule,
                explanation=extra.get("message", ""),
                why_it_matters=", ".join(meta.get("cwe", []))
                if isinstance(meta.get("cwe"), list)
                else meta.get("cwe"),
                evidence=[
                    EvidenceItem(
                        "tool_output", extra.get("message"), start, end, "semgrep", "tool", rule
                    )
                ],
            )
        )
    return out


def parse_eslint(stdout: bytes, ws: Path) -> list[RawFinding]:
    data = json.loads(stdout or b"[]")
    out = []
    for f in data:
        path = rel_path(ws, f["filePath"])
        for m in f.get("messages", []):
            rule = m.get("ruleId")
            start = int(m.get("line") or 1)
            end = int(m.get("endLine") or start)
            if rule is None:  # parse error
                category, sev = "syntax.parse_error", "high"
                rule = "parse-error"
            else:
                category = ESLINT_CATEGORY.get(rule, "quality.style")
                sev = ESLINT_SEVERITY.get(category.split(".")[0], "low")
            out.append(
                RawFinding(
                    path=path,
                    start_line=start,
                    end_line=max(end, start),
                    category=category,
                    severity=sev,
                    title=f"{rule}: {m.get('message', '')}"[:200],
                    source_type="tool",
                    source_name="eslint",
                    rule_id=rule,
                    explanation=m.get("message", ""),
                    evidence=[
                        EvidenceItem(
                            "tool_output", m.get("message"), start, end, "eslint", "tool", rule
                        )
                    ],
                )
            )
    return out


# ---------------------------------------------------------------------------------------
# runners
# ---------------------------------------------------------------------------------------
async def _guarded(tool: str, coro) -> ToolResult:  # type: ignore[no-untyped-def]
    try:
        return await coro
    except ToolTimeout as e:
        return ToolResult(tool, "timeout", error=str(e))
    except (json.JSONDecodeError, KeyError, ValueError, TypeError) as e:
        logger.warning("tool output unparseable", extra={"fields": {"tool": tool}})
        return ToolResult(tool, "failed", error=f"unparseable output: {type(e).__name__}")
    except OSError as e:
        return ToolResult(tool, "failed", error=str(e))


def _err(proc: ProcResult) -> str:
    return proc.stderr.decode(errors="replace")[-500:]


async def run_ruff(ws: Path, py_files: list[str], s: Settings) -> ToolResult:
    exe = which("ruff")
    if not exe:
        return ToolResult("ruff", "unavailable", error="ruff not installed")
    if not py_files:
        return ToolResult("ruff", "ok")
    cfg = s.analyzer_configs_dir / "ruff" / "ruff.toml"

    async def go() -> ToolResult:
        # Explicit --config: in-repo pyproject/ruff.toml are not consulted; no cache files.
        args = [
            exe,
            "check",
            "--config",
            str(cfg),
            "--no-cache",
            "--exit-zero",
            "--output-format",
            "json",
            "--no-fix",
            "--",
            *py_files,
        ]
        proc = await run_process(args, ws, s.analyzer_timeout_s, s.analyzer_memory_mb)
        if proc.returncode not in (0, 1):
            return ToolResult("ruff", "failed", latency_ms=proc.latency_ms, error=_err(proc))
        return ToolResult("ruff", "ok", parse_ruff(proc.stdout, ws), proc.latency_ms)

    return await _guarded("ruff", go())


async def run_bandit(ws: Path, py_files: list[str], s: Settings) -> ToolResult:
    exe = which("bandit")
    if not exe:
        return ToolResult("bandit", "unavailable", error="bandit not installed")
    if not py_files:
        return ToolResult("bandit", "ok")
    cfg = s.analyzer_configs_dir / "bandit" / "bandit.yaml"

    async def go() -> ToolResult:
        # --ignore-nosec: suppressions are reported separately, not silently honored.
        args = [exe, "-f", "json", "-q", "-c", str(cfg), "--ignore-nosec", *py_files]
        proc = await run_process(args, ws, s.analyzer_timeout_s, s.analyzer_memory_mb)
        if proc.returncode not in (0, 1) or not proc.stdout.strip():
            return ToolResult("bandit", "failed", latency_ms=proc.latency_ms, error=_err(proc))
        return ToolResult("bandit", "ok", parse_bandit(proc.stdout, ws), proc.latency_ms)

    return await _guarded("bandit", go())


async def run_semgrep(ws: Path, files: list[str], s: Settings) -> ToolResult:
    if not s.semgrep_enabled:
        return ToolResult("semgrep", "unavailable", error="disabled by config")
    exe = which("semgrep")
    if not exe:
        return ToolResult("semgrep", "unavailable", error="semgrep not installed")
    if not files:
        return ToolResult("semgrep", "ok")
    rules = s.analyzer_configs_dir / "semgrep" / "rules.yml"

    async def go() -> ToolResult:
        # Pinned local rules only: never `--config auto` (network); metrics off.
        args = [
            exe,
            "scan",
            "--config",
            str(rules),
            "--json",
            "--metrics=off",
            "--disable-version-check",
            "--no-git-ignore",
            "--quiet",
            "-j",
            "1",
            "--timeout",
            "20",
            "--max-target-bytes",
            "1000000",
            *files,
        ]
        env = minimal_env(NO_PHONE_HOME)
        proc = await run_process(args, ws, s.analyzer_timeout_s * 2, s.semgrep_memory_mb, env)
        if proc.returncode not in (0, 1) or not proc.stdout.strip():
            return ToolResult("semgrep", "failed", latency_ms=proc.latency_ms, error=_err(proc))
        return ToolResult("semgrep", "ok", parse_semgrep(proc.stdout, ws), proc.latency_ms)

    return await _guarded("semgrep", go())


async def run_eslint(ws: Path, js_files: list[str], s: Settings) -> ToolResult:
    if not s.eslint_enabled:
        return ToolResult("eslint", "unavailable", error="disabled by config")
    base = s.analyzer_configs_dir / "eslint"
    exe = base / "node_modules" / ".bin" / "eslint"
    node = which("node")
    if not exe.exists() or not node:
        return ToolResult(
            "eslint",
            "unavailable",
            error="eslint not installed (pnpm install in packages/analyzer-configs)",
        )
    if not js_files:
        return ToolResult("eslint", "ok")
    cfg = base / "eslint.config.mjs"

    async def go() -> ToolResult:
        # Our flat config, explicitly passed; plugins resolve from *our* node_modules;
        # inline `eslint-disable` comments are ignored (--no-inline-config).
        args = [
            str(exe),
            "--config",
            str(cfg),
            "--no-inline-config",
            "--format",
            "json",
            "--no-warn-ignored",
            *js_files,
        ]
        proc = await run_process(args, ws, s.analyzer_timeout_s, s.analyzer_memory_mb * 2)
        if proc.returncode not in (0, 1) or not proc.stdout.strip():
            return ToolResult("eslint", "failed", latency_ms=proc.latency_ms, error=_err(proc))
        return ToolResult("eslint", "ok", parse_eslint(proc.stdout, ws), proc.latency_ms)

    return await _guarded("eslint", go())
