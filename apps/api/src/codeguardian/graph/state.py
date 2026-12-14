"""Graph state (doc 04 §3). Holds references and small results, never source code.

Plain TypedDicts/dicts only, so checkpoints serialize without custom types.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class ChunkRef(TypedDict):
    chunk_id: str  # f"{file_id}:{start_line}-{end_line}"
    file_id: str
    start_line: int
    end_line: int
    content_sha256: str  # of the redacted chunk text
    est_tokens: int


class AgentTask(TypedDict):
    agent: str
    chunk: ChunkRef


class AgentOutcome(TypedDict, total=False):
    agent: str
    chunk_id: str
    status: str  # ok|cached|failed|skipped_quota|invalid_output
    finding_ids: list[str]
    error: str | None


class FPClaim(TypedDict):
    static_finding_id: str
    agent: str
    agent_run_id: str
    reason: str


class ReviewState(TypedDict, total=False):
    review_id: str
    input_kind: str
    file_ids: list[str]
    chunks: list[ChunkRef]
    skipped_chunks: int
    static_finding_ids: list[str]
    planned_tasks: list[AgentTask]
    skipped_agents: list[str]
    # parallel branches append here, so these need reducers
    agent_outcomes: Annotated[list[AgentOutcome], operator.add]
    candidate_finding_ids: Annotated[list[str], operator.add]
    fp_claims: Annotated[list[FPClaim], operator.add]
    errors: Annotated[list[str], operator.add]
    validated_finding_ids: list[str]
    conflicts: list[dict[str, Any]]
    ruled_against_ids: list[str]
    degraded: bool
    degraded_reason: str | None
    report_id: str | None


class AgentTaskInput(TypedDict, total=False):
    review_id: str
    task: AgentTask
    total: int  # chunks per agent, for progress events
