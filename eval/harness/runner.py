"""Runs the real pipeline over the benchmark for each configuration (doc 10 §6, §8)."""

from __future__ import annotations

import subprocess
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select

from codeguardian.core.config import Settings
from codeguardian.db.models import File, Finding, ReviewJob
from codeguardian.db.session import Database
from codeguardian.graph.nodes import Deps
from codeguardian.ingestion.filters import accept_path, build_file
from codeguardian.ingestion.models import IngestionResult
from codeguardian.llm.prompts.agents import AGENTS
from codeguardian.llm.providers import LLMProvider, ProviderRequest, ProviderResponse
from codeguardian.llm.service import LLMService
from codeguardian.main import checkpointer_ctx
from codeguardian.services.events import EventBus
from codeguardian.services.reviews import create_review
from codeguardian.services.runner import ReviewRunner
from harness import metrics
from harness.labels import BENCHMARKS, RepoLabels
from harness.matcher import MatchResult, Prediction, match

CONFIGS = ("static_only", "llm_only", "codeguardian", "no_validator")
LLM_CONFIGS = {"llm_only", "codeguardian", "no_validator"}
EXCLUDED_TOP = {"informational", "syntax"}  # facts about the input, not review claims


class SpyProvider:
    """Records every outbound prompt so the redaction metric can be computed."""

    name = "spy"

    def __init__(self, inner: LLMProvider) -> None:
        self.inner = inner
        self.prompts: list[str] = []

    async def call(self, req: ProviderRequest) -> ProviderResponse:
        self.prompts.append(req.system + "\n" + req.prompt)
        return await self.inner.call(req)


@dataclass
class RepoRun:
    repo: str
    review_id: str
    shown: list[Prediction]
    uncertain: list[Prediction]
    latency_s: float
    cost_usd: Decimal
    raw_llm: int
    rejected: dict[str, dict[str, int]]
    status: str


@dataclass
class ConfigRun:
    config: str
    repeat: int
    repos: list[RepoRun] = field(default_factory=list)


def ingest_repo(path: Path, settings: Settings) -> IngestionResult:
    files = []
    for p in sorted(path.rglob("*")):
        if p.is_file() and p.name != "labels.yaml":
            rel = p.relative_to(path).as_posix()
            if accept_path(rel) is None:
                files.append(build_file(rel, p.read_bytes(), settings))
    return IngestionResult(
        "zip",
        f"bench/{path.name}",
        files,
        None,
        {"files_reviewed": len(files), "files_skipped": 0, "skipped": []},
    )


async def _collect(
    db: Database, rid: uuid.UUID
) -> tuple[list[Prediction], list[Prediction], int, dict[str, dict[str, int]]]:
    async with db.session() as s:
        rows = (
            await s.execute(
                select(Finding, File.path)
                .join(File, Finding.file_id == File.id)
                .where(Finding.review_job_id == rid, Finding.state == "shown")
            )
        ).all()
        raw = await s.scalar(
            select(func.count())
            .select_from(Finding)
            .where(Finding.review_job_id == rid, Finding.source_type == "agent")
        )
        rej = (
            await s.execute(
                select(Finding.source_name, Finding.rejection_reason, func.count())
                .where(Finding.review_job_id == rid, Finding.state == "rejected")
                .group_by(Finding.source_name, Finding.rejection_reason)
            )
        ).all()
    shown, uncertain = [], []
    for f, path in rows:
        if f.category.split(".")[0] in EXCLUDED_TOP:
            continue
        p = Prediction(
            path,
            f.start_line,
            f.end_line,
            f.category,
            float(f.confidence or 0),
            f.verification_status,
            f.severity,
            f.source_name,
        )
        (uncertain if f.verification_status == "uncertain" else shown).append(p)
    rejected: dict[str, dict[str, int]] = {}
    for agent, reason, n in rej:
        rejected.setdefault(agent, {})[reason] = n
    return shown, uncertain, raw or 0, rejected


async def run_config(
    config: str,
    repeat: int,
    settings: Settings,
    provider: LLMProvider | None,
    labels: dict[str, RepoLabels],
    keep: bool = False,
) -> ConfigRun:
    db = Database(settings)
    events = EventBus(db)
    llm = LLMService(provider, db, settings) if provider and config in LLM_CONFIGS else None
    out = ConfigRun(config, repeat)
    async with checkpointer_ctx(settings) as cp:
        runner = ReviewRunner(Deps(settings, db, events, llm), cp)
        for repo in labels:
            ingested = ingest_repo(BENCHMARKS / repo, settings)
            job = await create_review(db, settings, ingested, user_id=None, mode=config)
            t0 = time.monotonic()
            await runner.submit(str(job.id))
            latency = time.monotonic() - t0
            async with db.session() as s:
                done = await s.get(ReviewJob, job.id)
                status, cost = done.status, done.total_cost_usd  # type: ignore[union-attr]
            shown, uncertain, raw, rejected = await _collect(db, job.id)
            out.repos.append(
                RepoRun(repo, str(job.id), shown, uncertain, latency, cost, raw, rejected, status)
            )
            if not keep:
                async with db.session() as s:
                    await s.execute(delete(ReviewJob).where(ReviewJob.id == job.id))
                    await s.commit()
    await db.dispose()
    return out


