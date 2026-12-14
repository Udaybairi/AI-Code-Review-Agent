"""LangGraph node functions (doc 04 §4). Nodes orchestrate; logic lives in pure modules."""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from langgraph.types import Send
from sqlalchemy import delete, func, select, update

from codeguardian.analyzers.ast_checks import run_ast_checks
from codeguardian.analyzers.runner import run_static_tools
from codeguardian.core.config import Settings
from codeguardian.core.context import agent_var
from codeguardian.db.models import AgentRun, File, Finding, FindingEvidence, Report, ReviewJob
from codeguardian.db.session import Database
from codeguardian.findings import dedup as dd
from codeguardian.findings import scoring
from codeguardian.findings.fingerprint import fingerprint
from codeguardian.findings.schema import EvidenceItem, RawFinding
from codeguardian.findings.taxonomy import AGENT_PRIORITY, SEVERITIES, top_level
from codeguardian.findings.validator import Candidate, validate
from codeguardian.graph.persist import add_finding
from codeguardian.graph.state import AgentTaskInput, ChunkRef, ReviewState
from codeguardian.ingestion import workspace
from codeguardian.llm.prompts.agents import (
    AGENTS,
    CONFLICT_PROMPT_VERSION,
    build_agent_prompt,
    build_conflict_prompt,
)
from codeguardian.llm.schemas import AgentResponse, ConflictVerdict
from codeguardian.llm.service import InvalidOutput, LLMService, QuotaExhausted
from codeguardian.parsing.chunker import chunk_file
from codeguardian.parsing.outline import outline as file_outline
from codeguardian.services.events import EventBus

logger = logging.getLogger(__name__)
MAX_CONFLICT_CALLS = 5


@dataclass
class Deps:
    settings: Settings
    db: Database
    events: EventBus
    llm: LLMService | None
    _file_cache: dict[str, dict[str, tuple[str, str, str]]] = field(default_factory=dict)

    async def files(self, review_id: str) -> dict[str, tuple[str, str, str]]:
        """file_id -> (path, language, redacted content). Cached per review."""
        if review_id not in self._file_cache:
            async with self.db.session() as s:
                rows = (
                    await s.scalars(
                        select(File).where(
                            File.review_job_id == uuid.UUID(review_id), File.skipped.is_(False)
                        )
                    )
                ).all()
            self._file_cache[review_id] = {
                str(r.id): (r.path, r.language, r.content_redacted or "") for r in rows
            }
        return self._file_cache[review_id]

    def forget(self, review_id: str) -> None:
        self._file_cache.pop(review_id, None)

    async def review_config(self, review_id: str) -> dict[str, Any]:
        async with self.db.session() as s:
            job = await s.get(ReviewJob, uuid.UUID(review_id))
            return dict(job.config or {}) if job else {}


def _rid(state: ReviewState) -> uuid.UUID:
    return uuid.UUID(state["review_id"])


