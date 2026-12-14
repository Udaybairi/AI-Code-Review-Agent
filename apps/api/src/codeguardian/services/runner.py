"""In-process review runner (Decision D, option 1): background asyncio tasks + checkpointer.

- At most MAX_CONCURRENT_REVIEWS run at once; the rest stay `queued`.
- A heartbeat is written while a review runs; on startup the sweeper resumes reviews whose
  heartbeat is stale (the process died) from their last LangGraph checkpoint.
- The workspace is rebuilt from `files.content_redacted`, so resume works even after
  Render's ephemeral disk is wiped.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select

from codeguardian.core.context import review_id_var
from codeguardian.db.models import ReviewJob
from codeguardian.graph.build import build_graph
from codeguardian.graph.nodes import Deps, mark_status
from codeguardian.ingestion import workspace

logger = logging.getLogger(__name__)
HEARTBEAT_S = 30
STALE_AFTER = timedelta(minutes=2)


class ReviewRunner:
    def __init__(self, deps: Deps, checkpointer: Any | None) -> None:
        self.deps = deps
        self.checkpointer = checkpointer
        self.graph = build_graph(deps, checkpointer)
        self._sem = asyncio.Semaphore(deps.settings.max_concurrent_reviews)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._shutting_down = False

    # ------------------------------------------------------------------ public
    def submit(self, review_id: str, resume: bool = False) -> asyncio.Task[None]:
        task = asyncio.create_task(self._guarded(review_id, resume), name=f"review-{review_id}")
        self._tasks[review_id] = task
        task.add_done_callback(lambda _t: self._tasks.pop(review_id, None))
        return task

    def is_running(self, review_id: str) -> bool:
        return review_id in self._tasks

    async def cancel(self, review_id: str) -> bool:
        task = self._tasks.get(review_id)
        if task is None:
            return False
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task
        return True

    async def wait(self, review_id: str) -> None:
        task = self._tasks.get(review_id)
        if task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def shutdown(self) -> None:
        """Stop without marking reviews failed; the sweeper resumes them on next start."""
        self._shutting_down = True
        for t in list(self._tasks.values()):
            t.cancel()
        for t in list(self._tasks.values()):
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t

    async def sweep_orphans(self) -> list[str]:
        cutoff = datetime.now(UTC) - STALE_AFTER
        async with self.deps.db.session() as s:
            rows = (
                await s.scalars(
                    select(ReviewJob).where(
                        or_(
                            (ReviewJob.status == "running")
                            & (
                                (ReviewJob.heartbeat_at < cutoff) | ReviewJob.heartbeat_at.is_(None)
                            ),
                            ReviewJob.status == "queued",
                        ),
                        ReviewJob.is_demo.is_(False),
                    )
                )
            ).all()
        resumed = []
        for job in rows:
            rid = str(job.id)
            if rid in self._tasks:
                continue
            logger.info(
                "resuming orphaned review", extra={"fields": {"review": rid, "status": job.status}}
            )
            self.submit(rid, resume=job.status == "running")
            resumed.append(rid)
        return resumed

    # ------------------------------------------------------------------ internals
    async def _guarded(self, review_id: str, resume: bool) -> None:
        async with self._sem:
            await self._run(review_id, resume)

    async def _heartbeat(self, review_id: str) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_S)
            await mark_status(self.deps.db, review_id, heartbeat_at=datetime.now(UTC))

    async def _has_checkpoint(self, config: dict[str, Any]) -> bool:
        if self.checkpointer is None:
            return False
        try:
            return (await self.checkpointer.aget_tuple(config)) is not None
        except Exception:
            return False

    async def _run(self, review_id: str, resume: bool) -> None:
        review_id_var.set(review_id)
        events = self.deps.events
        config = {"configurable": {"thread_id": review_id}, "recursion_limit": 100}
        now = datetime.now(UTC)
        async with self.deps.db.session() as s:
            job = await s.get(ReviewJob, uuid.UUID(review_id))
            if job is None or job.status in ("completed", "failed", "cancelled"):
                return
            job.status = "running"
            job.started_at = job.started_at or now
            job.heartbeat_at = now
            await s.commit()
        await events.emit(review_id, "review.status", {"status": "running", "resumed": resume})
        hb = asyncio.create_task(self._heartbeat(review_id))
        try:
            if resume and await self._has_checkpoint(config):
                await self.graph.ainvoke(None, config)
            else:
                await self.graph.ainvoke(
                    {
                        "review_id": review_id,
                        "agent_outcomes": [],
                        "candidate_finding_ids": [],
                        "fp_claims": [],
                        "errors": [],
                    },
                    config,
                )
            await mark_status(
                self.deps.db, review_id, status="completed", completed_at=datetime.now(UTC)
            )
            await events.emit(
                review_id, "review.completed", {"report_url": f"/api/v1/reviews/{review_id}/report"}
            )
        except asyncio.CancelledError:
            if not self._shutting_down:
                await mark_status(
                    self.deps.db, review_id, status="cancelled", completed_at=datetime.now(UTC)
                )
                await events.emit(review_id, "review.status", {"status": "cancelled"})
            raise
        except Exception as e:
            logger.exception("review failed")
            await mark_status(
                self.deps.db,
                review_id,
                status="failed",
                completed_at=datetime.now(UTC),
                error=f"{type(e).__name__}: {e}"[:500],
            )
            await events.emit(review_id, "review.failed", {"error": type(e).__name__})
        finally:
            hb.cancel()
            self.deps.forget(review_id)
            if not self._shutting_down:
                workspace.cleanup(self.deps.settings.workspace_root, review_id)
