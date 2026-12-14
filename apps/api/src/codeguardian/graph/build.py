"""Assemble the Phase 1 review graph (doc 04 §2)."""

from __future__ import annotations

import functools
import time
from datetime import UTC, datetime
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from codeguardian.core.context import node_var
from codeguardian.graph.nodes import (
    Deps,
    make_nodes,
    make_route_after_dedup,
    mark_status,
    route_after_orchestrator,
)
from codeguardian.graph.state import ReviewState

QUIET_NODES = {"specialist_agent"}  # they report through agent.progress instead


def _instrument(name: str, fn: Any, deps: Deps) -> Any:
    @functools.wraps(fn)
    async def wrapper(state: dict[str, Any]) -> dict[str, Any]:
        node_var.set(name)
        rid = state["review_id"]
        t0 = time.monotonic()
        if name not in QUIET_NODES:
            await mark_status(
                deps.db, rid, heartbeat_at=datetime.now(UTC), progress={"stage": name}
            )
            await deps.events.emit(rid, "node.started", {"node": name})
        result = await fn(state)
        if name not in QUIET_NODES:
            await deps.events.emit(
                rid,
                "node.completed",
                {"node": name, "duration_ms": int((time.monotonic() - t0) * 1000)},
            )
        else:
            await mark_status(deps.db, rid, heartbeat_at=datetime.now(UTC))
        return result

    return wrapper


def build_graph(deps: Deps, checkpointer: Any | None = None) -> Any:
    nodes = make_nodes(deps)
    g = StateGraph(ReviewState)
    for name, fn in nodes.items():
        kwargs: dict[str, Any] = {}
        if name == "specialist_agent":
            # Coarse outer safety net; HTTP retries live in LLMService (doc 04 §4).
            kwargs["retry_policy"] = RetryPolicy(max_attempts=2, initial_interval=1.0)
        g.add_node(name, _instrument(name, fn, deps), **kwargs)

    g.add_edge(START, "repository_parser")
    # Phase 2 inserts diff_analyzer for PR input here.
    g.add_edge("repository_parser", "static_analysis")
    g.add_edge("static_analysis", "redact_and_chunk")
    # Phase 2 inserts context_retrieval (pgvector) here.
    g.add_edge("redact_and_chunk", "orchestrator")
    g.add_conditional_edges(
        "orchestrator", route_after_orchestrator, ["specialist_agent", "finding_validation"]
    )
    g.add_edge("specialist_agent", "finding_validation")
    g.add_edge("finding_validation", "dedup_and_conflicts")
    g.add_conditional_edges(
        "dedup_and_conflicts", make_route_after_dedup(deps), ["conflict_resolution", "scoring"]
    )
    g.add_edge("conflict_resolution", "scoring")
    g.add_edge("scoring", "report_generation")
    # Phase 2: human_approval (interrupt) before outward actions.
    g.add_edge("report_generation", END)
    return g.compile(checkpointer=checkpointer)


def mermaid(deps: Deps) -> str:
    return build_graph(deps).get_graph().draw_mermaid()
