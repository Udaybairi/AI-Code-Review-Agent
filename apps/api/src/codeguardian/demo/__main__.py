"""Demo mode CLI (doc 01 §1, doc 08 §4).

    python -m codeguardian.demo seed      # review the bundled samples, store as is_demo
    python -m codeguardian.demo export DIR  # write static JSON for the frontend

`seed` uses the configured LLM provider. With LLM_PROVIDER=gemini the demo shows real
agent output; with LLM_PROVIDER=none it is a static-analysis-only demo, and the report
says so (config.llm_provider). Nothing here fabricates findings.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from sqlalchemy import delete

from codeguardian.core.config import get_settings
from codeguardian.core.logging import configure_logging
from codeguardian.db.models import ReviewJob
from codeguardian.db.session import Database
from codeguardian.graph.nodes import Deps
from codeguardian.ingestion.filters import accept_path, build_file
from codeguardian.ingestion.models import IngestionResult
from codeguardian.llm.factory import build_llm
from codeguardian.main import checkpointer_ctx
from codeguardian.services.events import EventBus
from codeguardian.services.reviews import create_review
from codeguardian.services.runner import ReviewRunner

SAMPLES = Path(__file__).parent / "samples"
DEMOS = {
    "notes-api": "Python notes API (SQL injection, pickle, shell, path traversal)",
    "express-shop": "Express shop API (template-literal SQL, XSS, command injection)",
    "react-widgets": "React + TypeScript widgets (dangerouslySetInnerHTML, effects)",
}


def ingest_dir(slug: str) -> IngestionResult:
    settings = get_settings()
    root = SAMPLES / slug
    files = []
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            if accept_path(rel) is None:
                files.append(build_file(rel, p.read_bytes(), settings))
    return IngestionResult(
        "zip",
        f"demo/{slug}",
        files,
        None,
        {"files_reviewed": len(files), "files_skipped": 0, "skipped": []},
    )


async def seed() -> None:
    settings = get_settings()
    db = Database(settings)
    events = EventBus(db)
    llm = build_llm(settings, db)
    async with checkpointer_ctx(settings) as cp:
        runner = ReviewRunner(Deps(settings, db, events, llm), cp)
        for slug in DEMOS:
            async with db.session() as s:
                await s.execute(delete(ReviewJob).where(ReviewJob.demo_slug == slug))
                await s.commit()
            job = await create_review(
                db, settings, ingest_dir(slug), user_id=None, is_demo=True, demo_slug=slug
            )
            await runner.submit(str(job.id))
            async with db.session() as s:
                status = (await s.get(ReviewJob, job.id)).status  # type: ignore[union-attr]
            print(f"{slug}: {status} ({job.id})")
    await db.dispose()


async def export(out_dir: Path) -> None:
    """Dump demo reviews through the real API handlers so shapes match exactly."""
    import httpx

    from codeguardian.main import create_app

    settings = get_settings().model_copy(update={"log_level": "WARNING"})
    app = create_app(settings, start_background=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    index: list[dict[str, Any]] = []
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://demo") as c:

            async def get(path: str) -> Any:
                r = await c.get(path)
                r.raise_for_status()
                return r.json()

            for summary in await get("/api/v1/demo/reviews"):
                rid, slug = summary["id"], summary["demo_slug"]
                files = await get(f"/api/v1/reviews/{rid}/files")
                bundle = {
                    "detail": await get(f"/api/v1/demo/reviews/{slug}"),
                    "files": files,
                    "contents": {
                        f["id"]: await get(f"/api/v1/reviews/{rid}/files/{f['id']}")
                        for f in files
                        if not f["skipped"]
                    },
                    "findings": (
                        await get(
                            f"/api/v1/reviews/{rid}/findings?include_uncertain=true&limit=200"
                        )
                    )["items"],
                    "report": await get(f"/api/v1/reviews/{rid}/report"),
                    "telemetry": await get(f"/api/v1/reviews/{rid}/telemetry"),
                    "description": DEMOS.get(slug, ""),
                }
                (out_dir / f"{slug}.json").write_text(json.dumps(bundle, indent=1))
                index.append({**summary, "description": DEMOS.get(slug, "")})
    (out_dir / "index.json").write_text(json.dumps(index, indent=1))
    print(f"exported {len(index)} demo reviews to {out_dir}")


def main() -> None:
    configure_logging("WARNING")
    ap = argparse.ArgumentParser(prog="python -m codeguardian.demo")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed")
    ex = sub.add_parser("export")
    ex.add_argument("out_dir", type=Path)
    args = ap.parse_args()
    if args.cmd == "seed":
        asyncio.run(seed())
    else:
        asyncio.run(export(args.out_dir))


if __name__ == "__main__":
    main()
