from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from codeguardian.api.state import AppState
from codeguardian.core.errors import NotFound, Unauthorized
from codeguardian.db.models import ReviewJob, User

bearer = HTTPBearer(auto_error=False)


def get_state(request: Request) -> AppState:
    return request.app.state.cg  # type: ignore[no-any-return]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def optional_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    st: AppState = Depends(get_state),
) -> User | None:
    if creds is None or creds.scheme.lower() != "bearer":
        return None
    async with st.db.session() as s:
        user = await s.scalar(
            select(User).where(User.anon_key_hash == hash_token(creds.credentials))
        )
    if user is None or (user.expires_at and user.expires_at < datetime.now(UTC)):
        raise Unauthorized("Session token is invalid or expired. Create a new session.")
    return user


async def current_user(user: User | None = Depends(optional_user)) -> User:
    if user is None:
        raise Unauthorized("Missing session token. POST /api/v1/sessions to get one.")
    return user


async def load_review(
    st: AppState, review_id: uuid.UUID, user: User | None, write: bool = False
) -> ReviewJob:
    """IDOR guard: someone else's review is a 404, not a 403 (doc 06 §1).
    Demo reviews are readable by anyone but never writable."""
    async with st.db.session() as s:
        job = await s.get(ReviewJob, review_id)
    if job is None:
        raise NotFound("Review not found.")
    if job.is_demo and not write:
        return job
    if user is None or job.user_id != user.id:
        raise NotFound("Review not found.")
    return job
