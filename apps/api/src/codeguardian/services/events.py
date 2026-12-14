"""Event bus: `emit` inserts into review_events (source of truth) and pushes to live sockets.

`seq` is allocated under a transaction-scoped advisory lock per review, so parallel agent
branches (and multiple processes) never collide on the unique (review_job_id, seq) index.
"""

from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text

from codeguardian.db.models import ReviewEvent
from codeguardian.db.session import Database


class EventBus:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._subs: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    async def emit(
        self, review_id: str | uuid.UUID, type_: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        rid = uuid.UUID(str(review_id))
        payload = payload or {}
        async with self.db.session() as s:
            await s.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": str(rid)})
            seq = (
                await s.scalar(
                    select(func.coalesce(func.max(ReviewEvent.seq), 0)).where(
                        ReviewEvent.review_job_id == rid
                    )
                )
            ) + 1
            s.add(ReviewEvent(review_job_id=rid, seq=seq, type=type_, payload=payload))
            await s.commit()
        event = {"seq": seq, "type": type_, "ts": datetime.now(UTC).isoformat(), "payload": payload}
        for q in list(self._subs.get(str(rid), ())):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass  # slow client: it will catch up via replay on reconnect
        return event

    def subscribe(self, review_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1000)
        self._subs[review_id].add(q)
        return q

    def unsubscribe(self, review_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subs.get(review_id)
        if subs:
            subs.discard(q)
            if not subs:
                self._subs.pop(review_id, None)

    async def replay(
        self, review_id: str, after_seq: int, limit: int = 1000
    ) -> list[dict[str, Any]]:
        async with self.db.session() as s:
            rows = (
                await s.scalars(
                    select(ReviewEvent)
                    .where(
                        ReviewEvent.review_job_id == uuid.UUID(review_id),
                        ReviewEvent.seq > after_seq,
                    )
                    .order_by(ReviewEvent.seq)
                    .limit(limit)
                )
            ).all()
        return [
            {"seq": r.seq, "type": r.type, "ts": r.created_at.isoformat(), "payload": r.payload}
            for r in rows
        ]
