from __future__ import annotations

import base64
import json
import uuid
from collections import defaultdict
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import selectinload

from codeguardian.api.deps import current_user, get_state, load_review, optional_user
from codeguardian.api.schemas import (
    Counts,
    EventsPage,
    Evidence,
    FileContent,
    FileInfo,
    FindingOut,
    FindingsPage,
    GithubRequest,
    Page,
    PasteRequest,
    ReviewCreated,
    ReviewDetail,
    ReviewSummary,
    Source,
    TelemetryRow,
)
from codeguardian.api.state import AppState
from codeguardian.core.errors import Conflict, Gone, InputTooLarge, InvalidInput, NotFound
from codeguardian.db.models import AgentRun, Finding, Report, ReviewJob, User
from codeguardian.db.models import File as FileRow
from codeguardian.ingestion.models import IngestionResult
from codeguardian.ingestion.sources import ingest_github, ingest_paste, ingest_upload
from codeguardian.services.retention import delete_checkpoints
from codeguardian.services.reviews import check_user_quota, create_review

router = APIRouter(prefix="/api/v1/reviews", tags=["reviews"])
UserDep = Annotated[User, Depends(current_user)]
OptUserDep = Annotated[User | None, Depends(optional_user)]
StateDep = Annotated[AppState, Depends(get_state)]


# --------------------------------------------------------------------------- helpers
def _enc(obj: Any) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode()


def _dec(cursor: str | None) -> Any:
    if not cursor:
        return None
    try:
        return json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except (ValueError, json.JSONDecodeError) as e:
        raise InvalidInput("Invalid cursor.") from e


async def _counts(st: AppState, review_ids: list[uuid.UUID]) -> dict[uuid.UUID, Counts]:
    out: dict[uuid.UUID, Counts] = {rid: Counts() for rid in review_ids}
    if not review_ids:
        return out
    async with st.db.session() as s:
        rows = (
            await s.execute(
                select(
                    Finding.review_job_id,
                    Finding.severity,
                    Finding.verification_status,
                    func.count(),
                )
                .where(Finding.review_job_id.in_(review_ids), Finding.state == "shown")
                .group_by(Finding.review_job_id, Finding.severity, Finding.verification_status)
            )
        ).all()
    for rid, sev, status, n in rows:
        c = out[rid]
        if status == "uncertain":
            c.uncertain += n
        else:
            setattr(c, sev, getattr(c, sev) + n)
    return out


def _summary(job: ReviewJob, counts: Counts) -> dict[str, Any]:
    return dict(
        id=job.id,
        status=job.status,
        input_kind=job.input_kind,
        source_label=job.source_label,
        is_demo=job.is_demo,
        demo_slug=job.demo_slug,
        degraded=job.degraded,
        created_at=job.created_at,
        completed_at=job.completed_at,
        counts=counts,
    )


async def review_detail(st: AppState, job: ReviewJob) -> ReviewDetail:
    counts = (await _counts(st, [job.id]))[job.id]
    async with st.db.session() as s:
        rows = (
            await s.execute(
                select(AgentRun.agent, AgentRun.status, func.count())
                .where(AgentRun.review_job_id == job.id, AgentRun.chunk_id.is_not(None))
                .group_by(AgentRun.agent, AgentRun.status)
            )
        ).all()
    agents: dict[str, dict[str, int]] = defaultdict(lambda: {"done": 0, "failed": 0})
    for agent, status, n in rows:
        agents[agent]["done"] += n
        if status in ("failed", "invalid_output", "skipped_quota"):
            agents[agent]["failed"] += n
    progress = dict(job.progress or {})
    progress["agents"] = dict(agents)
    return ReviewDetail(
        **_summary(job, counts),
        degraded_reason=job.degraded_reason,
        progress=progress,
        total_cost_usd=str(job.total_cost_usd),
        total_input_tokens=job.total_input_tokens,
        total_output_tokens=job.total_output_tokens,
        error=job.error,
        limits_applied=job.limits_applied or {},
        config=job.config or {},
        purged=job.purged_at is not None,
    )


