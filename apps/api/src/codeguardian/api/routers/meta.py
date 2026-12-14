from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends

from codeguardian.api.deps import get_state, hash_token
from codeguardian.api.schemas import Limits, SessionCreated
from codeguardian.api.state import AppState
from codeguardian.db.models import User

router = APIRouter(prefix="/api/v1", tags=["meta"])

NOTICE = (
    "Live reviews send redacted code to Google's Gemini API. On the free tier Google states "
    "that content may be used to improve its products. Code is kept for {hours} hours and can "
    "be deleted at any time. Do not submit proprietary code to the public demo."
)


@router.get("/meta/limits", response_model=Limits)
async def limits(st: AppState = Depends(get_state)) -> Limits:
    s = st.settings
    return Limits(
        max_files=s.max_files_per_review,
        max_file_lines=s.max_lines_per_file,
        max_upload_mb=s.max_upload_mb,
        max_zip_mb=s.max_uncompressed_mb,
        max_tokens_per_review=s.max_tokens_per_review,
        live_reviews_per_day=s.live_reviews_per_user_per_day,
        retention_hours=s.retention_hours,
        llm_enabled=st.llm is not None,
        llm_provider_notice=NOTICE.format(hours=s.retention_hours),
    )


@router.post("/sessions", response_model=SessionCreated, status_code=201)
async def create_session(st: AppState = Depends(get_state)) -> SessionCreated:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(days=st.settings.session_ttl_days)
    async with st.db.session() as s:
        s.add(
            User(
                kind="anonymous",
                anon_key_hash=hash_token(token),
                daily_review_quota=st.settings.live_reviews_per_user_per_day,
                expires_at=expires,
            )
        )
        await s.commit()
    return SessionCreated(token=token, expires_at=expires)
