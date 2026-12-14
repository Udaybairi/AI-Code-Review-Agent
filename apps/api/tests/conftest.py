from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, text

from codeguardian.core.config import Settings

API_DIR = Path(__file__).resolve().parents[1]
TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/codeguardian_test"
)


def make_settings(tmp: Path, **overrides: object) -> Settings:
    base: dict[str, object] = dict(
        env="test",
        database_url=TEST_DB_URL,
        llm_provider="fake",
        workspace_root=tmp,
        rpm_limits={"gemini-3.5-flash-lite": 100_000, "gemini-3.6-flash": 100_000},
        rpd_limits={"gemini-3.5-flash-lite": 1_000_000, "gemini-3.6-flash": 1_000_000},
        max_daily_llm_usd=1000.0,
        rate_limit_per_minute=100_000,
        live_reviews_per_user_per_day=1000,
        llm_cache_enabled=False,
        semgrep_enabled=os.environ.get("CG_TEST_SEMGREP", "0") == "1",
        use_postgres_checkpointer=True,
        max_upload_mb=2,
        max_uncompressed_mb=5,
        cors_origins=["http://localhost:3000"],
    )
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


@pytest.fixture(scope="session", autouse=True)
def migrated_db() -> None:
    sync_url = TEST_DB_URL
    eng = create_engine(sync_url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA IF EXISTS langgraph CASCADE"))
        c.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    eng.dispose()
    env = {**os.environ, "DATABASE_URL": TEST_DB_URL}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=API_DIR,
        env=env,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def fake_llm():  # type: ignore[no-untyped-def]
    from tests.fakes import ScriptedLLM

    return ScriptedLLM()


@pytest.fixture
async def app_ctx(settings: Settings, fake_llm):  # type: ignore[no-untyped-def]
    from codeguardian.main import create_app

    app = create_app(settings, provider=fake_llm, start_background=False)
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def client(app_ctx) -> AsyncIterator[httpx.AsyncClient]:  # type: ignore[no-untyped-def]
    transport = httpx.ASGITransport(app=app_ctx)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
async def auth(client: httpx.AsyncClient) -> dict[str, str]:
    r = await client.post("/api/v1/sessions")
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(autouse=True)
def reset_counters(migrated_db: None) -> None:
    """Daily quota counters and the LLM cache are global; reset them per test."""
    eng = create_engine(TEST_DB_URL)
    with eng.begin() as c:
        c.execute(text("TRUNCATE quota_usage, llm_cache"))
    eng.dispose()