async def _start(st: AppState, user: User, ingested: IngestionResult) -> ReviewCreated:
    job = await create_review(st.db, st.settings, ingested, user_id=user.id)
    await st.events.emit(job.id, "review.status", {"status": "queued"})
    st.runner.submit(str(job.id))
    return ReviewCreated(
        review_id=job.id,
        status="queued",
        ws_url=f"/api/v1/ws/reviews/{job.id}",
        limits_applied=job.limits_applied or {},
    )


# --------------------------------------------------------------------------- create
@router.post("/paste", status_code=202, response_model=ReviewCreated)
async def review_paste(body: PasteRequest, user: UserDep, st: StateDep) -> ReviewCreated:
    await check_user_quota(st.db, user, st.settings)
    return await _start(
        st, user, ingest_paste(body.filename, body.content, body.language, st.settings)
    )


@router.post("/upload", status_code=202, response_model=ReviewCreated)
async def review_upload(user: UserDep, st: StateDep, file: UploadFile = File(...)) -> ReviewCreated:
    await check_user_quota(st.db, user, st.settings)
    limit = st.settings.max_upload_bytes
    data = bytearray()
    while chunk := await file.read(64 * 1024):  # streaming check: never trust Content-Length
        data += chunk
        if len(data) > limit:
            raise InputTooLarge(f"Upload exceeds {st.settings.max_upload_mb} MB.")
    return await _start(
        st, user, ingest_upload(file.filename or "upload", bytes(data), st.settings)
    )


@router.post("/github", status_code=202, response_model=ReviewCreated)
async def review_github(body: GithubRequest, user: UserDep, st: StateDep) -> ReviewCreated:
    await check_user_quota(st.db, user, st.settings)
    return await _start(st, user, await ingest_github(str(body.url), body.ref, st.settings))


# --------------------------------------------------------------------------- read
@router.get("", response_model=Page[ReviewSummary])
async def list_reviews(
    user: UserDep, st: StateDep, limit: int = Query(20, ge=1, le=100), cursor: str | None = None
) -> Page[ReviewSummary]:
    q = select(ReviewJob).where(ReviewJob.user_id == user.id)
    cur = _dec(cursor)
    if cur:
        ts, cid = datetime.fromisoformat(cur[0]), uuid.UUID(cur[1])
        q = q.where(
            (ReviewJob.created_at < ts) | ((ReviewJob.created_at == ts) & (ReviewJob.id < cid))
        )
    q = q.order_by(ReviewJob.created_at.desc(), ReviewJob.id.desc()).limit(limit + 1)
    async with st.db.session() as s:
        jobs = list((await s.scalars(q)).all())
    nxt = None
    if len(jobs) > limit:
        jobs = jobs[:limit]
        nxt = _enc([jobs[-1].created_at.isoformat(), str(jobs[-1].id)])
    counts = await _counts(st, [j.id for j in jobs])
    return Page[ReviewSummary](
        items=[ReviewSummary(**_summary(j, counts[j.id])) for j in jobs], next_cursor=nxt
    )


@router.get("/{review_id}", response_model=ReviewDetail)
async def get_review(review_id: uuid.UUID, user: OptUserDep, st: StateDep) -> ReviewDetail:
    return await review_detail(st, await load_review(st, review_id, user))


@router.post("/{review_id}/cancel", status_code=202)
async def cancel_review(review_id: uuid.UUID, user: UserDep, st: StateDep) -> dict[str, str]:
    job = await load_review(st, review_id, user, write=True)
    if job.status not in ("queued", "running"):
        raise Conflict(f"Review is already {job.status}.")
    if not await st.runner.cancel(str(review_id)):
        async with st.db.session() as s:
            j = await s.get(ReviewJob, review_id)
            if j is not None:
                j.status = "cancelled"
                await s.commit()
        await st.events.emit(review_id, "review.status", {"status": "cancelled"})
    return {"status": "cancelled"}


@router.delete("/{review_id}", status_code=204)
async def delete_review(review_id: uuid.UUID, user: UserDep, st: StateDep) -> Response:
    await load_review(st, review_id, user, write=True)
    await st.runner.cancel(str(review_id))
    async with st.db.session() as s:
        await s.execute(delete(ReviewJob).where(ReviewJob.id == review_id))
        await s.commit()
    await delete_checkpoints(st.checkpointer, str(review_id))
    return Response(status_code=204)


