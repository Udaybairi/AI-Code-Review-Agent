# 05 — Database Schema

> Status: **Draft (Milestone 1)**. Tables marked P2/P3 are designed now so the Phase 1 schema doesn't paint us into a corner, but they're created only in their milestone. Every table is created through **Alembic** migrations from the first one (Milestone 3). The `users` design depends on Decision E (anonymous vs GitHub sign-in for the demo).

Database: PostgreSQL (16 or 17, whichever the chosen host offers) with the `pgvector` extension enabled from the first migration (cheap to enable, avoids a later migration on the managed host). LangGraph checkpoint tables live in a separate schema `langgraph` and are owned by the library.

## 1. ER diagram

```mermaid
erDiagram
    users ||--o{ review_jobs : submits
    users ||--o{ github_installations : "installs (P2)"
    github_installations ||--o{ repositories : "grants (P2)"
    repositories ||--o{ review_jobs : "reviewed in"
    review_jobs ||--o{ files : contains
    review_jobs ||--o{ findings : produces
    review_jobs ||--o{ agent_runs : records
    review_jobs ||--o{ review_events : streams
    review_jobs ||--o| reports : summarizes
    files ||--o{ findings : "located in"
    findings ||--o{ finding_evidence : "supported by"
    findings ||--o{ patches : "fixed by (P2)"
    findings ||--o{ review_comments : "drafted as (P2)"
    agent_runs ||--o{ findings : "emitted"
    users ||--o{ custom_rules : "owns (P3)"

    users {
      uuid id PK
      text kind "anonymous|github"
      bigint github_user_id UK "nullable"
      text github_login "nullable"
      text anon_key_hash UK "nullable, sha256 of session token"
      int daily_review_quota
      timestamptz created_at
    }
    repositories {
      uuid id PK
      text provider "github"
      text owner
      text name
      bigint github_repo_id UK "nullable"
      uuid installation_id FK "nullable, P2"
      bool is_private
      text default_branch
    }
    review_jobs {
      uuid id PK
      uuid user_id FK
      uuid repository_id FK "nullable"
      text input_kind "paste|file|zip|github_repo|pull_request"
      text source_ref "commit sha or PR number, nullable"
      text status "queued|running|completed|failed|cancelled"
      bool degraded
      bool is_demo
      jsonb limits_applied
      jsonb config "agents, models, prompt versions"
      int total_input_tokens
      int total_output_tokens
      numeric total_cost_usd
      timestamptz created_at
      timestamptz started_at
      timestamptz completed_at
      timestamptz heartbeat_at
      timestamptz purge_after
      text error
    }
    files {
      uuid id PK
      uuid review_job_id FK
      text path "normalized, relative"
      text language "python|javascript|typescript|other"
      char content_sha256
      int size_bytes
      int line_count
      text content_redacted "nullable, purged at retention"
      bool skipped
      text skip_reason
    }
    findings {
      uuid id PK
      uuid review_job_id FK
      uuid file_id FK
      uuid agent_run_id FK "nullable"
      int start_line
      int end_line
      text category
      text severity "critical|high|medium|low"
      text title
      text explanation
      text why_it_matters
      text recommended_fix
      text suggested_code
      numeric confidence
      text verification_status "verified|evidence_backed|uncertain"
      text source_type "tool|agent|ast"
      text source_name "bandit|semgrep|security_agent|..."
      text rule_id "B608, CWE-89, no-eval, nullable"
      text prompt_version "nullable"
      char fingerprint
      uuid duplicate_of_id FK "nullable"
      text state "candidate|shown|rejected|merged"
      text rejection_reason "nullable"
      timestamptz created_at
    }
    finding_evidence {
      uuid id PK
      uuid finding_id FK
      text kind "quote|tool_output|ast_fact|corroboration"
      int start_line
      int end_line
      text content "redacted"
      text source_name
    }
    agent_runs {
      uuid id PK
      uuid review_job_id FK
      text agent "security|bug|...|bandit|semgrep|conflict_resolver"
      text chunk_id "nullable"
      text model "nullable for tools"
      text prompt_version
      text status "ok|cached|failed|skipped_quota|invalid_output|timeout"
      int input_tokens
      int output_tokens
      int thinking_tokens
      numeric cost_usd
      int latency_ms
      int attempts
      text error
      timestamptz started_at
    }
    review_events {
      bigint id PK
      uuid review_job_id FK
      int seq
      text type
      jsonb payload
      timestamptz created_at
    }
    reports {
      uuid id PK
      uuid review_job_id "FK, UK"
      jsonb summary
      text markdown
    }
    patches {
      uuid id PK
      uuid finding_id FK
      text unified_diff
      text status "proposed|applied|reverted|rejected"
      text reanalysis_result
    }
    review_comments {
      uuid id PK
      uuid finding_id FK
      text body
      text status "draft|approved|posted|rejected"
      uuid approved_by FK
      bigint github_comment_id "nullable"
      timestamptz posted_at
    }
    github_installations {
      uuid id PK
      bigint installation_id UK
      uuid user_id FK
      text account_login
      jsonb permissions
      timestamptz suspended_at
    }
    custom_rules {
      uuid id PK
      uuid user_id FK
      text name
      text language
      text semgrep_yaml
      bool enabled
    }
```

