# ADR-0003: PostgreSQL (+ pgvector) as the only datastore; no Redis in Phase 1

- Status: **Proposed, implemented provisionally** with the recommended option (2026-12-14); becomes Accepted when the owner confirms
- Date: 2026-12-14

## Context
We need relational data (reviews, findings), LangGraph checkpoints, an LLM result cache, progress-event replay, quota counters, and (Phase 2) vector search. Dev machine: 8 GB RAM. Demo budget: free tiers.

## Options considered
1. **Postgres for everything** (pgvector for embeddings, tables for cache/events/quota, in-process background tasks). One service to run, back up and reason about.
2. **Postgres + Redis** (cache, pub/sub, ARQ queue). Faster cache/pub-sub, durable job queue across processes. Another service, more RAM locally, another free-tier limit in the demo.
3. **Postgres + a dedicated vector DB** (Qdrant/Chroma). Better vector features at scale, irrelevant at our size.

## Decision
Option 1 for Phase 1. Redis is added **only** when a concrete need appears, e.g. a separate worker process (then ARQ + Redis), or multiple API instances needing shared pub/sub for WebSocket fan-out. Enable the `vector` extension in the first migration.

## Consequences
- Background reviews run in-process with a concurrency limit; a restart loses in-flight work except what the checkpointer saved (mitigated by the resume sweeper).
- LLM cache lookups are a DB round trip (~ms), negligible next to LLM latency.
- Single API instance only, until Redis or Postgres `LISTEN/NOTIFY` is introduced for cross-instance events.