@router.post("/{review_id}/ws-ticket")
async def ws_ticket(review_id: uuid.UUID, user: OptUserDep, st: StateDep) -> dict[str, str]:
    await load_review(st, review_id, user)
    return {"ticket": st.tickets.issue(str(review_id))}


@router.get("/{review_id}/files", response_model=list[FileInfo])
async def list_files(review_id: uuid.UUID, user: OptUserDep, st: StateDep) -> list[FileInfo]:
    await load_review(st, review_id, user)
    async with st.db.session() as s:
        files = (
            await s.scalars(
                select(FileRow).where(FileRow.review_job_id == review_id).order_by(FileRow.path)
            )
        ).all()
        rows = (
            await s.execute(
                select(Finding.file_id, Finding.severity, func.count())
                .where(
                    Finding.review_job_id == review_id,
                    Finding.state == "shown",
                    Finding.verification_status != "uncertain",
                )
                .group_by(Finding.file_id, Finding.severity)
            )
        ).all()
    counts: dict[uuid.UUID, dict[str, int]] = defaultdict(dict)
    for fid, sev, n in rows:
        counts[fid][sev] = n
    return [
        FileInfo(
            id=f.id,
            path=f.path,
            language=f.language,
            line_count=f.line_count,
            skipped=f.skipped,
            skip_reason=f.skip_reason,
            finding_counts=counts.get(f.id, {}),
        )
        for f in files
    ]


@router.get("/{review_id}/files/{file_id}", response_model=FileContent)
async def get_file(
    review_id: uuid.UUID, file_id: uuid.UUID, user: OptUserDep, st: StateDep
) -> FileContent:
    await load_review(st, review_id, user)
    async with st.db.session() as s:
        f = await s.get(FileRow, file_id)
    if f is None or f.review_job_id != review_id:
        raise NotFound("File not found.")
    if f.content_redacted is None:
        raise Gone("This file's content was purged by the retention policy or was skipped.")
    return FileContent(path=f.path, language=f.language, content=f.content_redacted)


def finding_out(f: Finding, members: list[Finding], with_evidence: bool) -> FindingOut:
    sources = [
        Source(
            type=f.source_type,
            name=f.source_name,
            rule_id=f.rule_id,
            prompt_version=f.prompt_version,
        )
    ]
    for m in members:
        sources.append(
            Source(
                type=m.source_type,
                name=m.source_name,
                rule_id=m.rule_id,
                prompt_version=m.prompt_version,
            )
        )
    evidence = (
        [
            Evidence(
                kind=e.kind,
                start_line=e.start_line,
                end_line=e.end_line,
                content=e.content,
                source_name=e.source_name,
            )
            for e in f.evidence
        ]
        if with_evidence
        else []
    )
    return FindingOut(
        id=f.id,
        file_id=f.file_id,
        path=f.file.path,
        start_line=f.start_line,
        end_line=f.end_line,
        category=f.category,
        severity=f.severity,
        title=f.title,
        explanation=f.explanation,
        why_it_matters=f.why_it_matters,
        recommended_fix=f.recommended_fix,
        suggested_code=f.suggested_code,
        confidence=float(f.confidence) if f.confidence is not None else None,
        verification_status=f.verification_status,
        likely_false_positive=f.likely_false_positive,
        conflict_note=f.conflict_note,
        sources=sources,
        evidence=evidence,
    )


SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


