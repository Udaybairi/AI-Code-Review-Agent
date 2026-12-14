from __future__ import annotations

import uuid

import httpx
from sqlalchemy import select
from starlette.testclient import TestClient

from codeguardian.db.models import File, ReviewEvent, ReviewJob
from codeguardian.services.retention import run_retention_once
from tests.helpers import paste, wait_done


async def test_retention_purges_code_but_keeps_metrics(
    client: httpx.AsyncClient, auth, app_ctx
) -> None:
    st = app_ctx.state.cg
    rid = await paste(client, auth)
    await wait_done(client, rid, auth)
    async with st.db.session() as s:
        job = await s.get(ReviewJob, uuid.UUID(rid))
        job.purge_after = job.created_at  # already due
        await s.commit()
    assert await run_retention_once(st.db, st.settings, st.checkpointer) >= 1
    async with st.db.session() as s:
        files = (await s.scalars(select(File).where(File.review_job_id == uuid.UUID(rid)))).all()
        events = (
            await s.scalars(select(ReviewEvent).where(ReviewEvent.review_job_id == uuid.UUID(rid)))
        ).all()
        job = await s.get(ReviewJob, uuid.UUID(rid))
    assert all(f.content_redacted is None for f in files)
    assert events == [] and job.purged_at is not None
    fid = files[0].id
    r = await client.get(f"/api/v1/reviews/{rid}/files/{fid}", headers=auth)
    assert r.status_code == 410
    # aggregate metrics survive
    detail = (await client.get(f"/api/v1/reviews/{rid}", headers=auth)).json()
    assert detail["purged"] is True and detail["status"] == "completed"
    assert (await st.checkpointer.aget_tuple({"configurable": {"thread_id": rid}})) is None


def test_websocket_replay_and_auth(settings, fake_llm) -> None:
    from codeguardian.main import create_app

    app = create_app(settings, provider=fake_llm, start_background=False)
    with TestClient(app) as tc:
        token = tc.post("/api/v1/sessions").json()["token"]
        h = {"Authorization": f"Bearer {token}"}
        rid = tc.post(
            "/api/v1/reviews/paste",
            headers=h,
            json={"filename": "a.py", "content": "x = eval(input())\n"},
        ).json()["review_id"]
        # no ticket → rejected
        try:
            with tc.websocket_connect(f"/api/v1/ws/reviews/{rid}") as ws:
                ws.receive_json()
            raise AssertionError("expected close")
        except Exception as e:  # WebSocketDisconnect
            assert "1008" in repr(e) or "WebSocketDisconnect" in type(e).__name__
        # bad origin → rejected
        ticket = tc.post(f"/api/v1/reviews/{rid}/ws-ticket", headers=h).json()["ticket"]
        try:
            with tc.websocket_connect(
                f"/api/v1/ws/reviews/{rid}?ticket={ticket}",
                headers={"origin": "https://evil.example"},
            ) as ws:
                ws.receive_json()
            raise AssertionError("expected close")
        except Exception as e:
            assert "WebSocketDisconnect" in type(e).__name__
        # valid ticket → stream until completed
        ticket = tc.post(f"/api/v1/reviews/{rid}/ws-ticket", headers=h).json()["ticket"]
        types = []
        with tc.websocket_connect(
            f"/api/v1/ws/reviews/{rid}?ticket={ticket}&after_seq=0",
            headers={"origin": "http://localhost:3000"},
        ) as ws:
            while True:
                ev = ws.receive_json()
                if ev["type"] == "ping":
                    continue
                types.append(ev["type"])
                if ev["type"] in ("review.completed", "review.failed"):
                    break
        assert types[-1] == "review.completed"
        assert "node.started" in types and "agent.progress" in types
        # ticket is single use
        try:
            with tc.websocket_connect(f"/api/v1/ws/reviews/{rid}?ticket={ticket}") as ws:
                ws.receive_json()
            raise AssertionError("expected close")
        except Exception as e:
            assert "WebSocketDisconnect" in type(e).__name__
