from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select

from codeguardian.api.deps import get_state
from codeguardian.api.routers.reviews import _counts, _summary, review_detail
from codeguardian.api.schemas import ReviewDetail, ReviewSummary
from codeguardian.api.state import AppState
from codeguardian.core.errors import NotFound
from codeguardian.db.models import ReviewJob

router = APIRouter(prefix="/api/v1/demo", tags=["demo"])
StateDep = Annotated[AppState, Depends(get_state)]


@router.get("/reviews", response_model=list[ReviewSummary])
async def demo_reviews(st: StateDep) -> list[ReviewSummary]:
    async with st.db.session() as s:
        jobs = (
            await s.scalars(
                select(ReviewJob)
                .where(ReviewJob.is_demo.is_(True), ReviewJob.status == "completed")
                .order_by(ReviewJob.demo_slug)
            )
        ).all()
    counts = await _counts(st, [j.id for j in jobs])
    return [ReviewSummary(**_summary(j, counts[j.id])) for j in jobs]


@router.get("/reviews/{slug}", response_model=ReviewDetail)
async def demo_review(slug: str, st: StateDep) -> ReviewDetail:
    async with st.db.session() as s:
        job = await s.scalar(
            select(ReviewJob).where(ReviewJob.demo_slug == slug, ReviewJob.is_demo.is_(True))
        )
    if job is None:
        raise NotFound("Demo review not found.")
    # Files, findings, report and telemetry are then read through the regular
    # /api/v1/reviews/{id}/... endpoints, which allow read-only access to demo reviews.
    return await review_detail(st, job)
