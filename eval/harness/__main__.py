"""Evaluation harness CLI (doc 10 §8).

    uv run python -m harness validate
    uv run python -m harness run --config static_only
    uv run python -m harness run --config all --repeat 3 --provider gemini     # needs a key
    uv run python -m harness run --config all --provider replay                # re-score recordings

Manual only: CI runs `validate` and the matcher unit tests, never LLM configs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
import uuid
from pathlib import Path
from typing import Any

from codeguardian.core.config import get_settings
from codeguardian.core.logging import configure_logging
from codeguardian.llm.providers import FakeLLMClient, GeminiClient, LLMProvider, RecordingClient
from harness.labels import load_all
from harness.runner import (
    CONFIGS,
    LLM_CONFIGS,
    SpyProvider,
    prompt_versions,
    report_name,
    run_config,
    score_config,
)

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
RECORDINGS = ROOT / "recordings"


def build_provider(kind: str, settings: Any) -> LLMProvider | None:
    if kind == "none":
        return None
    if kind == "fake":
        return FakeLLMClient()
    if kind == "replay":
        return RecordingClient(FakeLLMClient(), RECORDINGS, replay_only=True)
    gemini = GeminiClient(settings.gemini_api_key or "", settings.env)
    return RecordingClient(gemini, RECORDINGS) if kind == "record" else gemini


def _rng(c: dict[str, Any], key: str) -> str:
    """Mean, plus min-max when there were repeats."""
    text = f"{c[key]['mean']}"
    if c["repeats"] > 1:
        text += f" ({c[key]['min']}-{c[key]['max']})"
    return text


def render_md(report: dict[str, Any]) -> str:
    lines = [
        f"# Evaluation report `{report['run_id']}`",
        "",
        f"- git: `{report['git_sha']}` · benchmark v{report['benchmark_version']} · "
        f"labels: {report['label_count']} · provider: `{report['provider']}`",
        f"- models: {report['models']}",
        "",
        "| Config | Precision | Recall | F1 | TP | FP | FN | FP/KLOC clean | p50 s |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, c in report["configs"].items():
        if c.get("skipped"):
            lines.append(f"| {name} | skipped: {c['skipped']} |||||||| ")
            continue
        o = c["runs"][0]["strict"]["overall"]
        lines.append(
            f"| {name} | {_rng(c, 'precision')} | {_rng(c, 'recall')} | {_rng(c, 'f1')} "
            f"| {o['tp']} | {o['fp']} | {o['fn']} | {c['runs'][0]['fp_per_kloc_clean']} "
            f"| {c['latency_s']['p50']} |"
        )
    lines += [
        "",
        "Strict matching (tol = 0), top-level category. Raw counts are shown because "
        "the benchmark is small and percentages have wide error bars.",
        "",
        f"Redaction check: planted secrets seen in LLM requests = "
        f"**{report['redaction_leaks']}** (must be 0).",
    ]
    return "\n".join(lines) + "\n"


async def run(args: argparse.Namespace) -> int:
    settings = get_settings().model_copy(
        update={
            "use_postgres_checkpointer": False,
            "llm_cache_enabled": args.repeat == 1 and not args.no_cache,  # repeats must be fresh
            "workspace_root": Path(tempfile.mkdtemp(prefix="cg-eval-")),
            "max_tokens_per_review": 1_000_000,
            "max_files_per_review": 500,
            "log_level": "WARNING",
        }
    )
    if args.provider in ("fake", "replay"):  # no real API behind it: don't throttle
        settings.rpm_limits = {settings.model_specialist: 100_000, settings.model_reasoner: 100_000}
        settings.rpd_limits = {settings.model_specialist: 10**9, settings.model_reasoner: 10**9}
    configure_logging("WARNING")
    labels = load_all()
    configs = list(CONFIGS) if args.config == "all" else [args.config]
    provider = build_provider(args.provider, settings)
    spy = SpyProvider(provider) if provider else None
    out: dict[str, Any] = {}
    for cfg in configs:
        if cfg in LLM_CONFIGS and spy is None:
            out[cfg] = {"skipped": "no LLM provider (use --provider)"}
            print(f"{cfg}: skipped (no provider)")
            continue
        runs = []
        for i in range(args.repeat if cfg in LLM_CONFIGS else 1):
            runs.append(await run_config(cfg, i, settings, spy, labels, keep=args.keep))
        out[cfg] = score_config(runs, labels)
        o = out[cfg]["runs"][0]["strict"]["overall"]
        print(
            f"{cfg}: P={o['precision']} R={o['recall']} F1={o['f1']} "
            f"(tp={o['tp']} fp={o['fp']} fn={o['fn']})"
        )
    secrets = [s for rl in labels.values() for s in rl.planted_secrets]
    leaks = sum(p.count(s) for p in (spy.prompts if spy else []) for s in secrets)
    version = next(iter(labels.values())).version
    name = report_name(version)
    report = {
        "run_id": str(uuid.uuid4()),
        "name": name,
        "git_sha": name.split("_")[1],
        "benchmark_version": version,
        "provider": args.provider,
        "label_count": sum(len(rl.issues) for rl in labels.values()),
        "models": {"specialist": settings.model_specialist, "reasoner": settings.model_reasoner},
        "prompt_versions": prompt_versions(),
        "configs": out,
        "redaction_leaks": leaks,
        "llm_requests": len(spy.prompts) if spy else 0,
    }
    if not args.dry_run:
        REPORTS.mkdir(exist_ok=True)
        (REPORTS / f"{name}.json").write_text(json.dumps(report, indent=1))
        (REPORTS / f"{name}.md").write_text(render_md(report))
        print(f"wrote {REPORTS / name}.json/.md")
    return 1 if leaks else 0


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m harness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate", help="validate all labels.yaml files")
    r = sub.add_parser("run")
    r.add_argument("--config", choices=[*CONFIGS, "all"], default="static_only")
    r.add_argument("--repeat", type=int, default=1)
    r.add_argument(
        "--provider", choices=["none", "gemini", "record", "replay", "fake"], default="none"
    )
    r.add_argument("--no-cache", action="store_true")
    r.add_argument("--keep", action="store_true", help="keep reviews in the DB for inspection")
    r.add_argument("--dry-run", action="store_true", help="don't write a report")
    args = ap.parse_args()
    if args.cmd == "validate":
        labels = load_all()
        n = sum(len(x.issues) for x in labels.values())
        print(
            f"ok: {len(labels)} repos, {n} labels, benchmark v{next(iter(labels.values())).version}"
        )
        return
    raise SystemExit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
