# ADR-0001: Monorepo with uv (Python) and pnpm (Node) workspaces

- Status: **Proposed, implemented provisionally** with the recommended option (2026-12-14); becomes Accepted when the owner confirms
- Date: 2026-12-14

## Context
The project has a Python backend, a Next.js frontend, shared analyzer configs, an evaluation harness and docs. One developer, one CI. The layout is expensive to change later because imports, Docker build contexts, CI paths and deployment root directories all depend on it.

## Options considered
1. **Single monorepo: `apps/api`, `apps/web`, `packages/`, `eval/`, `docs/`.** One PR can change API + UI + eval together; one CI; one place for ADRs. Render and Vercel both support a "root directory" per service. Cons: CI must use path filters to avoid running everything on every change.
2. **Two repos (backend, frontend).** Clean separation, simpler per-repo CI. Cons: cross-cutting changes need two PRs; API types drift; recruiters see two half-projects.
3. **Monorepo, flat (`backend/`, `frontend/`)** without workspace tooling. Simplest to start. Cons: no clean place for shared packages; restructure later.

## Decision (recommended)
Option 1. Python managed by **uv** (fast resolver, lockfile `uv.lock`, manages Python versions too, replaces pip + venv + pip-tools). Node managed by **pnpm** (strict, disk-efficient store, workspaces). Python 3.12.

## Consequences
- CI uses path filters (`apps/api/**`, `apps/web/**`).
- Render service root = `apps/api`; Vercel project root = `apps/web`.
- API types for the frontend generated from FastAPI's OpenAPI schema (e.g. `openapi-typescript`) rather than handwritten.
