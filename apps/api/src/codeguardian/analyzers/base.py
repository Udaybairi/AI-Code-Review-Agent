"""Subprocess execution for analyzers with timeouts and memory limits (doc 08 §3.1).

shell=False, argument lists only, minimal env (no API keys in the child), cwd set to
the workspace, RLIMIT_AS memory limit and a wall-clock timeout.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from codeguardian.findings.schema import RawFinding

SAFE_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "HOME", "TMPDIR", "SYSTEMROOT")
# Analyzers must not make network calls (doc 08 §3.1): no metrics, no version checks.
NO_PHONE_HOME = {"SEMGREP_SEND_METRICS": "off", "SEMGREP_ENABLE_VERSION_CHECK": "0"}


@dataclass
class ToolResult:
    tool: str
    status: str  # ok|failed|timeout|unavailable
    findings: list[RawFinding] = field(default_factory=list)
    latency_ms: int = 0
    error: str | None = None
    version: str | None = None


@dataclass
class ProcResult:
    returncode: int
    stdout: bytes
    stderr: bytes
    latency_ms: int


class ToolTimeout(Exception):
    pass


def minimal_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: os.environ[k] for k in SAFE_ENV_KEYS if k in os.environ}
    # Make sure tools installed next to our interpreter (the venv) are found.
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")])
    env.update(extra or {})
    return env


def _limits(memory_mb: int):  # type: ignore[no-untyped-def]
    def apply() -> None:  # runs in the child before exec (POSIX only)
        try:
            import resource

            limit = memory_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        except (ImportError, ValueError, OSError):
            pass

    return apply


async def run_process(
    args: list[str],
    cwd: Path,
    timeout_s: float,
    memory_mb: int,
    env: dict[str, str] | None = None,
) -> ProcResult:
    t0 = time.monotonic()
    kwargs: dict[str, object] = {}
    if os.name == "posix" and memory_mb > 0:
        kwargs["preexec_fn"] = _limits(memory_mb)
    proc = await asyncio.create_subprocess_exec(
        *args,
        cwd=str(cwd),
        env=env or minimal_env(),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **kwargs,  # type: ignore[arg-type]
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except TimeoutError as e:
        proc.kill()
        await proc.wait()
        raise ToolTimeout(f"{args[0]} exceeded {timeout_s:.0f}s") from e
    return ProcResult(proc.returncode or 0, out, err, int((time.monotonic() - t0) * 1000))


def which(binary: str) -> str | None:
    venv_bin = Path(sys.executable).parent / binary
    if venv_bin.exists():
        return str(venv_bin)
    return shutil.which(binary)


def rel_path(ws: Path, filename: str) -> str:
    p = Path(filename)
    if not p.is_absolute():
        p = (ws / p).resolve()
    try:
        return p.resolve().relative_to(ws.resolve()).as_posix()
    except ValueError:
        return Path(filename).as_posix().lstrip("./")
