# 03 — System Architecture

> Status: **Draft (Milestone 1)**. Hosting choices for the database and job runner depend on Decisions C and D in `DECISIONS-NEEDED.md`; the recommended options are drawn below.

## 1. Context diagram (who talks to what)

```mermaid
flowchart LR
    U[Browser<br/>developer / recruiter]
    subgraph Vercel
      FE[Next.js frontend<br/>landing, submit, findings, report]
    end
    subgraph Render["Render (web service)"]
      API[FastAPI app<br/>REST + WebSocket]
      RUN[Review runner<br/>LangGraph graph, in-process]
      SA[Analyzer subprocesses<br/>Ruff, Bandit, Semgrep, ESLint<br/>timeouts + memory limits]
    end
    DB[(PostgreSQL<br/>app tables + LangGraph checkpoints<br/>pgvector in Phase 2)]
    GEM[Gemini API<br/>generateContent, embeddings]
    GH[GitHub API<br/>public repo tarballs<br/>Phase 2: GitHub App]

    U -->|HTTPS| FE
    U -->|REST + WSS, direct| API
    FE -->|SSR fetch for demo pages| API
    API --> RUN
    RUN --> SA
    API <--> DB
    RUN <--> DB
    RUN -->|redacted code only| GEM
    RUN -->|download tarball| GH
```

**Why the browser talks to Render directly:** long-lived WebSockets don't fit Vercel's request/response functions, so the frontend is static/SSR UI only and all job traffic goes straight to the API. CORS allows only the Vercel origin.

## 2. Container view (inside the backend)

```mermaid
flowchart TB
    subgraph api["apps/api (FastAPI)"]
      R[Routers<br/>reviews, findings, files, demo, health, ws]
      MW[Middleware<br/>request ID, JSON logging, CORS,<br/>rate limit, body size limit]
      SVC[Services<br/>ReviewService, QuotaService, RetentionService]
      ING[Ingestion<br/>paste, upload, safe ZIP, GitHub tarball]
      PAR[Parsing<br/>Python ast, Tree-sitter, chunker]
      STA[Static analysis adapters<br/>-> Finding schema]
      GR[LangGraph graph<br/>nodes + state + checkpointer]
      LLM[LLMClient<br/>Gemini / Fake / Recording<br/>throttle, retry, cache, cost]
      VAL[Validator, Dedup, Scoring<br/>pure functions]
      SEC[Secret redactor]
      EV[Event bus<br/>persist + push to WS]
      REPO[Repositories layer<br/>SQLAlchemy 2.x async]
    end
    R --> MW --> SVC
    SVC --> ING --> PAR
    SVC --> GR
    GR --> STA
    GR --> SEC --> LLM
    GR --> VAL
    GR --> EV
    SVC --> REPO
    GR --> REPO
```

### Component responsibilities
| Component | Responsibility | Notes / failure mode |
|---|---|---|
| Routers | HTTP/WS surface, input validation with Pydantic | Never contain business logic |
| Middleware | Request/review ID propagation via `contextvars`, JSON logs, CORS, rate limit | Missing ID = logs you can't correlate |
| Ingestion | Turn any input into a normalized **workspace**: temp dir + list of `SourceFile(path, language, sha256, size)` | Enforces all size/count/path limits (doc 08) |
| Parsing | `ast` for Python facts (functions, imports, calls); Tree-sitter for JS/TS (and Python chunk boundaries) | Parse errors become `Finding(category=syntax)`, not crashes |
| Static adapters | Run one tool, parse its JSON output, map to `Finding` | Each adapter has a timeout; a failed tool is recorded in `agent_runs` as `status=failed` |
| LangGraph graph | Orchestration only; nodes call services | Keeps the graph small and testable |
| LLMClient | Single place for model calls: throttle, retry, cache, token & cost accounting, structured output | The only module that imports the Gemini SDK |
| Validator/Dedup/Scoring | Deterministic, pure functions, heavily unit-tested | No I/O, no LLM |
| Secret redactor | Detect secrets, replace with stable placeholders, emit `secret` findings without echoing values | Runs **before** any LLM call |
| Event bus | `emit(review_id, type, payload)` → insert into `review_events` → push to connected WS clients | In-memory fan-out; DB is the source of truth |

## 3. Data flow for one review (Phase 1)

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant A as FastAPI
    participant D as Postgres
    participant G as LangGraph runner
    participant T as Analyzers
    participant L as Gemini

    B->>A: POST /api/v1/reviews/upload (zip)
    A->>A: validate size/type, safe extract to temp dir
    A->>D: insert review_job(status=queued), files
    A-->>B: 202 {review_id, ws_url}
    A->>G: start(review_id) as background task
    B->>A: WS connect /ws/reviews/{id}?after_seq=0
    G->>T: run Ruff/Bandit/Semgrep/ESLint (timeouts)
    G->>D: findings(source=tool), events
    A-->>B: event: static_analysis.completed
    G->>G: redact secrets, chunk files
    par five specialist agents
      G->>L: agent prompt (cache miss only)
      L-->>G: structured JSON
    end
    G->>G: validate, dedup, resolve conflicts, score
    G->>D: findings, agent_runs (tokens, cost), report
    A-->>B: event: review.completed
    G->>G: delete temp dir (finally)