@router.get("/{review_id}/findings", response_model=FindingsPage)
async def list_findings(
    review_id: uuid.UUID,
    user: OptUserDep,
    st: StateDep,
    severity: str | None = None,
    category: str | None = None,
    status: str | None = None,
    file_id: uuid.UUID | None = None,
    include_uncertain: bool = False,
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = None,
) -> FindingsPage:
    await load_review(st, review_id, user)
    q = (
        select(Finding)
        .options(selectinload(Finding.file), selectinload(Finding.evidence))
        .where(Finding.review_job_id == review_id, Finding.state == "shown")
    )
    if severity:
        q = q.where(Finding.severity.in_([s.strip() for s in severity.split(",")]))
    if category:
        cats = [c.strip() for c in category.split(",")]
        q = q.where(
            func.split_part(Finding.category, ".", 1).in_(cats) | Finding.category.in_(cats)
        )
    if status:
        q = q.where(Finding.verification_status.in_([s.strip() for s in status.split(",")]))
    elif not include_uncertain:
        q = q.where(Finding.verification_status != "uncertain")
    if file_id:
        q = q.where(Finding.file_id == file_id)
    async with st.db.session() as s:
        rows = list((await s.scalars(q)).all())
        merged = (
            await s.scalars(
                select(Finding).where(Finding.review_job_id == review_id, Finding.state == "merged")
            )
        ).all()
    rows.sort(
        key=lambda f: (SEV_ORDER[f.severity], -float(f.confidence or 0), f.file.path, f.start_line)
    )
    members: dict[uuid.UUID, list[Finding]] = defaultdict(list)
    for m in merged:
        if m.duplicate_of_id:
            members[m.duplicate_of_id].append(m)
    offset = int(_dec(cursor) or 0)
    page = rows[offset : offset + limit]
    nxt = _enc(offset + limit) if offset + limit < len(rows) else None
    counts = (await _counts(st, [review_id]))[review_id]
    return FindingsPage(
        items=[finding_out(f, members.get(f.id, []), True) for f in page],
        next_cursor=nxt,
        counts=counts,
    )


@router.get("/{review_id}/findings/{finding_id}", response_model=FindingOut)
async def get_finding(
    review_id: uuid.UUID, finding_id: uuid.UUID, user: OptUserDep, st: StateDep
) -> FindingOut:
    await load_review(st, review_id, user)
    async with st.db.session() as s:
        f = await s.scalar(
            select(Finding)
            .options(selectinload(Finding.file), selectinload(Finding.evidence))
            .where(Finding.id == finding_id, Finding.review_job_id == review_id)
        )
        if f is None or f.state not in ("shown",):
            raise NotFound("Finding not found.")
        members = (await s.scalars(select(Finding).where(Finding.duplicate_of_id == f.id))).all()
    return finding_out(f, list(members), True)


@router.get("/{review_id}/report", response_model=None)
async def get_report(
    review_id: uuid.UUID,
    user: OptUserDep,
    st: StateDep,
    format: str = Query("json", pattern="^(json|md)$"),
) -> Any:
    await load_review(st, review_id, user)
    async with st.db.session() as s:
        rep = await s.scalar(select(Report).where(Report.review_job_id == review_id))
    if rep is None:
        raise NotFound("Report not ready yet.")
    if format == "md":
        return PlainTextResponse(rep.markdown, media_type="text/markdown")
    return rep.summary


@router.get("/{review_id}/telemetry", response_model=list[TelemetryRow])
async def telemetry(review_id: uuid.UUID, user: OptUserDep, st: StateDep) -> list[TelemetryRow]:
    await load_review(st, review_id, user)
    async with st.db.session() as s:
        runs = (
            await s.scalars(
                select(AgentRun)
                .where(AgentRun.review_job_id == review_id)
                .order_by(AgentRun.started_at)
            )
        ).all()
    return [
        TelemetryRow(
            agent=r.agent,
            chunk_id=r.chunk_id,
            model=r.model,
            prompt_version=r.prompt_version,
            status=r.status,
            input_tokens=r.input_tokens,
            output_tokens=r.output_tokens,
            thinking_tokens=r.thinking_tokens,
            cost_usd=str(r.cost_usd),
            latency_ms=r.latency_ms,
            attempts=r.attempts,
            findings_count=r.findings_count,
            error=r.error,
        )
        for r in runs
    ]


@router.get("/{review_id}/events", response_model=EventsPage)
async def events(
    review_id: uuid.UUID, user: OptUserDep, st: StateDep, after_seq: int = Query(0, ge=0)
) -> EventsPage:
    job = await load_review(st, review_id, user)
    evs = await st.events.replay(str(review_id), after_seq)
    return EventsPage(events=evs, last_seq=evs[-1]["seq"] if evs else after_seq, status=job.status)
