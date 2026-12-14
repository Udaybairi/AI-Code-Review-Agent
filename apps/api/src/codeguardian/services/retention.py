"""Retention (doc 05 §4): purge code after RETENTION_HOURS; keep aggregate metrics."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update

from codeguardian.core.config import Settings
from codeguardian.db.models import (
    File,
    Finding,
    FindingEvidence,
    LLMCacheEntry,
    ReviewEvent,
    ReviewJob,
)
from codeguardian.db.session import Database
from codeguardian.ingestion import workspace

logger = logging.getLogger(__name__)


async def purge_review_content(
    db: Database, review_id: uuid.UUID, checkpointer: Any | None
) -> None:
    async with db.session() as s:
        await s.execute(
            update(File).where(File.review_job_id == review_id).values(content_redacted=None)
        )
        finding_ids = select(Finding.id).where(Finding.review_job_id == review_id)
        await s.execute(
            update(FindingEvidence)
            .where(FindingEvidence.finding_id.in_(finding_ids))
            .values(content=None)
        )
        await s.execute(
            update(Finding).where(Finding.review_job_id == review_id).values(suggested_code=None)
        )
        await s.execute(delete(ReviewEvent).where(ReviewEvent.review_job_id == review_id))
        await s.execute(
            update(ReviewJob).where(ReviewJob.id == review_id).values(purged_at=datetime.now(UTC))
        )
        await s.commit()
    await delete_checkpoints(checkpointer, str(review_id))


async def delete_checkpoints(checkpointer: Any | None, thread_id: str) -> None:
    if checkpointer is not None:
        with contextlib.suppress(Exception):
            await checkpointer.adelete_thread(thread_id)


async def run_retention_once(db: Database, settings: Settings, checkpointer: Any | None) -> int:
    now = datetime.now(UTC)
    async with db.session() as s:
        due = (
            await s.scalars(
                select(ReviewJob.id).where(
                    ReviewJob.purge_after < now,
                    ReviewJob.purged_at.is_(None),
                    ReviewJob.is_demo.is_(False),
                    ReviewJob.status.in_(("completed", "failed", "cancelled")),
                )
            )
        ).all()
        await s.execute(
            delete(LLMCacheEntry).where(
                LLMCacheEntry.created_at < now - timedelta(days=settings.llm_cache_ttl_days)
            )
        )
        await s.commit()
    for rid in due:
        await purge_review_content(db, rid, checkpointer)
    workspace.sweep_stale(settings.workspace_root, max_age_hours=6)
    if due:
        logger.info("retention purge", extra={"fields": {"purged": len(due)}})
    return len(due)


async def retention_loop(
    db: Database, settings: Settings, checkpointer: Any | None, interval_s: float = 600
) -> None:
    while True:
        try:
            await run_retention_once(db, settings, checkpointer)
        except Exception:
            logger.exception("retention pass failed")
        await asyncio.sleep(interval_s)
