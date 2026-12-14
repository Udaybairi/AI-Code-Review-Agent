# 07 — GitHub Integration Design

> Status: **Draft (Milestone 1). Built in Milestone 11 (Phase 2).** Phase 1 only downloads **public** repositories, unauthenticated or with a server-side read-only token for rate-limit headroom.

## 1. Phase 1: public repo ingestion (no app, no user auth)
- Accept only URLs matching `^https://github\.com/[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}/?$` (plus optional `ref`). Anything else → 400. This blocks SSRF (no arbitrary hosts, ports, or `file://`).
- Call `GET /repos/{owner}/{repo}` first: reject if `private`, or if `size` (KB) exceeds our limit, **before** downloading anything.
- Download the **tarball** via the REST API (`GET /repos/{owner}/{repo}/tarball/{ref}`), stream it to disk with a byte cap, and extract with the same safe-archive code as ZIP uploads (doc 08).
- **Why a tarball and not `git clone`?** No git binary attack surface (hooks, `core.fsmonitor`, submodule URL tricks, LFS smudge filters), smaller downloads (no history), one code path shared with ZIP extraction.

## 2. GitHub App vs OAuth App

| Criterion | GitHub App | OAuth App |
|---|---|---|
| Permission granularity | Fine-grained per permission (e.g. Pull requests: write, Contents: read) | Coarse scopes; `repo` grants read/write to **all** private repos |
| Repository selection | The installer picks "all" or **selected repositories** | No per-repo selection; the token sees everything the user can |
| Token lifetime | Installation tokens expire after **1 hour** and can be narrowed to specific repos and permissions ([GitHub docs](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app)) | User tokens are long-lived unless revoked |
| Who posts the review | The app (`codeguardian[bot]`), clearly an automated tool | The user. AI-written comments would appear as if you typed them |
| Works when user is offline | Yes (installation token), e.g. webhook-triggered draft generation | Only with a stored user token |
| Webhooks | Built-in, configured once for the app | Must create repo webhooks per repo |
| Rate limits | Scale with installation | Per user |
| Complexity | Higher: JWT signing with a private key, installation token exchange | Simpler OAuth flow |

**Recommendation: GitHub App** (ADR-0005). The deciding reasons are least privilege, short-lived tokens, and that comments are attributed to a bot instead of impersonating you. GitHub Apps also support **user-to-server** OAuth, so the same app handles "Sign in with GitHub" without a separate OAuth App.

## 3. Permissions (least privilege)

| Permission | Level | Why |
|---|---|---|
| Metadata | Read | Mandatory for all apps |
| Contents | Read | Fetch files at the PR head commit |
| Pull requests | Read & write | Read PR + diff; **write only to create a review**, and only after you approve in the UI |
| Checks | none in Phase 2 (maybe Write in Phase 3) | Not needed yet |
| Contents: write | **Never requested** | We never push. Fixes are shown as suggestions in comments or applied only to a server-side working copy |

Webhook events: `pull_request` (opened, synchronize, reopened), `installation`, `installation_repositories`.

## 4. Flows

### 4.1 Installation and sign-in
```mermaid
sequenceDiagram
    participant U as You
    participant FE as Frontend
    participant API as Backend
    participant GH as GitHub
    U->>FE: Click "Connect GitHub"
    FE->>API: GET /auth/github/login
    API->>API: create state (random, stored server-side, 10 min TTL) + PKCE verifier
    API-->>U: 302 to github.com/login/oauth/authorize?state=...&code_challenge=...
    U->>GH: approve
    GH-->>API: GET /auth/github/callback?code&state
    API->>API: verify state matches the session (CSRF), single use
    API->>GH: exchange code (+ PKCE verifier) for user token
    API->>API: encrypt token at rest, create session cookie (HttpOnly, Secure, SameSite=Lax)
    U->>GH: Install app on selected repos
    GH-->>API: webhook installation.created (HMAC verified)
```

### 4.2 PR review with human approval
```mermaid
sequenceDiagram
    participant GH as GitHub
    participant API as Backend
    participant G as LangGraph
    participant U as You (UI)
    GH->>API: webhook pull_request.synchronize
    API->>API: verify X-Hub-Signature-256 (HMAC-SHA256, constant-time compare)
    API->>API: dedupe by X-GitHub-Delivery, store event, return 202 fast
    Note over API: Demo setting: record only, don't auto-run (quota)
    U->>API: POST /reviews/pull-request {repo, pr}
    API->>API: app JWT (RS256, short exp) -> installation token (1 h, this repo only)
    API->>GH: GET PR, diff, files at head SHA
    API->>G: run graph with diff_analyzer
    G->>G: ... findings ... report
    G->>API: interrupt() at human_approval with draft comments
    U->>API: approve/edit/reject each draft
    U->>API: POST /reviews/{id}/comments/publish
    API->>GH: POST /repos/{o}/{r}/pulls/{n}/reviews (event=COMMENT)
```

Key rules:
- **Nothing is posted, pushed, merged or changed on GitHub without an explicit click in the UI.** The publish endpoint posts only `approved` drafts and records who approved them.
- Reviews are posted with `event=COMMENT`, never `APPROVE` or `REQUEST_CHANGES`.
- Comments anchor to the **head SHA**; if the PR has moved on since the review, we warn and re-run the diff before posting.

## 5. Secrets handling
| Secret | Storage | Notes |
|---|---|---|
| App private key (PEM) | Platform env var (Render secret) | Never in repo; GitHub recommends a key vault; env var is the pragmatic choice for a solo demo, and that's an accepted, documented risk |
| Webhook secret | Platform env var | Random 32+ bytes |
| User access/refresh tokens | DB, encrypted with AES-GCM (`cryptography` Fernet or AESGCM) using a key from env | Refresh tokens stored separately from access tokens, as GitHub recommends ([best practices](https://docs.github.com/en/apps/creating-github-apps/about-creating-github-apps/best-practices-for-creating-a-github-app)) |
| Installation tokens | **Not stored**; minted on demand, cached in memory < 1 h | Short-lived by design |

## 6. Known constraint: webhooks + a sleeping free server
Render free instances take about a minute to wake up ([Render docs](https://render.com/docs/free)). GitHub expects a fast webhook response (its webhook best-practices guidance says to respond with a 2XX within 10 seconds; verify in Milestone 11). A cold instance will miss deliveries. Mitigations: (1) Phase 2 is user-triggered (button), so a missed webhook only loses a "new commits" notification; (2) GitHub lets you redeliver failed deliveries; (3) a paid always-on instance if the demo needs automatic PR reviews.

## 7. Testing
- Mock GitHub with `respx` (for `httpx`) using recorded JSON fixtures.
- Tests: bad signature → 401; replayed delivery ID → ignored; token scoped to one repo; publish refuses unapproved drafts; publish refuses when head SHA changed.
