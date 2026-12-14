# 01 — Project Analysis and Key Architectural Challenges

> Status: **Draft (Milestone 1)** · Last updated: 2026-12-14
> Items marked **[ASSUMPTION]** are placeholders until the owner confirms them (see `DECISIONS-NEEDED.md`).

## 1. What we are building

CodeGuardian AI is a code review agent for Python and JavaScript/TypeScript. It combines **deterministic static analysis** (AST, Tree-sitter, Ruff, Bandit, Semgrep, ESLint) with **specialist LLM agents** (Security, Bug, Quality, Performance, Testing) orchestrated by LangGraph. Its central idea is that **every LLM claim must be checked against the code before a user sees it**. The product is trustworthy findings, not more findings.

### Who uses it (Phase 1)
| User | Goal | What they need from us |
|---|---|---|
| Recruiter / interviewer | See that it works in 2 minutes | Demo mode with pre-computed reviews, no sign-up, fast page loads |
| Developer trying the live mode | Review a snippet, file, ZIP, or public repo | Clear limits, live progress, findings with evidence they can trust |
| The owner (you) | Learn, measure, explain | Evaluation harness, cost/latency telemetry, readable code, ADRs |

### Explicit non-goals for Phase 1
- No executing submitted code (ever, in any phase).
- No GitHub App, PR review, AI fixes, RAG, CLI (Phase 2).
- No languages other than Python and JS/TS.
- No user accounts beyond what the demo quota needs (see Decision E).

## 2. Key architectural challenges and how we address each

### C1. LLM hallucination: findings that look right but are wrong
**Problem.** LLMs invent line numbers, misquote code, and state opinions as facts. A reviewer that cries wolf gets ignored.
**Approach.**
- Every LLM finding must quote the exact code it refers to (`evidence.quote`) and give a line range.
- A **deterministic validator** (plain Python, no LLM) checks: file exists, lines exist, quote matches those lines after whitespace normalization, category/severity are legal values, and the finding is not a duplicate.
- Each finding gets a **verification status**: `verified` (a tool or AST check confirms it), `evidence_backed` (LLM, quote validated), `uncertain` (no hard evidence; never `critical`, shown separately).
- **Confidence is computed by us, not by the LLM** (formula in `04-langgraph-workflow.md` §6), then calibrated against the evaluation harness.

### C2. Free-tier rate limits are very tight
**Problem.** Google no longer publishes free-tier numbers in its docs, and third-party measurements (Sept 2026) report roughly **5 RPM / 20 RPD for Flash models** and **15 RPM / 500 RPD for Flash-Lite models** per project (unofficial, see `09-model-cost-strategy.md`). Five agents × N chunks can burn a day's Flash quota in one review.
**Approach.** Specialists run on Flash-Lite. The stronger model is called only for conflicts. A per-model token-bucket throttle, exponential backoff with jitter, a daily quota counter in Postgres, a result cache keyed by `(content_hash, agent, prompt_version, model)`, and **graceful degradation**: when quota is exhausted, the review finishes with static-tool findings plus a clear "LLM analysis partially skipped" banner.

### C3. Untrusted input: the reviewer is an attack surface
**Problem.** We accept arbitrary ZIPs, repo URLs, and code. Threats include ZIP bombs, zip-slip, SSRF via URLs, prompt injection inside code comments, secrets leaking to a third-party LLM, and **analyzer configs that execute code** (an `eslint.config.js` inside the repo is JavaScript).
**Approach.** Full threat model in `08-threat-model.md`. Key rules: never execute submitted code; analyzers run with **our** configs only, in subprocesses with timeouts and memory limits; archives extracted with ratio/size/count/path checks; GitHub repos fetched as tarballs via the API (no `git clone`, so no hooks or submodules); secrets redacted before any LLM call.

