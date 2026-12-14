"""Small DB helpers used by graph nodes and ingestion."""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from codeguardian.db.models import Finding, FindingEvidence
from codeguardian.findings.fingerprint import fingerprint
from codeguardian.findings.schema import RawFinding


def add_finding(
    s: AsyncSession,
    review_id: uuid.UUID,
    file_id: uuid.UUID,
    f: RawFinding,
    *,
    verification_status: str,
    agent_run_id: uuid.UUID | None = None,
    prompt_version: str | None = None,
    evidence_match: str | None = None,
) -> Finding:
    row = Finding(
        review_job_id=review_id,
        file_id=file_id,
        agent_run_id=agent_run_id,
        start_line=f.start_line,
        end_line=f.end_line,
        category=f.category,
        severity=f.severity,
        title=f.title[:300],
        explanation=f.explanation,
        why_it_matters=f.why_it_matters,
        recommended_fix=f.recommended_fix,
        suggested_code=f.suggested_code or None,
        self_confidence=f.self_confidence,
        verification_status=verification_status,
        evidence_match=evidence_match,
        source_type=f.source_type,
        source_name=f.source_name,
        rule_id=f.rule_id,
        prompt_version=prompt_version,
        state="candidate",
        fingerprint=fingerprint(str(file_id), f.category, f.start_line),
    )
    s.add(row)
    for ev in f.evidence:
        row.evidence.append(
            FindingEvidence(
                kind=ev.kind,
                start_line=ev.start_line,
                end_line=ev.end_line,
                content=ev.content,
                source_name=ev.source_name,
                source_type=ev.source_type,
                rule_id=ev.rule_id,
            )
        )
    return row


def secret_findings(path: str, hits: Iterable) -> list[RawFinding]:  # type: ignore[type-arg]
    from codeguardian.findings.schema import EvidenceItem

    out = []
    for h in hits:
        out.append(
            RawFinding(
                path=path,
                start_line=h.line,
                end_line=h.line,
                category="security.hardcoded_secret",
                severity="high",
                title=f"Hardcoded secret ({h.kind})",
                source_type="tool",
                source_name="redactor",
                rule_id="CG-SECRET",
                explanation=f"A value that looks like a {h.kind} is committed in source code. "
                "It was redacted before analysis; the value is not stored.",
                why_it_matters="Secrets in code leak through version control, logs and builds.",
                recommended_fix="Revoke and rotate the secret, then load it from the environment "
                "or a secret manager.",
                evidence=[
                    EvidenceItem(
                        "tool_output",
                        f"{h.kind} detected (value redacted)",
                        h.line,
                        h.line,
                        "redactor",
                        "tool",
                        "CG-SECRET",
                    )
                ],
            )
        )
    return out
