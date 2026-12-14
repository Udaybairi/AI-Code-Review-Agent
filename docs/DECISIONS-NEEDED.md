# Decisions Needed to Finalize Milestone 1

> **Applied (provisional), 2026-12-14:** to build Phase 1, the **recommended** option was used
> for B–I (B1 monorepo, C2 Neon, D1 in-process + checkpointer, E1 anonymous sessions, F1 one
> call per (agent, chunk), G as proposed, H1 logs + `agent_runs`, I defaults). Each is a config
> or small code change to revisit except B and E. **A is still open.** Confirm or change below.

Answer in any format, e.g. "A: ...; B: 1; C: 2; ...". Each choice updates the docs and turns the matching ADR from Proposed to Accepted.

## A. Fill in the placeholders (no options; I just need the facts)
1. Your weaker areas to teach thoroughly (e.g. Tree-sitter, WebSockets, OAuth/GitHub Apps, evaluation methodology, async Python, security hardening).
2. Hours per week you can realistically commit (think of an average week, including exam weeks).
3. Target MVP (v0.1.0) date and v1.0.0 date.
4. v1 repo link and its 3–5 main weaknesses as you see them.
5. Monthly budget for the public demo's LLM usage ($0 is a valid answer: demo mode only, live mode on free tier).

## B. Repository layout (expensive to undo) → ADR-0001
| Option | Trade-offs |
|---|---|
| **1. Monorepo with workspaces (`apps/api`, `apps/web`, `packages/`, `eval/`, `docs/`), uv + pnpm** (recommended) | One PR spans API+UI+eval; one CI with path filters; clear place for shared configs. Slightly more setup |
| 2. Two repos (backend, frontend) | Simple per-repo CI; but cross-cutting changes need two PRs and the project looks split on GitHub |
| 3. Flat monorepo (`backend/`, `frontend/`) | Quickest start; no home for shared packages; likely restructure later |

## C. Demo database host → ADR-0003
| Option | Trade-offs |
|---|---|
| 1. Render free Postgres | Same platform as the API (private networking). **Expires 30 days after creation, deleted after a 14-day grace period, no backups** ([Render](https://render.com/docs/free)). You'd recreate it monthly |
| **2. Neon free** (recommended) | No expiry stated, 1 GB/project, 100 CU-hours/month, scale to zero after 5 min (cold start on first query), pgvector supported ([Neon](https://neon.com/docs/introduction/free-plan)). Second vendor to manage |
| 3. Paid Render Postgres | Always on, backups; costs money every month |

## D. Where reviews run → ADR-0003
| Option | Trade-offs |
|---|---|
| **1. In-process background tasks in the FastAPI app + LangGraph checkpointer** (recommended for Phase 1) | No Redis; least RAM locally; one free Render service. Reviews share CPU with the API; restart loses in-flight work beyond the last checkpoint |
| 2. ARQ worker + Redis from the start | Durable queue, isolates heavy work. Needs Redis locally (WSL2/Docker) and a second paid-or-free service in the demo; more moving parts |

## E. Who can use the live demo (affects `users` table and auth, expensive to undo)
| Option | Trade-offs |
|---|---|
| **1. Anonymous session token + per-IP/session quota + demo mode** (recommended) | Zero friction for recruiters; abuse limited by quotas and global spend cap. Weaker abuse control |
| 2. "Sign in with GitHub" required for live mode from Phase 1 | Strong per-user quotas; pulls Milestone 11 OAuth work forward (~6–8 h) and adds friction |
| 3. Live mode off in the public demo; demo mode only (live mode local) | Zero cost and abuse risk; weaker "it really works" story |

## F. LLM call granularity (affects cost, quota and eval)
| Option | Trade-offs |
|---|---|
| **1. One call per (agent, chunk)** (recommended) | Focused prompts → likely better precision; per-agent cache, telemetry and failure isolation; 5× more requests |
| 2. One combined call per chunk returning all 5 categories | ~5× fewer requests (fits free tier much better); longer prompt, categories compete for attention, harder to attribute quality per agent |
I'd keep option 1 as the design and add option 2 as an eval configuration, so the README can show measured data on the trade-off.

## G. Model choices → ADR-0004
Confirm: specialists on `gemini-3.5-flash-lite`, conflict resolution on `gemini-3.6-flash`, embeddings (Phase 2) on `gemini-embedding-001`. Alternative: everything on `gemini-3.5-flash-lite` (simplest, no scarce Flash quota at all) and use Flash only in eval as a comparison.

## H. Tracing for Phase 1
| Option | Trade-offs |
|---|---|
| **1. JSON logs + `agent_runs` table only** (recommended) | No extra vendor, no extra place your code is sent; you build the telemetry yourself (good interview material) |
| 2. LangSmith | Great LangGraph trace UI with little effort; sends prompts (which contain user code) to another third party; vendor lock-in |
| 3. OpenTelemetry (+ a free backend like Grafana Cloud or Jaeger locally) | Vendor-neutral, industry standard; most setup work |

## I. Retention and limits
Confirm defaults: code retained **24 h**; demo limits 5 MB upload, 50 files, 2,000 lines/file, 3 live reviews per user per day (doc 09 §4).
