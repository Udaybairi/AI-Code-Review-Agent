# PROGRESS

_Last updated: 2026-12-14_

## Current status
- **Phase:** 1 (MVP)
- **Milestones 1–9:** implemented in one pass from the design documents, using the
  **recommended option for every open decision** (see `DECISIONS-NEEDED.md` → "Applied").
- **Milestone 10:** deploy files written (`render.yaml`, Dockerfiles, compose); not deployed.
- **Blocked on the owner:** Decision A facts, a Gemini API key for LLM evaluation, and the
  v1 repository for doc 02.

## Milestone checklist
- [x] 1 Docs (decisions applied provisionally)
- [x] 2 Monorepo (uv + pnpm workspaces), pre-commit, CI (api / web / secrets workflows)
- [x] 3 FastAPI foundation, settings, JSON logs + contextvars, SQLAlchemy 2 async, Alembic, health
- [x] 4 Ingestion: paste, upload, safe ZIP, GitHub tarball, Python AST, Tree-sitter, chunker
- [x] 5 Static analysis: Ruff, Bandit, Semgrep, ESLint adapters + AST checks → `Finding`
- [x] 6 LLM layer: Gemini/Fake/Recording clients, structured output, throttle, retry, cache, cost
- [x] 7 LangGraph graph: Send fan-out, validation, dedup, conflicts, scoring, checkpoint + resume, WebSocket
- [x] 8 Evaluation harness + benchmark v1 (52 labels) + static baseline report
- [x] 9 Frontend: submit, live progress, Monaco (bundled), findings, report, telemetry, demo pages
- [ ] 10 Deploy (Render + Neon + Vercel), v0.1.0 release
- [ ] LLM evaluation runs (needs `GEMINI_API_KEY`): `python -m harness run --config all --repeat 3 --provider record`

## Measured so far
- Static-only baseline, benchmark v1: P 0.852 · R 0.442 · F1 0.582 (23 TP / 4 FP / 29 FN).
- Test suite: 101 tests (unit + integration on Postgres with a scripted fake LLM).

## Things found while building (worth knowing)
- Semgrep 1.189 hard-pins `mcp==1.29.0` and `wcmatch~=8.3`, both with advisories; overridden in
  `pyproject.toml` (`[tool.uv] override-dependencies`) and verified to scan identically.
- `semgrep --version` makes a network version check unless `SEMGREP_ENABLE_VERSION_CHECK=0`;
  every Semgrep call now sets it (no analyzer network access, doc 08 §3.1).
- Semgrep's engine needs ~4 GB of *address space* under `RLIMIT_AS` (`SEMGREP_MEMORY_MB`), even
  for tiny inputs; that is virtual memory, not RSS. Re-check against Render's instance size.
- Monaco is bundled instead of loaded from jsDelivr: the code view then works on networks that
  block the CDN, and the CSP has no third-party script origin.
- Ruff's `ASYNC2xx` rules are blocking calls → `performance.blocking_call`, not `bug.async`.

## Key facts to re-verify later
- Gemini free-tier limits for your project: AI Studio → rate limits; set `RPM_LIMITS` / `RPD_LIMITS`.
- `gemini-3.6-flash` / `gemini-3.8-flash` prices double on 2027-01-01 (encoded in `llm/pricing.py`).
- Render free instance RAM/CPU (Semgrep sizing above).

## Hours log
| Milestone | Estimated | Actual |
|---|---|---|
| 1 | 6–8 | |

## Next step
1. Answer Decision A and confirm (or change) the applied decisions B–I.
2. Add `GEMINI_API_KEY`, check AI Studio limits, run the LLM evaluation, commit the report.
3. Deploy (Milestone 10), then tag v0.1.0.
