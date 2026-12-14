"""End-to-end review through the API with the scripted fake LLM (no network)."""

from __future__ import annotations

import io
import zipfile

import httpx

from tests.helpers import SAMPLE_PY, paste, wait_done

SECRET = "AKIAIOSFODNN7EXAMPLE"


async def test_paste_review_happy_path(client: httpx.AsyncClient, auth, fake_llm) -> None:
    rid = await paste(client, auth)
    detail = await wait_done(client, rid, auth)
    assert detail["status"] == "completed", detail
    assert detail["degraded"] is False

    r = await client.get(f"/api/v1/reviews/{rid}/findings", headers=auth)
    items = r.json()["items"]
    by_cat = {f["category"]: f for f in items}

    # The SQL injection is reported once: Bandit/Ruff + security agent merged and verified.
    sqli = [f for f in items if f["category"] == "security.injection"]
    assert len(sqli) == 1
    assert sqli[0]["verification_status"] == "verified"
    names = {s["name"] for s in sqli[0]["sources"]}
    assert "security" in names and ({"bandit", "ruff"} & names)
    assert sqli[0]["confidence"] >= 0.9

    # The secret is reported by type, never by value.
    assert "security.hardcoded_secret" in by_cat
    # AST checks: mutable default (merged with Ruff B006 into one finding) + bare except.
    mutable = [f for f in items if f["category"] == "bug.logic"]
    assert len(mutable) == 1
    assert {"ast", "ruff"} <= {s["name"] for s in mutable[0]["sources"]}
    assert "bug.exception" in by_cat

    # The bug agent's fabricated quote was rejected (not shown) and counted in the report.
    assert all(f["title"] != "Invented bug" for f in items)
    rep = (await client.get(f"/api/v1/reviews/{rid}/report", headers=auth)).json()
    assert {"agent": "bug", "reason": "quote_mismatch", "count": 1} in rep["rejected_llm_findings"]
    md = await client.get(f"/api/v1/reviews/{rid}/report?format=md", headers=auth)
    assert md.headers["content-type"].startswith("text/markdown")
    assert "SQL" in md.text

    # Telemetry: tools + 5 agents recorded.
    tel = (await client.get(f"/api/v1/reviews/{rid}/telemetry", headers=auth)).json()
    agents = {t["agent"] for t in tel}
    assert {
        "ruff",
        "bandit",
        "ast",
        "security",
        "bug",
        "quality",
        "performance",
        "testing",
    } <= agents

    # Events are replayable in order and end with review.completed.
    ev = (await client.get(f"/api/v1/reviews/{rid}/events?after_seq=0", headers=auth)).json()
    seqs = [e["seq"] for e in ev["events"]]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    assert ev["events"][-1]["type"] == "review.completed"

    # Redaction held: the secret never reached the LLM or the file API.
    assert fake_llm.requests and all(SECRET not in r.prompt for r in fake_llm.requests)
    files = (await client.get(f"/api/v1/reviews/{rid}/files", headers=auth)).json()
    content = (
        await client.get(f"/api/v1/reviews/{rid}/files/{files[0]['id']}", headers=auth)
    ).json()["content"]
    assert SECRET not in content and "<<REDACTED_SECRET_1>>" in content
    assert content.count("\n") == SAMPLE_PY.count("\n")  # line numbers unchanged


async def test_zip_upload(client: httpx.AsyncClient, auth) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("pkg/db.py", SAMPLE_PY)
        zf.writestr("web/app.js", "function f(x) { return eval(x); }\n")
        zf.writestr("node_modules/lib/index.js", "eval('x')\n")
        zf.writestr("README.md", "# hi\n")
    r = await client.post(
        "/api/v1/reviews/upload",
        headers=auth,
        files={"file": ("code.zip", buf.getvalue(), "application/zip")},
    )
    assert r.status_code == 202, r.text
    rid = r.json()["review_id"]
    assert r.json()["limits_applied"]["files_reviewed"] == 2
    detail = await wait_done(client, rid, auth)
    assert detail["status"] == "completed"
    files = (await client.get(f"/api/v1/reviews/{rid}/files", headers=auth)).json()
    assert sorted(f["path"] for f in files) == ["pkg/db.py", "web/app.js"]
    js = (
        await client.get(f"/api/v1/reviews/{rid}/findings?category=security", headers=auth)
    ).json()["items"]
    assert any(f["path"] == "web/app.js" for f in js)
