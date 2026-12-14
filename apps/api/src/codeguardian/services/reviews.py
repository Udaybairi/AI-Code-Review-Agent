"""Creating reviews from ingested input; per-user quotas (doc 09 §4)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from codeguardian.core.config import Settings
from codeguardian.core.errors import QuotaExceeded
from codeguardian.db.models import File, ReviewJob, User
from codeguardian.db.session import Database
from codeguardian.graph.persist import add_finding, secret_findings
from codeguardian.ingestion.models import IngestionResult
from codeguardian.llm.prompts.agents import AGENTS, CONFLICT_PROMPT_VERSION

EVAL_MODES: dict[str, dict[str, bool]] = {
    "codeguardian": {"static": True, "llm": True, "validator": True},
    "static_only": {"static": True, "llm": False, "validator": True},
    "llm_only": {"static": False, "llm": True, "validator": True},
    "no_validator": {"static": True, "llm": True, "validator": False},
}


def review_config(
    settings: Settings, mode: str = "codeguardian", agents: list[str] | None = None
) -> dict[str, Any]:
    agents = agents or settings.agents_enabled
    return {
        "mode": mode,
        **EVAL_MODES[mode],
        "agents": agents,
        "llm_provider": settings.llm_provider,
        "models": {"specialist": settings.model_specialist, "reasoner": settings.model_reasoner},
        "prompt_versions": {a: AGENTS[a].prompt_version for a in agents}
        | {"conflict_resolver": CONFLICT_PROMPT_VERSION},
    }


async def check_user_quota(db: Database, user: User, settings: Settings) -> None:
    since = datetime.now(UTC) - timedelta(days=1)
    async with db.session() as s:
        n = await s.scalar(
            select(func.count())
            .select_from(ReviewJob)
            .where(
                ReviewJob.user_id == user.id,
                ReviewJob.created_at >= since,
                ReviewJob.is_demo.is_(False),
            )
        )
    limit = min(user.daily_review_quota, settings.live_reviews_per_user_per_day)
    if (n or 0) >= limit:
        raise QuotaExceeded(
            f"You have used your {limit} live reviews for the last 24 hours. "
            "Demo reviews are always available.",
            headers={"Retry-After": "3600"},
        )


async def create_review(
    db: Database,
    settings: Settings,
    ingested: IngestionResult,
    *,
    user_id: uuid.UUID | None,
    is_demo: bool = False,
    demo_slug: str | None = None,
    mode: str = "codeguardian",
    agents: list[str] | None = None,
) -> ReviewJob:
    now = datetime.now(UTC)
    async with db.session() as s:
        job = ReviewJob(
            user_id=user_id,
            input_kind=ingested.input_kind,
            source_ref=ingested.source_ref,
            source_label=ingested.source_label,
            status="queued",
            is_demo=is_demo,
            demo_slug=demo_slug,
            limits_applied=ingested.limits_applied,
            config=review_config(settings, mode, agents),
            purge_after=None if is_demo else now + timedelta(hours=settings.retention_hours),
        )
        s.add(job)
        await s.flush()
        for f in ingested.files:
            row = File(
                review_job_id=job.id,
                path=f.path,
                language=f.language,
                content_sha256=f.content_sha256,
                size_bytes=f.size_bytes,
                line_count=f.line_count,
                content_redacted=f.content_redacted,
                skipped=f.skipped,
                skip_reason=f.skip_reason,
            )
            s.add(row)
            await s.flush()
            # Secrets were redacted at ingestion; report them by type, never by value.
            for raw in secret_findings(f.path, f.secret_hits):
                add_finding(s, job.id, row.id, raw, verification_status="verified")
        await s.commit()
        await s.refresh(job)
        return job
