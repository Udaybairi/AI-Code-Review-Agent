"""WS /api/v1/ws/reviews/{id}?after_seq=&ticket= (doc 06 §3).

Subscribe first, then replay from review_events, then stream live, de-duplicating by seq,
so no event is lost in the gap between replay and subscription.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from codeguardian.api.state import AppState
from codeguardian.db.models import ReviewJob

router = APIRouter()
PING_S = 20
TERMINAL = {"review.completed", "review.failed"}
CLOSE_POLICY = 1008


@router.websocket("/api/v1/ws/reviews/{review_id}")
async def review_socket(
    ws: WebSocket, review_id: uuid.UUID, after_seq: int = 0, ticket: str | None = None
) -> None:
    st: AppState = ws.app.state.cg
    origin = ws.headers.get("origin")
    # WebSockets are not covered by CORS: check Origin ourselves.
    if origin is not None and origin not in st.settings.cors_origins:
        await ws.close(code=CLOSE_POLICY)
        return
    async with st.db.session() as s:
        job = await s.get(ReviewJob, review_id)
    if job is None:
        await ws.close(code=CLOSE_POLICY)
        return
    if not job.is_demo and not (ticket and st.tickets.redeem(ticket, str(review_id))):
        await ws.close(code=CLOSE_POLICY)
        return
    await ws.accept()
    rid = str(review_id)
    queue = st.events.subscribe(rid)
    last = after_seq

    async def reader() -> None:  # client may only send {"type":"pong"}; ignore anything else
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            while True:
                await ws.receive_text()

    read_task = asyncio.create_task(reader())
    try:
        for ev in await st.events.replay(rid, last):
            await ws.send_json(ev)
            last = ev["seq"]
            if ev["type"] in TERMINAL:
                return
        if job.status in ("completed", "failed", "cancelled") and not st.runner.is_running(rid):
            await ws.send_json(
                {"seq": last, "type": "review.status", "ts": "", "payload": {"status": job.status}}
            )
            return
        while not read_task.done():
            try:
                ev = await asyncio.wait_for(queue.get(), timeout=PING_S)
            except TimeoutError:
                await ws.send_json({"type": "ping", "payload": {}})
                continue
            if ev["seq"] <= last:
                continue
            await ws.send_json(ev)
            last = ev["seq"]
            if ev["type"] in TERMINAL or (
                ev["type"] == "review.status" and ev["payload"].get("status") == "cancelled"
            ):
                return
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        st.events.unsubscribe(rid, queue)
        read_task.cancel()
        with contextlib.suppress(Exception):
            await ws.close()
