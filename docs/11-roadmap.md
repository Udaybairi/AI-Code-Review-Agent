# 11 — Realistic Roadmap

> Status: **Draft (Milestone 1)**. Your weekly hours and target dates are still placeholders (Decision A). Estimates include learning time for someone at your level, and a **1.3× buffer** for debugging and rework. Track actual hours per milestone in `PROGRESS.md`; after Milestone 4 we'll recalibrate using your real pace.

## 1. Hours per milestone

| # | Milestone | Est. hours | Heavy learning areas |
|---|---|---|---|
| 1 | Requirements, architecture, threat model (docs) | 6–8 | Threat modeling, ADRs |
| 2 | WSL2, monorepo, Git/GitHub, pre-commit, CI skeleton | 8–10 | WSL2, uv/pnpm workspaces, GitHub Actions |
| 3 | FastAPI foundation, config, logging, Postgres, SQLAlchemy, Alembic, health | 10–12 | async SQLAlchemy 2.x, Alembic, contextvars |
| 4 | Ingestion + parsing (paste, upload, safe ZIP, GitHub tarball, AST, Tree-sitter) | 14–18 | Archive security, Tree-sitter queries |
| 5 | Static analysis layer + `Finding` normalization | 12–14 | Subprocess limits, tool JSON formats |
| 6 | Walking skeleton: Security agent end to end | 12–16 | google-genai SDK, structured output, throttling, caching, mocks |
| 7 | LangGraph orchestration, validation, dedup, scoring, checkpointing, WebSocket | 20–26 | LangGraph Send/reducers/checkpointer, WebSockets, async |
| 8 | Evaluation harness + benchmark repos + first comparison | 14–18 | Evaluation methodology, labeling |
| 9 | Minimal frontend (submit, live progress, Monaco, report) | 16–20 | Monaco, WS client, design polish |
| 10 | Docker Compose, deploy, demo mode, README, v0.1.0 | 10–14 | Render/Vercel/Neon, release process |
| | **Phase 1 total** | **≈ 122–156 h** | |
| 11 | GitHub App, PR diff review, comment drafts, history | 22–28 | GitHub Apps, OAuth, webhooks |
| 12 | AI fixes: patches, diff preview, apply, re-analysis, rollback | 18–22 | Patch generation & validation |
| 13 | RAG (pgvector), cross-file deps, Architecture Agent, CLI, re-eval | 22–28 | Embeddings, retrieval eval |
| | **Phase 2 total** | **≈ 62–78 h** | |
| 14 | Analytics, scoring, custom rules, more languages | 20–26 | |
| 15 | Hardening, E2E, final docs, v1.0.0, portfolio | 18–24 | |
| | **Phase 3 total** | **≈ 38–50 h** | |
| | **Grand total** | **≈ 222–284 h** | |

## 2. Calendar view for different weekly budgets

| Weekly hours | Phase 1 (MVP v0.1.0) | + Phase 2 | + Phase 3 (v1.0.0) |
|---|---|---|---|
| 6 h/week | 20–26 weeks | +10–13 weeks | +6–8 weeks |
| 10 h/week | 12–16 weeks | +6–8 weeks | +4–5 weeks |
| 15 h/week | 8–10 weeks | +4–5 weeks | +3 weeks |
| 20 h/week | 6–8 weeks | +3–4 weeks | +2–3 weeks |

**Fill in:** your hours = `[X]`, MVP date = `[DATE]`, v1.0 date = `[DATE]`. Once you give them, I'll mark whether the dates are realistic and, if not, which cuts below make them so. Plan around exams and internship deadlines: weeks with 0 hours are normal; put them in the calendar now.

## 3. Cut list (in order — cut from the top first if you fall behind)

**Phase 1 cuts (MVP must still be "complete, deployed, released"):**
1. Light theme (ship dark only).
2. Testing agent (keep 4 agents; it's the least precise and hardest to evaluate).
3. Performance agent merged into Quality agent (one prompt, two categories).
4. LangGraph checkpoint **resume** (keep the checkpointer wired; skip the sweeper/resume logic; failed jobs just fail).
5. Public GitHub repo URL input (keep paste, file, ZIP).
6. Conflict-resolution LLM call (keep deterministic dedup; conflicting findings both shown as `uncertain`).
7. Monaco inline highlights → plain syntax-highlighted code with line anchors.

**Never cut (these are the resume story):** the validator + verification statuses, the evaluation harness with the 3-way comparison, input-safety defenses, secret redaction, mocked-LLM tests in CI, the deployed demo mode.

**Phase 2/3 cuts:** analytics dashboard → additional languages → custom rules UI (keep YAML rules) → CLI → Architecture Agent.

## 4. Checkpoints
- **After Milestone 4:** compare actual vs estimated hours. If > 1.5× over, apply Phase 1 cuts 1–3 immediately.
- **After Milestone 6 (walking skeleton):** this is the first demo-able artifact. Push a short screen recording to the README as "work in progress".
- **After Milestone 8:** if CodeGuardian does **not** beat the static baseline on precision or recall, that's a real result: we investigate before building the frontend, and we say so honestly in the README.
