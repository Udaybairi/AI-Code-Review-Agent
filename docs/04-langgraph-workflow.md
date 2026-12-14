# 04 — LangGraph Workflow

> Status: **Draft (Milestone 1)**. LangGraph API names below (`StateGraph`, `Send`, `RetryPolicy`, `AsyncPostgresSaver`) match the library as I know it, but LangGraph changes quickly. Current PyPI versions (checked 2026-12-14): `langgraph 1.3.3`, `langgraph-checkpoint-postgres 3.3.0`. **Verify every import against the installed version in Milestone 6/7** with `uv pip show langgraph` and the official docs at `docs.langchain.com/oss/python/langgraph`.

## 1. Why LangGraph, and where a plain function is better

**What LangGraph gives us that a sequential chain or `asyncio.gather` doesn't:**
| Need | LangGraph feature | Hand-rolled alternative |
|---|---|---|
| Resume a review after the server restarts | Checkpointer persists state after every super-step, keyed by `thread_id` | You'd write your own state persistence + resume logic |
| Dynamic fan-out (N agents × M chunks) | `Send` API on a conditional edge | `asyncio.gather`, simple, but no per-branch checkpoints |
| Per-node retry with backoff | `RetryPolicy` on `add_node` | `tenacity` decorators, fine too |
| Conditional routing (skip LLM when quota is exhausted; skip diff step for non-PR input) | Conditional edges | `if` statements |
| Human approval before outward actions (Phase 2) | `interrupt()` + resume with `Command` | Custom state machine + DB flags |
| Visualizing and explaining the flow | `graph.get_graph().draw_mermaid()` | Hand-drawn diagrams that go stale |

**Where plain functions are simpler and better (and we will use them):**
- **Inside** nodes. Validation, dedup, scoring, redaction, and chunking are pure functions called by a node. They're unit-tested without LangGraph.
- Running the four static tools. One node calls `asyncio.gather` over four subprocesses. Making each tool a graph node adds checkpoint writes and no value.
- Retries for LLM HTTP calls live in `LLMClient` (they must also respect the shared throttle); the node-level `RetryPolicy` is a coarse outer safety net.

**Honest interview answer:** "If I didn't need checkpoint/resume and human-in-the-loop interrupts, a 150-line `asyncio` pipeline would be simpler. LangGraph earns its place for durability, dynamic fan-out with partial failure, and the Phase 2 approval step."

## 2. Graph diagram (Phase 1, with Phase 2 nodes dashed)

```mermaid
flowchart TD
    START([START]) --> parse[repository_parser]
    parse --> isPR{input is PR?}
    isPR -- yes, Phase 2 --> diff[diff_analyzer]:::p2
    isPR -- no --> static
    diff --> static[static_analysis<br/>Ruff, Bandit, Semgrep, ESLint, AST checks]
    static --> redact[redact_and_chunk]
    redact --> ctx[context_retrieval]:::p2
    ctx --> orch
    redact --> orch[orchestrator<br/>plan agent tasks, check quota]
    orch -- "Send(agent, chunk) × N" --> agent[specialist_agent<br/>security / bug / quality / performance / testing]
    orch -- quota exhausted --> validate
    agent --> validate[finding_validation]
    validate --> dedup[dedup_and_conflicts]
    dedup -- conflicts exist --> resolve[conflict_resolution<br/>stronger model]
    dedup -- none --> score
    resolve --> score[scoring]
    score --> report[report_generation]
    report --> approval{outward action?}
    approval -- no, Phase 1 --> END([END])
    approval -- yes, Phase 2 --> human[human_approval<br/>interrupt]:::p2
    human --> END
    classDef p2 stroke-dasharray: 5 5,color:#888
```

Notes:
- `specialist_agent` is **one node function** invoked many times in parallel via `Send`, each with its own small payload `{agent, chunk_id}`. That's how LangGraph does map-reduce.
- All `Send` branches must finish (succeed or fail gracefully) before `finding_validation` runs; LangGraph's super-step model gives us that barrier.

## 3. State schema

**Rule: state holds references and small results, never source code.** The checkpointer writes the state to Postgres after each super-step; putting a 5 MB repo in state would write 5 MB many times per review. File content lives in the workspace (temp dir) and `files` table; state holds `file_id`s and hashes.

