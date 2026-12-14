"""FastAPI application factory and lifespan."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from codeguardian.api import problems
from codeguardian.api.middleware import GuardMiddleware, RequestContextMiddleware
from codeguardian.api.routers import demo, health, meta, reviews, ws
from codeguardian.api.state import AppState
from codeguardian.core.config import Settings, get_settings
from codeguardian.core.logging import configure_logging
from codeguardian.db.session import Database
from codeguardian.graph.nodes import Deps
from codeguardian.llm.factory import build_llm
from codeguardian.llm.providers import LLMProvider
from codeguardian.services.events import EventBus
from codeguardian.services.retention import retention_loop
from codeguardian.services.runner import ReviewRunner

logger = logging.getLogger(__name__)


@asynccontextmanager
async def checkpointer_ctx(settings: Settings) -> AsyncIterator[Any]:
    if not settings.use_postgres_checkpointer:
        from langgraph.checkpoint.memory import InMemorySaver

        yield InMemorySaver()
        return
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    async with AsyncPostgresSaver.from_conn_string(settings.checkpoint_conninfo) as saver:
        await saver.setup()  # creates/migrates the library's tables in the langgraph schema
        yield saver


def create_app(
    settings: Settings | None = None,
    provider: LLMProvider | None = None,
    start_background: bool = True,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = Database(settings)
        events = EventBus(db)
        llm = build_llm(settings, db, provider)
        async with checkpointer_ctx(settings) as checkpointer:
            deps = Deps(settings, db, events, llm)
            runner = ReviewRunner(deps, checkpointer)
            app.state.cg = AppState(settings, db, events, llm, runner, checkpointer)
            bg: list[asyncio.Task[Any]] = []
            if start_background:
                await runner.sweep_orphans()
                bg.append(asyncio.create_task(retention_loop(db, settings, checkpointer)))
            logger.info(
                "startup", extra={"fields": {"llm": settings.llm_provider, "env": settings.env}}
            )
            try:
                yield
            finally:
                for t in bg:
                    t.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await t
                await runner.shutdown()
                await db.dispose()

    app = FastAPI(
        title="CodeGuardian AI",
        version="0.1.0",
        description="Static analysis + validated LLM specialist agents for code review.",
        lifespan=lifespan,
        docs_url="/docs" if settings.env != "prod" else None,
    )
    problems.install(app)
    app.add_middleware(GuardMiddleware, settings=settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    app.add_middleware(RequestContextMiddleware)
    for r in (health.router, meta.router, reviews.router, demo.router, ws.router):
        app.include_router(r)
    return app


def app_factory() -> FastAPI:
    """Entry point for `uvicorn codeguardian.main:app_factory --factory`."""
    return create_app()