### C4. Long-running, multi-step jobs on a free host that sleeps
**Problem.** A medium repo review takes minutes. Render's free web service spins down after 15 minutes without HTTP or WebSocket traffic and may restart at any time ([Render docs](https://render.com/docs/free)). An in-process job can die midway.
**Approach.** LangGraph **Postgres checkpointer** (`thread_id = review_job_id`) so a review resumes from the last completed node. Progress events are persisted (`review_events` table) so the UI can reconnect and replay. A startup sweeper resumes or fails orphaned jobs. Redis/ARQ is deferred until a real need appears (Decision D).

### C5. Merging two kinds of signal (static + LLM) without double counting
**Problem.** Bandit and the Security agent will often report the same SQL injection. Agents may contradict each other ("this is fine" vs "this is a bug").
**Approach.** A deterministic **fingerprint** (file, normalized line bucket, category, normalized rule/CWE) for dedup; static findings are the anchor and **can never be deleted by an LLM**; LLM findings that overlap a static finding are merged as corroborating evidence (raising confidence). Genuine conflicts go to a small, focused conflict-resolution call on the stronger model.

### C6. Context window vs. cost vs. quality
**Problem.** Sending a whole repo to every agent is slow, expensive and hits limits; sending one function loses context.
**Approach.** Phase 1 uses **file-level chunks** with Tree-sitter-aware splitting (split at function/class boundaries, ~6–8K tokens per chunk), plus a short "file outline" (imports, symbols) for context. Cross-file context (RAG + dependency graph) is Phase 2, and we will measure its gain with the harness.

### C7. Measuring quality honestly
**Problem.** "It found lots of issues" is not evidence. Interviewers will ask "how do you know it's good?"
**Approach.** A labeled benchmark of small repos with planted issues and clean files, a fixed matching rule, and a three-way comparison (static only / LLM only / static + LLM). Reports are versioned and contain only numbers the harness produced. See `10-evaluation-plan.md`.

### C8. Live progress across Vercel ↔ Render
**Problem.** Vercel functions are not a good fit for long-lived WebSockets, and Render free instances cold start in about a minute.
**Approach.** The browser opens the WebSocket **directly to the FastAPI backend on Render**. Every event has a monotonically increasing `seq`; on reconnect the client sends `after_seq` and the server replays from `review_events`. A polling endpoint is the fallback. The UI shows a "waking up the server" state for cold starts.

### C9. Testability without spending quota
**Problem.** CI must never call Gemini, but the LLM path is the core logic.
**Approach.** An `LLMClient` interface with three implementations: `GeminiClient` (real), `FakeLLMClient` (scripted responses in tests), and `RecordingClient` (records real responses during manual eval runs into fixtures). LangGraph nodes receive the client via dependency injection.

### C10. Solo developer, limited hours
**Problem.** The full spec is roughly 240+ hours of work (see `11-roadmap.md`).
**Approach.** Walking skeleton first (Milestone 6: one agent end to end), strict phase gates, and a pre-agreed cut list.

## 3. Quality attributes (targets, not measurements)

| Attribute | Phase 1 target | How we'll measure |
|---|---|---|
| Latency: one 200-line file | p50 ≤ 30 s, p95 ≤ 60 s (warm server, quota available) | `review_jobs.started_at/completed_at`, harness latency report |
| Latency: medium repo (≤ 50 files, ≤ 5,000 LOC) | ≤ 5 min on paid quota; free tier may be slower due to throttling (reported, not hidden) | same |
| Precision of shown non-`uncertain` findings | Beat the static-only baseline's precision on the benchmark | harness |
| Cost per small review | ≤ $0.05 at paid-tier prices (estimate in doc 09) | `agent_runs.cost_usd` sum |
| Availability (demo) | Best effort; demo mode works even when Gemini quota is exhausted | manual check |
| Data retention | Uploaded code purged after 24 h by default [ASSUMPTION, configurable] | retention job + test |

These are goals to measure against. None of them has been measured yet.