```python
# graph/state.py (design sketch, finalized in Milestone 7)
from typing import Annotated, Literal, TypedDict
import operator
from pydantic import BaseModel

AgentName = Literal["security", "bug", "quality", "performance", "testing"]


class ChunkRef(BaseModel):
    chunk_id: str  # f"{file_id}:{start_line}-{end_line}"
    file_id: str
    start_line: int
    end_line: int
    content_sha256: str  # of the *redacted* chunk text
    est_tokens: int


class AgentTask(BaseModel):
    agent: AgentName
    chunk: ChunkRef


class AgentOutcome(BaseModel):
    agent: AgentName
    chunk_id: str
    status: Literal["ok", "cached", "failed", "skipped_quota", "invalid_output"]
    finding_ids: list[str] = []  # raw candidate findings persisted in DB
    error: str | None = None


class ReviewState(TypedDict, total=False):
    review_id: str
    input_kind: Literal["paste", "file", "zip", "github_repo", "pull_request"]
    file_ids: list[str]
    chunks: list[ChunkRef]
    static_finding_ids: list[str]
    planned_tasks: list[AgentTask]
    # parallel branches append here, so we need a reducer:
    agent_outcomes: Annotated[list[AgentOutcome], operator.add]
    candidate_finding_ids: Annotated[list[str], operator.add]
    validated_finding_ids: list[str]
    conflicts: list[dict]
    degraded: bool  # true if any LLM work was skipped
    errors: Annotated[list[str], operator.add]
    report_id: str | None
```

**Why reducers (`Annotated[list, operator.add]`)?** When five parallel branches each return `{"agent_outcomes": [x]}`, LangGraph needs to know how to combine the writes. Without a reducer, concurrent writes to the same key raise an `InvalidUpdateError`. With `operator.add` the lists are concatenated.

**TypedDict vs Pydantic for state:** TypedDict is lighter and is the most common in LangGraph docs; Pydantic state adds runtime validation on every node boundary. We use TypedDict for the graph state and Pydantic for everything crossing a trust boundary (LLM outputs, API payloads, DB DTOs).

## 4. Nodes

| Node | Input → Output | Type | Retry | On failure |
|---|---|---|---|---|
| `repository_parser` | review_id → file_ids, language detection, AST/Tree-sitter outlines | deterministic | none | Fail review (nothing to analyze) |
| `diff_analyzer` (P2) | PR diff → changed line ranges | deterministic | 3× (GitHub API) | Fall back to whole-file review |
| `static_analysis` | file_ids → static findings | subprocesses with timeouts | none per tool | Tool failure recorded in `agent_runs`; review continues with remaining tools |
| `redact_and_chunk` | file_ids → chunks (redacted), secret findings | deterministic | none | Fail review (unsafe to call LLM without redaction) |
| `context_retrieval` (P2) | chunks → related snippets via pgvector | DB + embeddings | 2× | Continue without context |
| `orchestrator` | chunks + quota → `Send` list | deterministic planning | none | If quota exhausted → route straight to validation with `degraded=True` |
| `specialist_agent` | `{agent, chunk}` → candidate findings | LLM (Flash-Lite) | `LLMClient` retries 429/5xx with backoff; node `RetryPolicy(max_attempts=2)` | Outcome `failed`; never raises out of the node |
| `finding_validation` | candidates → validated or rejected (with reason) | deterministic | none | — |
| `dedup_and_conflicts` | validated → merged groups + conflict list | deterministic | none | — |
| `conflict_resolution` | conflicts → resolved verdicts | LLM (stronger model), only when needed | 2× | Keep both findings, mark `uncertain` |
| `scoring` | findings → confidence, severity caps, summary scores | deterministic | none | — |
| `report_generation` | all → report JSON (+ Markdown) | deterministic template (LLM summary optional, off by default) | none | — |
| `human_approval` (P2) | drafts → approved/rejected | `interrupt()` | — | Stays paused until user acts |