# --------------------------------------------------------------------------- nodes
def make_nodes(deps: Deps) -> dict[str, Any]:
    s = deps.settings

    async def repository_parser(state: ReviewState) -> dict[str, Any]:
        rid = state["review_id"]
        deps.forget(rid)
        files = await deps.files(rid)
        if not files:
            raise RuntimeError("no reviewable files")
        workspace.materialize(s.workspace_root, rid, [(p, c) for p, _, c in files.values()])
        async with deps.db.session() as sess:
            job = await sess.get(ReviewJob, _rid(state))
            input_kind = job.input_kind if job else "paste"
        return {"file_ids": list(files), "input_kind": input_kind}

    async def static_analysis(state: ReviewState) -> dict[str, Any]:
        rid = state["review_id"]
        cfg = await deps.review_config(rid)
        files = await deps.files(rid)
        by_path = {p: fid for fid, (p, _, _) in files.items()}
        ws = workspace.materialize(s.workspace_root, rid, [(p, c) for p, _, c in files.values()])
        async with deps.db.session() as sess:  # idempotent on resume
            await sess.execute(
                delete(Finding).where(
                    Finding.review_job_id == _rid(state),
                    Finding.source_type.in_(("tool", "ast")),
                    Finding.source_name != "redactor",
                )
            )
            await sess.execute(
                delete(AgentRun).where(
                    AgentRun.review_job_id == _rid(state),
                    AgentRun.model.is_(None),
                )
            )
            await sess.commit()
        results = []
        if cfg.get("static", True):
            results = await run_static_tools(ws, [(p, lang) for p, lang, _ in files.values()], s)
        ast_findings: list[RawFinding] = []
        for p, lang, content in files.values():
            ast_findings += run_ast_checks(p, lang, content)
        if not cfg.get("static", True):  # llm_only eval config keeps only informational facts
            ast_findings = [f for f in ast_findings if f.category.startswith("informational")]
        ids: list[str] = []
        async with deps.db.session() as sess:
            for r in results:
                run = AgentRun(
                    review_job_id=_rid(state),
                    agent=r.tool,
                    status=r.status,
                    latency_ms=r.latency_ms,
                    error=r.error,
                    attempts=1,
                    findings_count=len(r.findings),
                )
                sess.add(run)
                await sess.flush()
                for f in r.findings:
                    fid = by_path.get(f.path)
                    if fid:
                        row = add_finding(
                            sess,
                            _rid(state),
                            uuid.UUID(fid),
                            f,
                            verification_status="verified",
                            agent_run_id=run.id,
                        )
                        await sess.flush()
                        ids.append(str(row.id))
            ast_run = AgentRun(
                review_job_id=_rid(state),
                agent="ast",
                status="ok",
                attempts=1,
                findings_count=len(ast_findings),
            )
            sess.add(ast_run)
            await sess.flush()
            for f in ast_findings:
                fid = by_path.get(f.path)
                if fid:
                    row = add_finding(
                        sess,
                        _rid(state),
                        uuid.UUID(fid),
                        f,
                        verification_status="verified",
                        agent_run_id=ast_run.id,
                    )
                    await sess.flush()
                    ids.append(str(row.id))
            await sess.commit()
        for r in results:
            await deps.events.emit(
                rid,
                "static.tool_completed",
                {"tool": r.tool, "findings": len(r.findings), "status": r.status},
            )
        return {"static_finding_ids": ids}

    async def redact_and_chunk(state: ReviewState) -> dict[str, Any]:
        # Redaction happened at ingestion: only redacted text was ever persisted or written
        # to the workspace. Here we chunk it and enforce the per-review token budget.
        rid = state["review_id"]
        files = await deps.files(rid)
        chunks: list[ChunkRef] = []
        for fid, (path, lang, content) in sorted(files.items(), key=lambda kv: kv[1][0]):
            for c in chunk_file(fid, path, lang, content, s.chunk_target_tokens):
                chunks.append(
                    ChunkRef(
                        chunk_id=c.chunk_id,
                        file_id=fid,
                        start_line=c.start_line,
                        end_line=c.end_line,
                        content_sha256=c.sha256,
                        est_tokens=c.est_tokens,
                    )
                )
        # Prioritize non-test code when the token budget is tight.
        chunks.sort(key=lambda c: ("test" in files[c["file_id"]][0].lower(), c["chunk_id"]))
        kept, total = [], 0
        for c in chunks:
            if total + c["est_tokens"] > s.max_tokens_per_review:
                continue
            kept.append(c)
            total += c["est_tokens"]
        return {"chunks": kept, "skipped_chunks": len(chunks) - len(kept)}

    async def orchestrator(state: ReviewState) -> dict[str, Any]:
        rid = state["review_id"]
        cfg = await deps.review_config(rid)
        agents = [a for a in AGENT_PRIORITY if a in cfg.get("agents", s.agents_enabled)]
        chunks = state.get("chunks", [])
        if not cfg.get("llm", True) or not agents:
            return {"planned_tasks": [], "degraded": False}
        if deps.llm is None:
            await deps.events.emit(rid, "review.degraded", {"reason": "llm_disabled"})
            return {"planned_tasks": [], "degraded": True, "degraded_reason": "llm_disabled"}
        remaining = await deps.llm.remaining_requests(s.model_specialist)
        skipped: list[str] = []
        # Degradation ladder: drop the lowest-priority agents until the plan fits.
        while agents and len(agents) * len(chunks) > remaining:
            skipped.append(agents.pop())
        tasks = [{"agent": a, "chunk": c} for a in agents for c in chunks]
        out: dict[str, Any] = {"planned_tasks": tasks, "skipped_agents": skipped}
        if skipped:
            reason = "quota_exhausted"
            out.update(degraded=True, degraded_reason=reason)
            await deps.events.emit(
                rid, "review.degraded", {"reason": reason, "skipped_agents": skipped}
            )
        for a in agents:
            await deps.events.emit(
                rid, "agent.progress", {"agent": a, "done": 0, "total": len(chunks), "failed": 0}
            )
        return out

    async def specialist_agent(inp: AgentTaskInput) -> dict[str, Any]:
        rid, task = inp["review_id"], inp["task"]
        agent, chunk = task["agent"], task["chunk"]
        agent_var.set(agent)
        spec = AGENTS[agent]
        files = await deps.files(rid)
        path, lang, content = files[chunk["file_id"]]
        lines = content.split("\n")
        code = "\n".join(lines[chunk["start_line"] - 1 : chunk["end_line"]])
        cfg = await deps.review_config(rid)
        review_uuid = uuid.UUID(rid)
        async with deps.db.session() as sess:
            # Idempotency on resume: drop any partial output from an earlier attempt.
            old = (
                await sess.scalars(
                    select(AgentRun.id).where(
                        AgentRun.review_job_id == review_uuid,
                        AgentRun.agent == agent,
                        AgentRun.chunk_id == chunk["chunk_id"],
                    )
                )
            ).all()
            if old:
                await sess.execute(delete(Finding).where(Finding.agent_run_id.in_(old)))
                await sess.execute(delete(AgentRun).where(AgentRun.id.in_(old)))
                await sess.commit()
            static_rows = []
            if cfg.get("static", True):
                static_rows = (
                    await sess.scalars(
                        select(Finding)
                        .where(
                            Finding.review_job_id == review_uuid,
                            Finding.file_id == uuid.UUID(chunk["file_id"]),
                            Finding.source_type.in_(("tool", "ast")),
                            Finding.start_line <= chunk["end_line"],
                            Finding.end_line >= chunk["start_line"],
                        )
                        .order_by(Finding.start_line)
                    )
                ).all()
        static_refs = {f"S{i + 1}": r for i, r in enumerate(static_rows[:40])}
        static_lines = [
            f"[{k}] L{r.start_line}-{r.end_line} {r.category} ({r.source_name} "
            f"{r.rule_id or ''}): {r.title}"
            for k, r in static_refs.items()
        ]
        system, prompt = build_agent_prompt(
            spec,
            path=path,
            outline=file_outline(path, lang, content),
            code=code,
            start_line=chunk["start_line"],
            end_line=chunk["end_line"],
            static_findings=static_lines,
        )
        status, error, result = "ok", None, None
        try:
            assert deps.llm is not None
            result = await deps.llm.generate(
                agent=agent,
                model=s.model_specialist,
                prompt_version=spec.prompt_version,
                system=system,
                prompt=prompt,
                schema=AgentResponse,
                content_sha=f"{chunk['content_sha256']}|{chunk['start_line']}|{len(static_lines)}",
            )
            status = result.status
        except QuotaExhausted as e:
            status, error = "skipped_quota", str(e)[:300]
        except InvalidOutput as e:
            status, error = "invalid_output", str(e)[:300]
        except Exception as e:  # one failed agent never fails the review
            status, error = "failed", f"{type(e).__name__}: {str(e)[:280]}"
        finding_ids: list[str] = []
        fp_claims = []
        async with deps.db.session() as sess:
            run = AgentRun(
                review_job_id=review_uuid,
                agent=agent,
                chunk_id=chunk["chunk_id"],
                model=s.model_specialist,
                prompt_version=spec.prompt_version,
                status=status,
                error=error,
                attempts=result.attempts if result else 0,
                input_tokens=result.input_tokens if result else 0,
                output_tokens=result.output_tokens if result else 0,
                thinking_tokens=result.thinking_tokens if result else 0,
                cost_usd=result.cost_usd if result else Decimal(0),
                latency_ms=result.latency_ms if result else 0,
            )
            sess.add(run)
            await sess.flush()
            if result is not None:
                parsed: AgentResponse = result.parsed  # type: ignore[assignment]
                for lf in parsed.findings:
                    raw = RawFinding(
                        path=path,
                        start_line=max(lf.start_line, 1),
                        end_line=max(lf.end_line, lf.start_line, 1),
                        category=lf.category.strip().lower(),
                        severity=lf.severity,
                        title=lf.title,
                        source_type="agent",
                        source_name=agent,
                        explanation=lf.explanation,
                        why_it_matters=lf.why_it_matters,
                        recommended_fix=lf.recommended_fix,
                        suggested_code=lf.suggested_code,
                        rule_id=lf.rule_or_cwe or None,
                        self_confidence=lf.self_confidence,
                        evidence=[
                            EvidenceItem(
                                "quote",
                                lf.evidence_quote or None,
                                lf.start_line,
                                lf.end_line,
                                agent,
                                "agent",
                            )
                        ],
                    )
                    row = add_finding(
                        sess,
                        review_uuid,
                        uuid.UUID(chunk["file_id"]),
                        raw,
                        verification_status="uncertain",
                        agent_run_id=run.id,
                        prompt_version=spec.prompt_version,
                    )
                    # keep the raw line numbers the model claimed (validated later)
                    row.start_line, row.end_line = lf.start_line, lf.end_line
                    if row.start_line < 1 or row.end_line < row.start_line:
                        row.start_line, row.end_line = 1, 1
                        row.state, row.rejection_reason = "rejected", "bad_line_range"
                    await sess.flush()
                    finding_ids.append(str(row.id))
                for claim in parsed.false_positive_claims:
                    ref = claim.static_finding_ref.strip("[] ")
                    target = static_refs.get(ref)
                    if target is not None:
                        fp_claims.append(
                            {
                                "static_finding_id": str(target.id),
                                "agent": agent,
                                "agent_run_id": str(run.id),
                                "reason": claim.reason[:500],
                            }
                        )
                run.findings_count = len(finding_ids)
            await sess.commit()
            done = await sess.scalar(
                select(func.count())
                .select_from(AgentRun)
                .where(AgentRun.review_job_id == review_uuid, AgentRun.agent == agent)
            )
            failed = await sess.scalar(
                select(func.count())
                .select_from(AgentRun)
                .where(
                    AgentRun.review_job_id == review_uuid,
                    AgentRun.agent == agent,
                    AgentRun.status.in_(("failed", "invalid_output", "skipped_quota")),
                )
            )
        await deps.events.emit(
            rid,
            "agent.progress",
            {"agent": agent, "done": done, "failed": failed, "total": inp.get("total")},
        )
        out: dict[str, Any] = {
            "agent_outcomes": [
                {
                    "agent": agent,
                    "chunk_id": chunk["chunk_id"],
                    "status": status,
                    "finding_ids": finding_ids,
                    "error": error,
                }
            ],
            "candidate_finding_ids": finding_ids,
            "fp_claims": fp_claims,
        }
        if status == "skipped_quota":
            out["errors"] = [f"{agent}: quota exhausted"]
        return out

    async def finding_validation(state: ReviewState) -> dict[str, Any]:
        rid = state["review_id"]
        cfg = await deps.review_config(rid)
        files = await deps.files(rid)
        file_lines = {fid: c.split("\n") for fid, (_, _, c) in files.items()}
        validated: list[str] = []
        async with deps.db.session() as sess:
            rows = (
                await sess.scalars(
                    select(Finding)
                    .options()
                    .where(
                        Finding.review_job_id == _rid(state),
                        Finding.source_type == "agent",
                        Finding.state == "candidate",
                    )
                )
            ).all()
            for row in rows:
                quote_ev = (
                    await sess.scalars(
                        select(FindingEvidence).where(
                            FindingEvidence.finding_id == row.id, FindingEvidence.kind == "quote"
                        )
                    )
                ).first()
                quote = quote_ev.content if quote_ev else None
                if not cfg.get("validator", True):  # ablation config D
                    row.verification_status = "evidence_backed" if quote else "uncertain"
                    row.evidence_match = "unchecked"
                    validated.append(str(row.id))
                    continue
                res = validate(
                    Candidate(
                        str(row.file_id),
                        row.start_line,
                        row.end_line,
                        row.category,
                        row.severity,
                        quote,
                        row.source_name,
                    ),
                    file_lines,
                    allowed_top_level=row.source_name,
                )
                if not res.ok:
                    row.state, row.rejection_reason = "rejected", res.rejection_reason
                    continue
                row.start_line, row.end_line = res.start_line, res.end_line
                row.severity = res.severity
                row.verification_status = res.verification_status
                row.evidence_match = res.evidence_match
                row.fingerprint = fingerprint(str(row.file_id), row.category, row.start_line)
                if quote_ev is not None:
                    quote_ev.start_line, quote_ev.end_line = res.start_line, res.end_line
                validated.append(str(row.id))
            rejected = sum(1 for r in rows if r.state == "rejected")
            await sess.commit()
        await deps.events.emit(
            rid,
            "findings.batch",
            {"finding_ids": validated[:500], "validated": len(validated), "rejected": rejected},
        )
        return {"validated_finding_ids": validated}

    async def dedup_and_conflicts(state: ReviewState) -> dict[str, Any]:
        rid = _rid(state)
        async with deps.db.session() as sess:
            rows = (
                await sess.scalars(
                    select(Finding).where(
                        Finding.review_job_id == rid, Finding.state == "candidate"
                    )
                )
            ).all()
            by_id = {str(r.id): r for r in rows}
            items = [
                dd.DedupItem(
                    str(r.id),
                    str(r.file_id),
                    r.start_line,
                    r.end_line,
                    r.category,
                    r.severity,
                    r.source_type,
                    r.source_name,
                    r.verification_status,
                    r.title,
                    float(r.self_confidence or 0),
                )
                for r in rows
            ]
            groups = dd.group_findings(items)
            for g in groups:
                primary = by_id[g.primary.id]
                for m in g.members:
                    mrow = by_id[m.id]
                    mrow.state, mrow.duplicate_of_id = "merged", primary.id
                    sess.add(
                        FindingEvidence(
                            finding_id=primary.id,
                            kind="corroboration",
                            start_line=mrow.start_line,
                            end_line=mrow.end_line,
                            content=mrow.title,
                            source_name=mrow.source_name,
                            source_type=mrow.source_type,
                            rule_id=mrow.rule_id,
                        )
                    )
                if g.tool_corroborated:
                    primary.verification_status = "verified"
            conflicts = [
                {"a": c.a.id, "b": c.b.id, "kind": c.kind} for c in dd.detect_conflicts(groups)
            ]
            for claim in state.get("fp_claims", []):
                if claim["static_finding_id"] in by_id:
                    conflicts.append(
                        {
                            "a": claim["static_finding_id"],
                            "b": None,
                            "kind": "false_positive_claim",
                            "agent": claim["agent"],
                            "reason": claim["reason"],
                        }
                    )
            await sess.commit()
        return {"conflicts": conflicts}

    async def conflict_resolution(state: ReviewState) -> dict[str, Any]:
        rid = state["review_id"]
        files = await deps.files(rid)
        ruled_against: list[str] = []
        for c in state.get("conflicts", [])[:MAX_CONFLICT_CALLS]:
            async with deps.db.session() as sess:
                a = await sess.get(Finding, uuid.UUID(c["a"]))
                b = await sess.get(Finding, uuid.UUID(c["b"])) if c.get("b") else None
                if a is None:
                    continue
                path, _, content = files[str(a.file_id)]
                lo = max(1, a.start_line - 5)
                hi = a.end_line + 5
                code = "\n".join(content.split("\n")[lo - 1 : hi])
                claim_a = (
                    f"[{a.source_name}] {a.category} {a.severity} at L{a.start_line}: {a.title}"
                )
                if b is not None:
                    claim_b = f"[{b.source_name}] {b.category} {b.severity}: {b.title}"
                else:
                    claim_b = (
                        f"[{c.get('agent')} agent] the finding above is a false positive: "
                        f"{c.get('reason', '')}"
                    )
                system, prompt = build_conflict_prompt(
                    path=path, code=code, start_line=lo, claim_a=claim_a, claim_b=claim_b
                )
                try:
                    assert deps.llm is not None
                    res = await deps.llm.generate(
                        agent="conflict_resolver",
                        model=s.model_reasoner,
                        prompt_version=CONFLICT_PROMPT_VERSION,
                        system=system,
                        prompt=prompt,
                        schema=ConflictVerdict,
                        content_sha=None,
                    )
                    verdict: ConflictVerdict = res.parsed  # type: ignore[assignment]
                    sess.add(
                        AgentRun(
                            review_job_id=a.review_job_id,
                            agent="conflict_resolver",
                            model=s.model_reasoner,
                            prompt_version=CONFLICT_PROMPT_VERSION,
                            status=res.status,
                            input_tokens=res.input_tokens,
                            output_tokens=res.output_tokens,
                            thinking_tokens=res.thinking_tokens,
                            cost_usd=res.cost_usd,
                            latency_ms=res.latency_ms,
                            attempts=res.attempts,
                        )
                    )
                except Exception as e:
                    sess.add(
                        AgentRun(
                            review_job_id=a.review_job_id,
                            agent="conflict_resolver",
                            model=s.model_reasoner,
                            status="failed",
                            prompt_version=CONFLICT_PROMPT_VERSION,
                            error=str(e)[:300],
                        )
                    )
                    # Keep both; LLM-sourced side becomes uncertain.
                    for f in (a, b):
                        if f is not None and f.source_type == "agent":
                            f.verification_status = "uncertain"
                    await sess.commit()
                    continue
                note = f"conflict ({c['kind']}): {verdict.verdict}. {verdict.reasoning[:400]}"
                if c["kind"] == "false_positive_claim":
                    # Static findings are never deleted by an LLM; at most flagged.
                    if verdict.verdict == "b_correct":
                        a.likely_false_positive = True
                    a.conflict_note = note
                else:
                    loser = {"a_correct": b, "b_correct": a}.get(verdict.verdict)
                    if verdict.verdict == "neither":
                        for f in (a, b):
                            if f is not None and f.source_type == "agent":
                                ruled_against.append(str(f.id))
                    elif loser is not None and loser.source_type == "agent":
                        ruled_against.append(str(loser.id))
                    a.severity = verdict.severity if verdict.severity in SEVERITIES else a.severity
                    a.conflict_note = note
                await sess.commit()
        return {"ruled_against_ids": ruled_against}

    async def scoring_node(state: ReviewState) -> dict[str, Any]:
        rid = _rid(state)
        ruled = set(state.get("ruled_against_ids", []))
        async with deps.db.session() as sess:
            primaries = (
                await sess.scalars(
                    select(Finding).where(
                        Finding.review_job_id == rid, Finding.state == "candidate"
                    )
                )
            ).all()
            merged = (
                await sess.scalars(
                    select(Finding).where(Finding.review_job_id == rid, Finding.state == "merged")
                )
            ).all()
            members: dict[uuid.UUID, list[Finding]] = defaultdict(list)
            for m in merged:
                if m.duplicate_of_id:
                    members[m.duplicate_of_id].append(m)
            for f in primaries:
                group = [f, *members.get(f.id, [])]
                has_tool = any(g.source_type in ("tool", "ast") for g in group)
                agents = {g.source_name for g in group if g.source_type == "agent"}
                best_match = next(
                    (
                        g.evidence_match
                        for g in group
                        if g.source_type == "agent" and g.evidence_match
                    ),
                    None,
                )
                conf = scoring.confidence(
                    scoring.ScoreInputs(
                        source_type=f.source_type,
                        source_name=f.source_name,
                        category=f.category,
                        evidence_match=f.evidence_match if f.source_type == "agent" else best_match,
                        tool_corroborated=has_tool and bool(agents),
                        agreeing_agents=max(0, len(agents) - 1),
                        self_confidence=float(f.self_confidence)
                        if f.self_confidence is not None
                        else None,
                        ruled_against=str(f.id) in ruled,
                    )
                )
                if f.likely_false_positive:
                    conf = max(0.05, round(conf - 0.2, 3))
                f.confidence = Decimal(str(conf))
                if f.verification_status == "uncertain" and f.severity in ("critical", "high"):
                    f.severity = "medium"
                f.state = "shown"
            await sess.commit()
        return {}

    async def report_generation(state: ReviewState) -> dict[str, Any]:
        rid = _rid(state)
        async with deps.db.session() as sess:
            job = await sess.get(ReviewJob, rid)
            shown = (
                await sess.scalars(
                    select(Finding).where(Finding.review_job_id == rid, Finding.state == "shown")
                )
            ).all()
            runs = (await sess.scalars(select(AgentRun).where(AgentRun.review_job_id == rid))).all()
            rejected = (
                await sess.execute(
                    select(Finding.source_name, Finding.rejection_reason, func.count())
                    .where(Finding.review_job_id == rid, Finding.state == "rejected")
                    .group_by(Finding.source_name, Finding.rejection_reason)
                )
            ).all()
            file_rows = (await sess.scalars(select(File).where(File.review_job_id == rid))).all()
            summary = build_summary(job, shown, runs, rejected, file_rows, state)
            md = render_markdown(summary, shown, {str(f.id): f.path for f in file_rows})
            await sess.execute(delete(Report).where(Report.review_job_id == rid))
            report = Report(review_job_id=rid, summary=summary, markdown=md)
            sess.add(report)
            job.total_input_tokens = sum(r.input_tokens for r in runs)
            job.total_output_tokens = sum(r.output_tokens + r.thinking_tokens for r in runs)
            job.total_cost_usd = sum((r.cost_usd for r in runs), Decimal(0))
            job.degraded = bool(state.get("degraded")) or summary["agent_failures"] > 0
            job.degraded_reason = state.get("degraded_reason") or (
                "agent_failures" if summary["agent_failures"] else None
            )
            await sess.commit()
            report_id = str(report.id)
        if summary["agent_failures"] and not state.get("degraded"):
            await deps.events.emit(str(rid), "review.degraded", {"reason": "agent_failures"})
        return {"report_id": report_id}

    return {
        "repository_parser": repository_parser,
        "static_analysis": static_analysis,
        "redact_and_chunk": redact_and_chunk,
        "orchestrator": orchestrator,
        "specialist_agent": specialist_agent,
        "finding_validation": finding_validation,
        "dedup_and_conflicts": dedup_and_conflicts,
        "conflict_resolution": conflict_resolution,
        "scoring": scoring_node,
        "report_generation": report_generation,
    }