```

## 4. Deployment topology

| Environment | Frontend | Backend | Database | Notes |
|---|---|---|---|---|
| Local dev | `pnpm dev` (Next.js) | `uvicorn` in WSL2 or Docker | Postgres 16/17 in Docker with pgvector image | Only the services the current milestone needs |
| Demo | Vercel Hobby | Render free web service | **Recommended: Neon free** (Decision C) | Render free Postgres expires after 30 days, so it's not suitable for a long-lived demo |
| CI | — | GitHub Actions, Postgres service container | ephemeral | No Gemini calls |

### Verified free-tier facts this design relies on
| Fact | Source (checked 2026-12-14) |
|---|---|
| Render free web services spin down after 15 min without inbound HTTP/WebSocket traffic; ~1 min to spin up; 750 instance hours/month; ephemeral filesystem; may be restarted any time | [render.com/docs/free](https://render.com/docs/free) |
| A WebSocket message on an open connection counts as traffic and keeps the instance awake | [Render: do apps sleep](https://render.com/articles/do-render-apps-sleep-or-have-cold-starts) |
| Render free Postgres: 1 GB, expires 30 days after creation, 14-day grace then deleted, no backups | [render.com/docs/free](https://render.com/docs/free) |
| Neon free: 1 GB storage/project, 100 CU-hours/project/month, scale to zero after 5 min idle, no expiry stated, 5 GB egress/project | [neon.com/docs/introduction/free-plan](https://neon.com/docs/introduction/free-plan) |
| Neon supports the pgvector extension | [neon.com/docs/extensions/pgvector](https://neon.com/docs/extensions/pgvector) |
| Vercel Hobby: 100 GB bandwidth/month; functions time out at 5 min | [Render article comparing free tiers](https://render.com/articles/platforms-with-a-real-free-tier-for-developers-in-2026) (secondary source; check vercel.com/docs/limits) |

**Unverified, check in Milestone 10:** RAM/CPU of a Render free instance (Render's docs page doesn't state it; see render.com/pricing). This matters because Semgrep can use several hundred MB on larger repos. If memory is too tight, the fallback is to disable Semgrep in the demo for inputs above a size threshold and say so in the UI.

## 5. Monorepo layout (proposed, Decision B)

```
codeguardian/
├─ apps/
│  ├─ api/                 # FastAPI + LangGraph (uv project, Python 3.12)
│  │  ├─ src/codeguardian/
│  │  │  ├─ api/           # routers, deps, ws
│  │  │  ├─ core/          # config, logging, ids, errors
│  │  │  ├─ db/            # models, session, repositories
│  │  │  ├─ ingestion/     # paste, upload, zip, github
│  │  │  ├─ parsing/       # ast, tree-sitter, chunker
│  │  │  ├─ analyzers/     # ruff, bandit, semgrep, eslint adapters
│  │  │  ├─ llm/           # client, throttle, cache, prompts/
│  │  │  ├─ graph/         # state, nodes, build_graph()
│  │  │  ├─ findings/      # schema, validator, dedup, scoring
│  │  │  └─ security/      # redaction, archive safety
│  │  ├─ alembic/
│  │  └─ tests/
│  └─ web/                 # Next.js (pnpm)
├─ packages/
│  └─ analyzer-configs/    # our pinned ESLint/Ruff/Bandit/Semgrep configs
├─ eval/
│  ├─ benchmarks/          # sample repos + labels
│  ├─ harness/             # runner, matcher, metrics
│  └─ reports/             # versioned results (committed)
├─ docs/                   # these documents, adr/, PROGRESS.md
├─ docker-compose.yml
└─ .github/workflows/
```

**Python version: 3.12.** Checked on PyPI 2026-12-14: `langgraph 1.3.3`, `langgraph-checkpoint-postgres 3.3.0`, `google-genai 3.9.0`, `tree-sitter 0.27.0` and `tree-sitter-language-pack 2.2.0` require ≥ 3.11; `semgrep 1.189.0`, `bandit 1.9.4`, `alembic 1.20.1`, `pydantic 2.14.4` require ≥ 3.10. 3.12 is mature, supported by all of them, and avoids being first on 3.13/3.14 wheels. We will pin exact versions in `uv.lock` in Milestone 2 and re-check then.

## 6. Cross-cutting concerns
- **Config:** `pydantic-settings`, all from env vars; `.env.example` committed; secrets only in platform env vars.
- **Logging:** JSON logs (`structlog` or stdlib `logging` + JSON formatter; we'll pick in Milestone 3) with `request_id`, `review_id`, `node`, `agent` fields bound via `contextvars`.
- **Tracing:** Phase 1 uses logs + `agent_runs` rows (no external service). LangSmith is optional (free developer tier, but it sends prompts, which contain code, to another third party). OpenTelemetry is the vendor-neutral option for later. Decision H.
- **Health:** `GET /healthz` (process alive) and `GET /readyz` (DB reachable, analyzers present on PATH).
