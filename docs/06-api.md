# 06 — REST and WebSocket API

> Status: **Draft (Milestone 1)**. Base path `/api/v1`. JSON everywhere except uploads (multipart). Errors use RFC 9457 `application/problem+json`. Auth for Phase 1 depends on Decision E; the recommended option (anonymous session token) is shown.

## 1. Conventions
- **Auth (Phase 1, recommended):** `POST /api/v1/sessions` returns a random session token (stored hashed in `users.anon_key_hash`). The client sends `Authorization: Bearer <token>`. Every review/finding/file endpoint checks `review.user_id == current_user.id` → otherwise **404** (not 403, so we don't reveal that the ID exists). Demo endpoints are public.
- **IDs:** UUIDs in paths.
- **Pagination:** cursor-based: `?limit=50&cursor=<opaque>` → `{items, next_cursor}`.
- **Rate limits:** per IP and per user; `429` with `Retry-After`. Live-mode quota (e.g. N reviews/day per user) returns `429` with `type: /problems/quota-exceeded`.
- **Request ID:** server sets `X-Request-ID` on every response; logs carry it.

### Error shape
```json
{
  "type": "https://codeguardian.dev/problems/input-too-large",
  "title": "Input too large",
  "status": 413,
  "detail": "ZIP expands to 62 MB; the limit is 50 MB.",
  "instance": "/api/v1/reviews/upload",
  "request_id": "01JF..."
}
```
(The `type` URI is just an identifier; the domain is a placeholder.)

## 2. Phase 1 REST endpoints

| Method | Path | Purpose | Request | Success response |
|---|---|---|---|---|
| GET | `/healthz` | Liveness | — | `200 {"status":"ok"}` |
| GET | `/readyz` | Readiness: DB + analyzers available | — | `200 {"db":"ok","analyzers":{"ruff":"0.x",...}}` or `503` |
| GET | `/api/v1/meta/limits` | Limits & privacy notice for the UI | — | `{max_files, max_file_lines, max_zip_mb, max_tokens_per_review, retention_hours, llm_provider_notice}` |
| POST | `/api/v1/sessions` | Create anonymous session | — | `201 {"token","expires_at"}` |
| POST | `/api/v1/reviews/paste` | Review pasted code | `{"filename":"app.py","language":"python"?,"content":"..."}` | `202 ReviewCreated` |
| POST | `/api/v1/reviews/upload` | Review a single file or a ZIP | multipart `file` | `202 ReviewCreated` |
| POST | `/api/v1/reviews/github` | Review a public GitHub repo | `{"url":"https://github.com/owner/repo","ref":"main"?}` | `202 ReviewCreated` |
| GET | `/api/v1/reviews` | My recent reviews | `?limit&cursor` | `{items:[ReviewSummary], next_cursor}` |
| GET | `/api/v1/reviews/{id}` | Status + summary | — | `ReviewDetail` |
| POST | `/api/v1/reviews/{id}/cancel` | Cancel a running review | — | `202` |
| DELETE | `/api/v1/reviews/{id}` | Delete review and its code now | — | `204` |
| GET | `/api/v1/reviews/{id}/files` | File tree | — | `[{id,path,language,line_count,skipped,skip_reason,finding_counts}]` |
| GET | `/api/v1/reviews/{id}/files/{file_id}` | Redacted content for Monaco | — | `{path,language,content}` or `410 Gone` after purge |
| GET | `/api/v1/reviews/{id}/findings` | Filterable findings | `?severity=high,critical&category=&status=verified&file_id=&include_uncertain=false&limit&cursor` | `{items:[Finding], next_cursor, counts}` |
| GET | `/api/v1/reviews/{id}/findings/{finding_id}` | One finding + evidence | — | `Finding` with `evidence[]` |
| GET | `/api/v1/reviews/{id}/report` | Full report | `?format=json\|md` | `Report` or `text/markdown` |
| GET | `/api/v1/reviews/{id}/telemetry` | Per-agent tokens/latency/cost | — | `[{agent,model,status,input_tokens,output_tokens,cost_usd,latency_ms}]` |
| GET | `/api/v1/reviews/{id}/events` | Polling fallback for progress | `?after_seq=0` | `{events:[Event], last_seq, status}` |
| GET | `/api/v1/demo/reviews` | Pre-computed demo reviews | — | `[ReviewSummary]` |
| GET | `/api/v1/demo/reviews/{slug}` | One demo review (same shapes as above, read-only) | — | `ReviewDetail` |

### Core shapes
```jsonc
// ReviewCreated
{ "review_id": "uuid", "status": "queued",
  "ws_url": "/api/v1/ws/reviews/uuid", "limits_applied": {"files_skipped": 0} }

// Finding
{ "id": "uuid", "file_id": "uuid", "path": "app/db.py",
  "start_line": 42, "end_line": 44,
  "category": "security.injection", "severity": "high",
  "title": "SQL built with f-string",
  "explanation": "...", "why_it_matters": "...", "recommended_fix": "...",
  "suggested_code": "cursor.execute(\"SELECT ... WHERE id = %s\", (user_id,))",
  "confidence": 0.91, "verification_status": "verified",
  "sources": [{"type":"tool","name":"bandit","rule_id":"B608"},
              {"type":"agent","name":"security","prompt_version":"security@1.2.0"}],
  "evidence": [{"kind":"quote","start_line":43,"end_line":43,"content":"q = f\"SELECT * FROM users WHERE id={user_id}\""}] }

// ReviewDetail
{ "id":"uuid","status":"running","input_kind":"zip","degraded":false,
  "progress":{"stage":"agents","agents":{"security":{"done":3,"total":8}}},
  "counts":{"critical":0,"high":2,"medium":5,"low":9,"uncertain":4},
  "created_at":"...","completed_at":null,"total_cost_usd":"0.0123" }
```

## 3. WebSocket

`WS /api/v1/ws/reviews/{id}?after_seq=<n>`

**Auth:** browsers can't set an `Authorization` header on WebSocket connections. Options: (a) a short-lived **ticket**: `POST /api/v1/reviews/{id}/ws-ticket` → `{ticket}` valid 60 s, single use, passed as `?ticket=`; (b) cookie auth. **Recommended: (a)**, because tokens in long-lived query strings end up in logs, while a 60-second single-use ticket is harmless if logged. Also validate the `Origin` header against the allowed frontend origin (WebSockets are not covered by CORS).

**Server → client messages** (all have `seq`, `type`, `ts`):
| type | payload |
|---|---|
| `review.status` | `{status}` |
| `node.started` / `node.completed` | `{node, duration_ms?}` |
| `static.tool_completed` | `{tool, findings, status}` |
| `agent.progress` | `{agent, done, total, failed}` |
| `findings.batch` | `{finding_ids:[...], counts}` (client fetches details via REST) |
| `review.degraded` | `{reason: "quota_exhausted" \| "agent_failures"}` |
| `review.completed` / `review.failed` | `{report_url}` / `{error}` |
| `ping` | `{}` every 20 s (keeps proxies and Render's idle timer happy) |

**Client → server:** `{"type":"pong"}` only. The socket is read-only for the client; actions go through REST.

**Reconnect:** client remembers the last `seq` and reconnects with `after_seq`; server replays from `review_events` and then streams live.

## 4. Phase 2 endpoints (sketch only)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/auth/github/login` | Start GitHub App user authorization (state + PKCE) |
| GET | `/api/v1/auth/github/callback` | Exchange code, verify state, create session |
| POST | `/api/v1/auth/logout` | End session |
| GET | `/api/v1/installations` | My GitHub App installations |
| GET | `/api/v1/installations/{id}/repositories` | Repos the app can see |
| POST | `/api/v1/reviews/pull-request` | `{repo_id, pr_number}` → diff-based review |
| POST | `/api/v1/webhooks/github` | Webhook receiver (HMAC-verified, deduped by delivery ID) |
| GET | `/api/v1/reviews/{id}/comments` | Draft inline comments |
| PATCH | `/api/v1/comments/{id}` | Edit draft / approve / reject |
| POST | `/api/v1/reviews/{id}/comments/publish` | Post **approved** drafts as one PR review (explicit user action) |
| POST | `/api/v1/findings/{id}/patches` | Generate a fix |
| GET | `/api/v1/patches/{id}` | Before/after diff |
| POST | `/api/v1/patches/{id}/apply` | Apply to server-side working copy + re-analyze |
| POST | `/api/v1/patches/{id}/rollback` | Revert |
| GET | `/api/v1/history` | Review history with filters |
