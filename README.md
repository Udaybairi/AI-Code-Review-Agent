# CodeGuardian AI

A code review agent for **Python and JavaScript/TypeScript**. It combines deterministic
static analysis (Ruff, Bandit, Semgrep, ESLint, AST checks) with five specialist LLM agents
(Security, Bug, Quality, Performance, Testing) orchestrated by LangGraph. Its central idea:
**every LLM claim is checked against the code before a user sees it.** The product is
trustworthy findings, not more findings.

> Status: **Phase 1 (MVP) implemented**, built from the design documents in [`docs/`](docs/README.md).
> Open owner decisions were filled with the documents' recommended options; see
> [What was decided for you](#what-was-decided-for-you).

## How a review works

```mermaid
graph TD;
  start([start]) --> repository_parser
  repository_parser --> static_analysis["static_analysis<br/>Ruff · Bandit · Semgrep · ESLint · AST"]
  static_analysis --> redact_and_chunk
  redact_and_chunk --> orchestrator["orchestrator<br/>plan agent × chunk, check quota"]
  orchestrator -.->|"Send(agent, chunk) × N"| specialist_agent["specialist_agent<br/>security / bug / quality / performance / testing"]
  orchestrator -.->|quota exhausted or no LLM| finding_validation
  specialist_agent --> finding_validation["finding_validation<br/>deterministic, no LLM"]
  finding_validation --> dedup_and_conflicts
  dedup_and_conflicts -.->|conflicts| conflict_resolution["conflict_resolution<br/>stronger model"]
  dedup_and_conflicts -.-> scoring
  conflict_resolution --> scoring
  scoring --> report_generation --> done([end])
```
(Exported from the compiled graph with `draw_mermaid()`; see doc 04.)

1. **Ingestion** turns a paste, file, ZIP or public GitHub repo into a workspace. Archives are
   extracted defensively (zip-slip, ZIP bombs, symlinks, entry and size caps). GitHub repos
   are fetched as API tarballs, never `git clone`. **Secrets are redacted at ingestion**,
   line-preserving (`<<REDACTED_SECRET_1>>`), so no original secret is ever persisted, written
   to disk, logged or sent to a model.
2. **Static analysis** runs the four tools concurrently as sandboxed subprocesses (timeouts,
   `RLIMIT_AS`, minimal env, no shell, no network) with **our pinned configs only**. Configs
   inside the submitted code are ignored, and `# nosec` / `eslint-disable` comments are
   reported rather than honored.
3. **Specialist agents** get one Tree-sitter-aware chunk each, with line numbers inside
   randomized delimiters (prompt-injection defense), a file outline, and the static findings
   for those lines. Output is structured JSON (Gemini `response_schema`), re-validated with
   Pydantic, with one repair retry.
4. **The validator** (pure Python) checks file, line range, category and severity, and that
   the quoted evidence really exists near those lines (exact, or fuzzy ≥ 0.9 to repair
   off-by-a-few lines). Fabricated quotes are **rejected and counted** per agent and prompt
   version.
5. **Dedup** merges tool and agent findings about the same issue. Static findings anchor
   groups and **can never be deleted by an LLM**; an agent can only flag one as a likely false
   positive, and a conflict-resolution call must agree.
6. **Scoring** computes confidence with a fixed formula (source prior + evidence + corroboration
   − conflict; the model's self-rating contributes at most ±0.025).

Each finding gets a verification status: **verified** (tool/AST, or LLM corroborated by a
tool), **evidence_backed** (LLM with a validated quote) or **uncertain** (no checkable
evidence: capped at medium, shown separately as suggestions).

## Measured results

From [`eval/reports/`](eval/reports/), benchmark v1 (52 labeled issues in 5 self-written repos,
plus 2 clean repos and an injection set), strict line matching:

| Configuration | Precision | Recall | F1 | TP / FP / FN |
|---|---|---|---|---|
| Static tools only | 0.852 | 0.442 | 0.582 | 23 / 4 / 29 |
| LLM only, CodeGuardian, no-validator ablation | *not run yet: needs a Gemini key* | | | |

The static-only row is real; the LLM rows are deliberately empty until someone runs
`python -m harness run --config all --repeat 3 --provider record` with a key. No numbers in
this README come from anywhere but a report file. Most of the 29 static misses are logic,
authorization, async and React bugs the tools can't see, which is the gap the agents are
meant to close. The harness will show whether they do.

## Repository layout (ADR-0001)

```
apps/api/                FastAPI + LangGraph backend (uv, Python 3.12)
  src/codeguardian/
    api/                 routers (REST + WebSocket), middleware, problem+json, auth deps
    core/                settings, JSON logging, contextvars, errors
    db/                  SQLAlchemy 2.x async models and session
    ingestion/           paste / upload / ZIP / GitHub tarball → workspace
    security/            safe archive extraction, secret redaction, injection detector
    parsing/             Tree-sitter, outlines, chunker
    analyzers/           subprocess sandbox + Ruff/Bandit/Semgrep/ESLint adapters, AST checks
    llm/                 LLMService (cache, quota, throttle, retry), Gemini/Fake/Recording clients, prompts
    findings/            taxonomy, validator, dedup, scoring (pure functions)
    graph/               LangGraph state, nodes, builder
    services/            runner (background jobs, resume), events, retention, review creation
    demo/                demo-mode CLI + sample projects
  alembic/               migrations
  tests/                 unit + integration (FakeLLM; never calls Gemini)
apps/web/                Next.js frontend (pnpm)
packages/analyzer-configs/  our pinned Ruff / Bandit / Semgrep / ESLint configs
eval/                    benchmarks + labels, harness (matcher, metrics, runner), reports
docs/                    design documents, ADRs, PROGRESS.md
```

## Run it locally

Prerequisites: Python 3.12 + [uv](https://docs.astral.sh/uv/), Node 22 + pnpm 10, PostgreSQL 16/17.

```bash
uv sync --all-packages --extra semgrep
```

```bash
pnpm install
```

```bash
cp .env.example .env
```

```bash
cd apps/api && uv run alembic upgrade head
```

```bash
cd apps/api && uv run uvicorn codeguardian.main:app_factory --factory --reload
```

```bash
pnpm dev:web
```

Open http://localhost:3000. With `LLM_PROVIDER=none` (the default) reviews are static-only and
the UI says so. For live agents set `LLM_PROVIDER=gemini` and `GEMINI_API_KEY` in `.env`, and
first check your project's real limits in AI Studio (`RPM_LIMITS` / `RPD_LIMITS`).

Or with Docker (Postgres with pgvector, API and web):

```bash
docker compose up --build
```

### Tests

```bash
uv run pytest
```

101 tests: the validator, dedup, scoring, archive safety, redaction, chunker, adapters, the
matcher, and integration tests that drive the real graph and API against Postgres with a
scripted fake LLM. They cover agent failure, invalid JSON, quota exhaustion → degraded mode,
conflicts, crash-and-resume without duplicates, IDOR (404 not 403), zip-slip and bombs, WebSocket
ticket/origin checks, retention, and that a planted secret never reaches the model.
`CG_TEST_SEMGREP=1` also runs Semgrep in the integration tests. Set `TEST_DATABASE_URL` if your
Postgres isn't on `localhost:5432` with `postgres/postgres`.

### Evaluation

```bash
cd eval && uv run python -m harness validate
```

```bash
cd eval && uv run python -m harness run --config static_only
```

```bash
cd eval && uv run python -m harness run --config all --repeat 3 --provider record
```

`record` saves raw model responses to `eval/recordings/`; `--provider replay` re-scores them
without spending quota. See [doc 10](docs/10-evaluation-plan.md).

### Demo mode

```bash
cd apps/api && uv run python -m codeguardian.demo seed
```

```bash
cd apps/api && uv run python -m codeguardian.demo export ../web/public/demo
```

The frontend serves demo reviews from that static JSON, so they load instantly even while the
API is asleep. The committed demo data was generated **without** an LLM (static-only, labeled
as such in the UI); re-run `seed` with `LLM_PROVIDER=gemini` to include agent findings.

## Deploy (Milestone 10)

- **API → Render** (free web service, Docker): [`render.yaml`](render.yaml). Set `DATABASE_URL`,
  `GEMINI_API_KEY` and `CORS_ORIGINS` in the dashboard.
- **Database → Neon** free tier (Decision C): `postgresql+psycopg://…?sslmode=require`.
  Migrations run on container start.
- **Web → Vercel**, project root `apps/web`, env `NEXT_PUBLIC_API_URL=https://<render-app>`.

## API

REST under `/api/v1` (OpenAPI at `/docs` outside prod) and `WS /api/v1/ws/reviews/{id}`.
See [doc 06](docs/06-api.md). Errors are RFC 9457 `application/problem+json`. Frontend types are
generated from the OpenAPI schema with `pnpm gen:api`.

## What was decided for you

`docs/DECISIONS-NEEDED.md` lists decisions A–I for the owner. To build Phase 1, the
recommended option was used for each; all are cheap to revisit except where noted.

| Decision | Applied |
|---|---|
| B. Layout | Monorepo, uv + pnpm workspaces (ADR-0001) |
| C. Demo DB | Neon free (`render.yaml` expects an external `DATABASE_URL`) |
| D. Where reviews run | In-process background tasks + LangGraph Postgres checkpointer |
| E. Demo users | Anonymous session token + per-user quota + demo mode |
| F. Call granularity | One call per (agent, chunk) |
| G. Models | Specialists `gemini-3.5-flash-lite`, conflicts `gemini-3.6-flash` (env config) |
| H. Tracing | JSON logs + `agent_runs` table |
| I. Limits | 24 h retention; 5 MB / 50 files / 2,000 lines; 3 live reviews per day |
| A. Facts | Still needed: your hours, dates, budget and the v1 repo (doc 02) |

## Known limitations

- The benchmark has 52 labels; the plan's target is ≥ 60 with a 2-repo hold-out set.
- LLM configurations have not been evaluated (no API key in the build environment).
- The Docker images and the Render/Vercel deploy were written but not built or deployed here.
- Phase 2 (GitHub App, PR review, fixes, RAG, CLI) is out of scope; see [the roadmap](docs/11-roadmap.md).
- The light theme and Playwright E2E tests in CI are not done yet (roadmap cut list, Milestone 15).
