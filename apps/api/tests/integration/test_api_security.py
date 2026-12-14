"""API-level security behavior (doc 08 §3.2, §3.6)."""

from __future__ import annotations

import io
import zipfile

import httpx

from tests.helpers import paste, wait_done


async def test_review_endpoints_require_session(client: httpx.AsyncClient) -> None:
    r = await client.post("/api/v1/reviews/paste", json={"filename": "a.py", "content": "x=1"})
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["type"].endswith("/unauthorized") and r.json()["request_id"]


async def test_idor_returns_404_not_403(client: httpx.AsyncClient, auth) -> None:
    rid = await paste(client, auth)
    await wait_done(client, rid, auth)
    other = {"Authorization": "Bearer " + (await client.post("/api/v1/sessions")).json()["token"]}
    for path in ("", "/files", "/findings", "/report", "/telemetry", "/events"):
        r = await client.get(f"/api/v1/reviews/{rid}{path}", headers=other)
        assert r.status_code == 404, path
    assert (await client.delete(f"/api/v1/reviews/{rid}", headers=other)).status_code == 404
    assert (await client.get(f"/api/v1/reviews/{rid}")).status_code == 404  # anonymous


async def test_invalid_token_is_401(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/v1/reviews", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401


async def test_zip_slip_rejected(client: httpx.AsyncClient, auth) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../../etc/evil.py", "x = 1\n")
    r = await client.post(
        "/api/v1/reviews/upload",
        headers=auth,
        files={"file": ("x.zip", buf.getvalue(), "application/zip")},
    )
    assert r.status_code == 400 and r.json()["type"].endswith("/unsafe-archive")


async def test_zip_bomb_rejected(client: httpx.AsyncClient, auth) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.py", "a" * (6 * 1024 * 1024))  # 6 MB of 'a' compresses ~1000:1
    r = await client.post(
        "/api/v1/reviews/upload",
        headers=auth,
        files={"file": ("x.zip", buf.getvalue(), "application/zip")},
    )
    assert r.status_code in (400, 413)


async def test_upload_size_limit(client: httpx.AsyncClient, auth) -> None:
    big = b"x = 1\n" * (400 * 1024)  # ~2.4 MB > 2 MB test limit
    r = await client.post(
        "/api/v1/reviews/upload", headers=auth, files={"file": ("a.py", big, "text/x-python")}
    )
    assert r.status_code == 413


async def test_unsupported_file_type(client: httpx.AsyncClient, auth) -> None:
    r = await client.post(
        "/api/v1/reviews/paste", headers=auth, json={"filename": "a.rb", "content": "puts 1"}
    )
    assert r.status_code == 400


async def test_github_url_must_be_github(client: httpx.AsyncClient, auth) -> None:
    for url in (
        "https://evil.com/a/b",
        "http://github.com/a/b",
        "https://github.com/a",
        "https://github.com/a/b/../../x",
        "file:///etc/passwd",
    ):
        r = await client.post("/api/v1/reviews/github", headers=auth, json={"url": url})
        assert r.status_code in (400, 422), url


async def test_user_quota(client: httpx.AsyncClient, auth, app_ctx) -> None:
    app_ctx.state.cg.settings.live_reviews_per_user_per_day = 1
    try:
        await paste(client, auth)
        r = await client.post(
            "/api/v1/reviews/paste", headers=auth, json={"filename": "a.py", "content": "x = 1\n"}
        )
    finally:
        app_ctx.state.cg.settings.live_reviews_per_user_per_day = 1000
    assert r.status_code == 429 and r.json()["type"].endswith("/quota-exceeded")
    assert "retry-after" in r.headers


async def test_delete_removes_review(client: httpx.AsyncClient, auth) -> None:
    rid = await paste(client, auth)
    await wait_done(client, rid, auth)
    assert (await client.delete(f"/api/v1/reviews/{rid}", headers=auth)).status_code == 204
    assert (await client.get(f"/api/v1/reviews/{rid}", headers=auth)).status_code == 404


async def test_list_reviews_paginates(client: httpx.AsyncClient, auth) -> None:
    ids = [await paste(client, auth) for _ in range(3)]
    for rid in ids:
        await wait_done(client, rid, auth)
    page1 = (await client.get("/api/v1/reviews?limit=2", headers=auth)).json()
    assert len(page1["items"]) == 2 and page1["next_cursor"]
    page2 = (
        await client.get(f"/api/v1/reviews?limit=2&cursor={page1['next_cursor']}", headers=auth)
    ).json()
    got = [i["id"] for i in page1["items"] + page2["items"]]
    assert sorted(got) == sorted(ids)


async def test_meta_and_health(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    limits = (await client.get("/api/v1/meta/limits")).json()
    assert limits["retention_hours"] == 24 and "Gemini" in limits["llm_provider_notice"]
    r = await client.get("/healthz")
    assert r.headers.get("x-request-id")


async def test_findings_filters(client: httpx.AsyncClient, auth) -> None:
    rid = await paste(client, auth)
    await wait_done(client, rid, auth)
    base = f"/api/v1/reviews/{rid}/findings"
    high = (await client.get(base + "?severity=high", headers=auth)).json()["items"]
    assert high and all(f["severity"] == "high" for f in high)
    sec = (await client.get(base + "?category=security", headers=auth)).json()["items"]
    assert sec and all(f["category"].startswith("security.") for f in sec)
    one = (await client.get(base + "?limit=1", headers=auth)).json()
    assert len(one["items"]) == 1 and one["next_cursor"]
    fid = one["items"][0]["id"]
    detail = (await client.get(f"{base}/{fid}", headers=auth)).json()
    assert detail["evidence"]