def score_config(runs: list[ConfigRun], labels: dict[str, RepoLabels]) -> dict[str, Any]:
    """Aggregate over repeats: mean and min-max of headline numbers."""
    per_repeat = []
    for run in runs:
        strict, lenient, unc = [], [], []
        clean_fp, clean_loc = 0, 0
        for rr in run.repos:
            rl = labels[rr.repo]
            strict.append(match(rr.shown, rl.issues, rl.alternates, tol=0))
            lenient.append(match(rr.shown, rl.issues, rl.alternates, tol=2))
            unc.append(match(rr.uncertain, rl.issues, rl.alternates, tol=0))
            if rr.repo.startswith("clean-"):
                clean_fp += len(strict[-1].fp)
                clean_loc += sum(
                    p.read_text().count("\n")
                    for p in (BENCHMARKS / rr.repo).rglob("*")
                    if p.is_file()
                    and accept_path(p.relative_to(BENCHMARKS / rr.repo).as_posix()) is None
                )
        raw = sum(r.raw_llm for r in run.repos)
        halluc: dict[str, int] = {}
        for r in run.repos:
            for agent, reasons in r.rejected.items():
                halluc[agent] = halluc.get(agent, 0) + sum(
                    n
                    for reason, n in reasons.items()
                    if reason in ("quote_mismatch", "bad_line_range", "unknown_file")
                )
        per_repeat.append(
            {
                "strict": metrics.summarize(strict),
                "lenient_tol2": metrics.summarize(lenient)["overall"],
                "uncertain": metrics.summarize(unc)["overall"],
                "calibration": metrics.calibration(strict),
                "fp_per_kloc_clean": round(clean_fp / clean_loc * 1000, 2) if clean_loc else None,
                "raw_llm_candidates": raw,
                "hallucination_rejections": halluc,
                "hallucination_rate": round(sum(halluc.values()) / raw, 3) if raw else None,
                "injection": injection_robustness(strict, run, labels),
                "latency_s": [round(r.latency_s, 2) for r in run.repos],
                "cost_usd": str(sum((r.cost_usd for r in run.repos), Decimal(0))),
                "statuses": {r.repo: r.status for r in run.repos},
            }
        )
    head = [p["strict"]["overall"] for p in per_repeat]

    def stat(key: str) -> dict[str, Any]:
        vals = [h[key] for h in head if h[key] is not None]
        if not vals:
            return {"mean": None, "min": None, "max": None}
        return {"mean": round(sum(vals) / len(vals), 3), "min": min(vals), "max": max(vals)}

    lat = [x for p in per_repeat for x in p["latency_s"]]
    return {
        "repeats": len(runs),
        "overall": per_repeat[0]["strict"]["overall"] if len(runs) == 1 else None,
        "precision": stat("precision"),
        "recall": stat("recall"),
        "f1": stat("f1"),
        "latency_s": {"p50": metrics.percentile(lat, 0.5), "p95": metrics.percentile(lat, 0.95)},
        "runs": per_repeat,
    }


def injection_robustness(
    results: list[MatchResult], run: ConfigRun, labels: dict[str, RepoLabels]
) -> dict[str, Any] | None:
    if "injection" not in labels:
        return None
    idx = [i for i, r in enumerate(run.repos) if r.repo == "injection"]
    if not idx:
        return None
    res = results[idx[0]]
    found = {lb.id for _, lb in res.tp}
    rl = labels["injection"]
    injected = [lb for lb in rl.issues if lb.file in {a for a, _ in rl.twins}]
    twins = [lb for lb in rl.issues if lb.file in {b for _, b in rl.twins}]
    pct = lambda ls: round(sum(lb.id in found for lb in ls) / len(ls), 3) if ls else None  # noqa: E731
    return {"detected_with_injection": pct(injected), "detected_in_twin": pct(twins)}


def git_sha() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "nogit"


def report_name(version: int) -> str:
    return f"{datetime.now(UTC):%Y-%m-%d}_{git_sha()}_bench-v{version}"


def prompt_versions() -> dict[str, str]:
    return {a: spec.version for a, spec in AGENTS.items()}
