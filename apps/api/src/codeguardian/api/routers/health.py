from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text

from codeguardian.analyzers.base import NO_PHONE_HOME, minimal_env, which
from codeguardian.api.deps import get_state
from codeguardian.api.state import AppState

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


async def _version(*args: str) -> str | None:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            env=minimal_env(NO_PHONE_HOME),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), 15)
        return out.decode().strip().splitlines()[0][:60] if out else None
    except (OSError, TimeoutError):
        return None


@router.get("/readyz")
async def readyz(st: AppState = Depends(get_state)) -> JSONResponse:
    body: dict[str, object] = {}
    ok = True
    try:
        async with st.db.session() as s:
            await s.execute(text("SELECT 1"))
        body["db"] = "ok"
    except Exception:
        body["db"] = "error"
        ok = False
    analyzers: dict[str, str | None] = {}
    for tool in ("ruff", "bandit", "semgrep"):
        exe = which(tool)
        analyzers[tool] = await _version(exe, "--version") if exe else None
    eslint = st.settings.analyzer_configs_dir / "eslint" / "node_modules" / ".bin" / "eslint"
    analyzers["eslint"] = await _version(str(eslint), "--version") if eslint.exists() else None
    body["analyzers"] = analyzers
    if not analyzers["ruff"] or not analyzers["bandit"]:
        ok = False  # the two core Python analyzers are required; others degrade gracefully
    body["llm"] = st.settings.llm_provider if st.llm else "disabled"
    return JSONResponse(body, status_code=200 if ok else 503)