# --------------------------------------------------------------------------- routing
def route_after_orchestrator(state: ReviewState) -> list[Send] | str:
    tasks = state.get("planned_tasks") or []
    if not tasks:
        return "finding_validation"
    total = len(state.get("chunks") or [])
    return [
        Send("specialist_agent", {"review_id": state["review_id"], "task": t, "total": total})
        for t in tasks
    ]


def make_route_after_dedup(deps: Deps):  # type: ignore[no-untyped-def]
    def route(state: ReviewState) -> str:
        if (
            state.get("conflicts")
            and deps.llm is not None
            and deps.settings.conflict_resolution_enabled
        ):
            return "conflict_resolution"
        return "scoring"

    return route


# --------------------------------------------------------------------------- report
def build_summary(
    job: ReviewJob,
    shown: list[Finding],
    runs: list[AgentRun],
    rejected: list[Any],
    files: list[File],
    state: ReviewState,
) -> dict[str, Any]:
    confirmed = [f for f in shown if f.verification_status != "uncertain"]
    counts = {sev: sum(1 for f in confirmed if f.severity == sev) for sev in SEVERITIES}
    counts["uncertain"] = sum(1 for f in shown if f.verification_status == "uncertain")
    by_cat: dict[str, int] = defaultdict(int)
    for f in confirmed:
        by_cat[top_level(f.category)] += 1
    agents: dict[str, dict[str, Any]] = {}
    for r in runs:
        a = agents.setdefault(
            r.agent,
            {
                "runs": 0,
                "ok": 0,
                "cached": 0,
                "failed": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": Decimal(0),
                "latency_ms": 0,
                "model": r.model,
                "prompt_version": r.prompt_version,
                "status": r.status,
                "error": r.error,
            },
        )
        a["runs"] += 1
        a["ok"] += r.status == "ok"
        a["cached"] += r.status == "cached"
        a["failed"] += r.status in ("failed", "invalid_output", "skipped_quota", "timeout")
        a["input_tokens"] += r.input_tokens
        a["output_tokens"] += r.output_tokens + r.thinking_tokens
        a["cost_usd"] += r.cost_usd
        a["latency_ms"] += r.latency_ms
    for a in agents.values():
        a["cost_usd"] = str(a["cost_usd"])
    llm_failures = sum(a["failed"] for k, a in agents.items() if k in AGENT_PRIORITY)
    score = max(
        0,
        100
        - 25 * counts["critical"]
        - 10 * counts["high"]
        - 3 * counts["medium"]
        - 1 * counts["low"],
    )
    return {
        "review_id": str(job.id),
        "input_kind": job.input_kind,
        "source": job.source_label,
        "generated_at": datetime.now(UTC).isoformat(),
        "counts": counts,
        "by_category": dict(by_cat),
        "health_score": score,
        "files_reviewed": sum(not f.skipped for f in files),
        "files_skipped": [{"path": f.path, "reason": f.skip_reason} for f in files if f.skipped]
        + list((job.limits_applied or {}).get("skipped", [])),
        "chunks_skipped_token_budget": state.get("skipped_chunks", 0),
        "skipped_agents": state.get("skipped_agents", []),
        "degraded": bool(state.get("degraded")) or llm_failures > 0,
        "degraded_reason": state.get("degraded_reason"),
        "agent_failures": llm_failures,
        "agents": agents,
        "rejected_llm_findings": [{"agent": r[0], "reason": r[1], "count": r[2]} for r in rejected],
        "config": job.config,
        "disclaimer": "Findings are generated automatically. 'Uncertain' items are suggestions "
        "without checkable evidence.",
    }


