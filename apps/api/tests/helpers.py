from __future__ import annotations

import asyncio

import httpx

SAMPLE_PY = """import sqlite3

AWS_KEY = "AKIAIOSFODNN7EXAMPLE"


def get_user(conn, user_id, cache={}):
    cur = conn.cursor()
    cur.execute(f"SELECT * FROM users WHERE id = {user_id}")
    try:
        return cur.fetchone()
    except:
        return None
"""


async def wait_done(
    client: httpx.AsyncClient, rid: str, headers: dict[str, str], limit_s: float = 60
) -> dict:
    loop = asyncio.get_running_loop()
    end = loop.time() + limit_s
    while loop.time() < end:
        r = await client.get(f"/api/v1/reviews/{rid}", headers=headers)
        body = r.json()
        if body["status"] in ("completed", "failed", "cancelled"):
            return body
        await asyncio.sleep(0.2)
    raise AssertionError("review did not finish in time")


async def paste(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    content: str = SAMPLE_PY,
    filename: str = "app/db.py",
) -> str:
    r = await client.post(
        "/api/v1/reviews/paste", headers=headers, json={"filename": filename, "content": content}
    )
    assert r.status_code == 202, r.text
    return r.json()["review_id"]