Supporting tables (not in the diagram to keep it readable):
- **`llm_cache`**: `cache_key char(64) PK` = `sha256(content_sha256 | agent | prompt_version | model | schema_version)`, `response jsonb`, `input_tokens`, `output_tokens`, `created_at`, `last_hit_at`, `hit_count`. **Not tied to a review**, so it survives review purging. It stores model output (findings with short quotes of redacted code), not full source. TTL e.g. 30 days.
- **`quota_usage`**: `(day date, model text) PK`, `requests int`, `input_tokens bigint`. Our own counter of daily usage per model, because Google's daily quota is per project and resets at midnight Pacific ([AI Studio rate-limit docs](https://aistudio.google.com/docs/rate-limits)).

## 2. Key design choices (and why)

| Choice | Reason | Alternative considered |
|---|---|---|
| UUID primary keys (generated in app, UUIDv7 if our Python version/library supports it, else v4) | Safe to expose in URLs (not guessable sequence), mergeable | `bigserial`, smaller/faster, but leaks counts and is enumerable |
| `text` + `CHECK` constraints for enums, not native PG `ENUM` | Adding a value to a PG enum needs a migration with caveats; CHECK is easier to evolve | Native ENUM, stricter |
| `content_redacted` stored in `files` with `purge_after` | Monaco viewer needs the code; retention job nulls it later | Keep code only in temp dir: then the findings view breaks after restart |
| Rejected findings kept (`state='rejected'`) | Lets us measure hallucination rate per agent and prompt version | Drop them: loses our best quality metric |
| `review_events.seq` per review | Ordered replay for WebSocket reconnect | Redis streams: another service to run |
| Cost as `numeric(10,6)` | Exact decimal money math | `float`, rounding drift |
| `agent_runs` also records tool runs | One table answers "what ran, how long, did it fail" | Separate `tool_runs`: duplication |

## 3. Indexes (initial)

| Table | Index | Serves |
|---|---|---|
| review_jobs | `(user_id, created_at desc)` | history, per-user quota checks |
| review_jobs | `(status, heartbeat_at)` partial `WHERE status='running'` | orphan sweeper |
| review_jobs | `(purge_after)` partial `WHERE purge_after IS NOT NULL` | retention job |
| files | `(review_job_id, path)` unique | file lookup, prevent duplicates |
| findings | `(review_job_id, state, severity)` | findings list + filters |
| findings | `(review_job_id, file_id, start_line)` | Monaco highlights per file |
| findings | `(review_job_id, fingerprint)` | dedup |
| finding_evidence | `(finding_id)` | evidence panel |
| agent_runs | `(review_job_id, agent)` | per-agent telemetry |
| review_events | `(review_job_id, seq)` unique | replay `WHERE seq > ?` |
| llm_cache | PK on `cache_key`; `(last_hit_at)` | lookup, eviction |

All foreign keys get indexes (Postgres doesn't create them automatically), and child tables use `ON DELETE CASCADE` from `review_jobs` so purging a review is one `DELETE`.

## 4. Retention
- `purge_after = created_at + RETENTION_HOURS` (default 24 h [ASSUMPTION]).
- A periodic task (FastAPI lifespan background loop in Phase 1) nulls `files.content_redacted`, `finding_evidence.content`, `findings.suggested_code`, deletes `review_events` and LangGraph checkpoints for that thread, and keeps aggregate metrics (counts, tokens, cost).
- Demo reviews (`is_demo=true`) are exempt; they contain only our own sample code.

## 5. Storage budget sanity check (1 GB free DB)
Rough estimate [ASSUMPTION, to measure]: a 5,000-line repo ≈ 200 KB of text; findings + evidence + events ≈ 100–300 KB. So ~0.5 MB per medium review before purge; checkpoints could add a similar amount if state stays reference-only (doc 04 §3). With 24 h retention, 1 GB is ample for a demo. We'll measure real sizes in Milestone 7 with `pg_total_relation_size`.