def render_markdown(summary: dict[str, Any], shown: list[Finding], paths: dict[str, str]) -> str:
    c = summary["counts"]
    lines = [
        f"# CodeGuardian review: {summary.get('source') or summary['review_id']}",
        "",
        f"Health score: **{summary['health_score']}/100**  ",
        f"Critical {c['critical']} · High {c['high']} · Medium {c['medium']} · Low {c['low']}"
        f" · Uncertain {c['uncertain']}",
        "",
    ]
    if summary["degraded"]:
        lines += [
            "> **LLM analysis partially skipped** "
            f"({summary.get('degraded_reason') or 'agent failures'}). Static-tool findings "
            "are complete.",
            "",
        ]
    order = {s: i for i, s in enumerate(SEVERITIES)}
    confirmed = sorted(
        (f for f in shown if f.verification_status != "uncertain"),
        key=lambda f: (order[f.severity], -(float(f.confidence or 0))),
    )
    lines.append("## Findings")
    if not confirmed:
        lines.append("No confirmed findings.")
    for f in confirmed:
        lines += [
            "",
            f"### [{f.severity.upper()}] {f.title}",
            f"`{paths.get(str(f.file_id), '?')}:{f.start_line}-{f.end_line}` · {f.category} · "
            f"{f.verification_status} · confidence {f.confidence} · source {f.source_name}",
        ]
        if f.explanation:
            lines += ["", f.explanation]
        if f.recommended_fix:
            lines += ["", f"**Fix:** {f.recommended_fix}"]
    uncertain = [f for f in shown if f.verification_status == "uncertain"]
    if uncertain:
        lines += ["", "## Suggestions (uncertain)"]
        for f in uncertain:
            lines.append(f"- `{paths.get(str(f.file_id), '?')}:{f.start_line}` {f.title}")
    lines += [
        "",
        "## Telemetry",
        "",
        "| Agent/tool | Runs | Failed | Tokens in/out | Cost USD |",
        "|---|---|---|---|---|",
    ]
    for name, a in sorted(summary["agents"].items()):
        lines.append(
            f"| {name} | {a['runs']} | {a['failed']} | {a['input_tokens']}/"
            f"{a['output_tokens']} | {a['cost_usd']} |"
        )
    return "\n".join(lines) + "\n"


async def mark_status(db: Database, review_id: str, **values: Any) -> None:
    async with db.session() as s:
        await s.execute(
            update(ReviewJob).where(ReviewJob.id == uuid.UUID(review_id)).values(**values)
        )
        await s.commit()
