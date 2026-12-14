# ADR-0002: LangGraph for review orchestration, plain functions inside nodes

- Status: **Accepted** (required by the project brief; scope of use decided here)
- Date: 2026-12-14

## Context
A review is a multi-step pipeline with dynamic fan-out (agents × chunks), partial-failure tolerance, long runtimes on a host that can restart, and (Phase 2) a human-approval pause.

## Options considered
1. **Plain `asyncio` pipeline.** Simplest and fastest to write and test. No durable resume, no built-in interrupt; we'd hand-roll persistence.
2. **LangGraph `StateGraph`.** Checkpointing (Postgres), `Send` fan-out with reducers, per-node `RetryPolicy`, `interrupt()` for human approval, Mermaid export. Cost: framework learning curve, API churn, checkpoint write overhead.
3. **Task queue workflow (Celery chords / ARQ jobs).** Durable, but needs Redis, and Celery isn't officially supported on Windows; it's heavy for 8 GB RAM.

## Decision
LangGraph for orchestration **only**. Validation, dedup, scoring, redaction, chunking and analyzer execution are plain, pure(ish) functions called from nodes and unit-tested without LangGraph. LLM retries live in `LLMClient`; node `RetryPolicy` is a coarse outer net. Graph state holds references, not source code.

## Consequences
- Pin `langgraph` and `langgraph-checkpoint-postgres` exactly; verify APIs against the installed version (1.3.3 / 3.3.0 on PyPI as of 2026-12-14).
- Checkpoint tables are owned by the library (separate schema), excluded from Alembic autogenerate.
- Revisit if checkpoint overhead dominates latency or if the graph stays linear (then a plain pipeline would be the honest choice).