### Specialist agent contract
- Input prompt contains: role + rules (versioned), the **redacted chunk with line numbers** inside randomized delimiters, a short file outline, and the static findings for that chunk (so the agent doesn't repeat them and can corroborate).
- Output: **structured JSON** constrained by a Pydantic schema passed to Gemini's structured-output mode (`response_schema`), then parsed again with Pydantic on our side. Invalid JSON → one repair retry → else outcome `invalid_output` and zero findings. Never passed through unvalidated.
- Each agent sees only its category list. E.g. the Testing agent reports "untested branch / missing edge case / untestable design"; it does not run tests.

## 5. Parallelism, throttling and partial failure
- Fan-out is bounded by a **per-model async semaphore + token bucket** inside `LLMClient`, not by LangGraph. LangGraph might start 40 branches; only `N` hit Gemini at once and the rest wait their turn.
- A branch that fails writes `AgentOutcome(status="failed")` and returns normally. **One failed agent never fails the review.** The report shows "Performance agent: 2/8 chunks failed (rate limit)".
- `degraded=True` is shown in the UI as a banner and stored on `review_jobs`.

## 6. Validation and confidence (the anti-hallucination core)

### Validator rules (deterministic, in order)
1. `file_id` exists in this review → else reject `unknown_file`.
2. `1 ≤ start_line ≤ end_line ≤ file.line_count` → else reject `bad_line_range`.
3. `evidence.quote` (normalized: strip, collapse whitespace) is a substring of the normalized lines `[start_line-2, end_line+2]` → else try a fuzzy match (≥ 0.9 similarity) to repair off-by-a-few line numbers → else **downgrade** to `uncertain` (if the LLM gave no quote) or **reject** `quote_mismatch` (if it gave a quote that doesn't exist; that's a fabrication).
4. Enum checks (category, severity). Unknown → reject.
5. Severity cap: `uncertain` findings are capped at `medium`.
6. Fingerprint `sha256(file_id, category, normalized_rule_or_cwe, line_bucket)` for dedup (next node).
Rejected findings are **kept in the DB with `rejection_reason`** (not shown to users) so we can count hallucinations per agent and prompt version. That's a great metric for the README.

### Verification status
| Status | Rule |
|---|---|
| `verified` | Produced by a deterministic tool or AST check, **or** an LLM finding merged with an overlapping tool finding of the same category |
| `evidence_backed` | LLM finding whose quote passed rule 3 |
| `uncertain` | LLM finding with no checkable evidence; capped at Medium; shown in a separate "Suggestions" section |

### Confidence formula (v1, calibrated later)
Confidence is a number in [0, 1] that **we** compute. The LLM's own self-rating is used only as a small, capped input.

```
base        = source_prior[source][category]  # starts at hand-set priors,
                                              # replaced by measured precision from the eval harness
evidence    = +0.15 if exact quote match, +0.05 if fuzzy match, 0 otherwise
corroborate = +0.20 if a static tool reports the same fingerprint
              +0.10 per additional agent agreeing (max +0.20)
self        = 0.05 * (llm_self_confidence - 0.5)   # range ±0.025, deliberately tiny
conflict    = -0.20 if conflict_resolution ruled against it
confidence  = clamp(base + evidence + corroborate + self + conflict, 0.05, 0.99)
```
Initial priors [ASSUMPTION]: Bandit/Semgrep 0.75, Ruff 0.85, ESLint 0.80, AST checks 0.90, LLM agents 0.45. After Milestone 8, `source_prior` comes from measured per-source, per-category precision, which is a simple form of **calibration**. We'll also plot a reliability diagram (predicted confidence vs actual precision in buckets) to check it.

## 7. Dedup and conflict resolution
- Group by fingerprint; also merge across adjacent line buckets when categories match and text similarity is high.
- Within a group: keep the highest-evidence finding as primary, attach others as `finding_evidence` rows (source = other tool/agent).
- **Conflict** = two findings on overlapping lines where one says issue and another explicitly says "safe/false positive", or severities differ by ≥ 2 levels. Only conflicts go to the stronger model, with a tiny prompt (the two claims + the lines). This keeps scarce Flash quota for where reasoning matters.
- **Static findings are never deleted by an LLM.** At most an LLM can attach a "likely false positive" note, which lowers display priority but doesn't hide it.

## 8. Checkpointing and resume
- `AsyncPostgresSaver` (package `langgraph-checkpoint-postgres`, uses psycopg 3) with `thread_id = review_id`. Its tables are created by the library's `setup()`, in a separate schema, **not** managed by Alembic (ADR-0003).
- On startup, a sweeper finds `review_jobs` with `status='running'` and `heartbeat_at < now() - 2 min` → resumes the graph from its last checkpoint (`graph.ainvoke(None, config)`), or marks it `failed` if the workspace temp dir is gone (Render's ephemeral disk). Persisting redacted chunk text in the DB would make resume always possible; trade-off: more storage on a 1 GB free DB. Decision in Milestone 7.
- Checkpoints are deleted with the review when retention expires.

## 9. Progress events (feeds the WebSocket)
Every node emits `node.started` / `node.completed`; agents emit `agent.progress {agent, done, total}`; the validator emits `findings.batch`. Events are inserted into `review_events(seq)` and then pushed to connected sockets.

## 10. Testing strategy for the graph
- Unit: every pure function (validator, dedup, scoring, chunker).
- Graph tests with `FakeLLMClient` scripts: happy path, one agent fails, invalid JSON, quota exhausted → degraded, conflict path, resume-after-crash (kill after `static_analysis`, resume, assert no duplicate findings).
- Never call Gemini in tests (CI has no API key set, and `GeminiClient` refuses to construct when `ENV=test`).
