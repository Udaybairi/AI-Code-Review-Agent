# 09 — Model and Cost Strategy

> Status: **Draft (Milestone 1)**. Facts checked on **2026-12-14**. Gemini pricing and limits change often. **Re-check at the start of Milestone 6** at the official pages below, and at `aistudio.google.com/rate-limit` (sign-in required) for *your* project's actual limits.

## 1. Verified facts

### 1.1 Prices (paid tier, Standard, text, USD per 1M tokens)
Source: Google's official pricing page, [aistudio.google.com/docs/pricing](https://aistudio.google.com/docs/pricing) (ai.google.dev/gemini-api/docs/pricing now redirects there).

| Model ID | Free tier? | Input | Output | Notes |
|---|---|---|---|---|
| `gemini-3.5-flash-lite` | Yes | $0.30 | $2.50 | Stable; 1,048,576 input / 65,536 output tokens; structured output, function calling, thinking supported ([model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite)) |
| `gemini-3.1-flash-lite` | Yes | $0.25 | $1.50 | A third-party tracker lists shutdown **2027-05-07** ([benchlm.ai](https://benchlm.ai/google/api-pricing)), i.e. before a realistic v1.0. Avoid |
| `gemini-2.5-flash-lite` | Yes | $0.10 | $0.40 | Cheapest, older generation; deprecation risk (check the deprecations page) |
| `gemini-3.6-flash` | Yes | $0.75 → **$1.50 from 2027-01-01** | $3.75 → **$7.50 from 2027-01-01** | Intro pricing ends Dec 31, 2026 |
| `gemini-3.8-flash` | Yes | $0.75 → **$1.50 from 2027-01-01** | $3.75 → **$7.50 from 2027-01-01** | Same |
| `gemini-embedding-001` | Yes | $0.15 | — | Text only (Phase 2) |
| `gemini-embedding-2` | Yes | $0.20 (text) | — | Multimodal (Phase 2) |

The pricing page also states that on the free tier, content **is used to improve Google's products**; on paid tier it is not. That's a privacy point for the UI (doc 08 §3.5).

**Thinking tokens:** Flash-Lite and Flash models support "thinking", and thinking tokens are billed as output. We will set a low or zero thinking budget for specialist agents and record `thinking_tokens` separately in `agent_runs`. (The exact config field name in `google-genai 3.9.0` must be verified in Milestone 6.)

### 1.2 Free-tier rate limits: not officially published any more
- Google's rate-limit docs now say limits vary by model and tier and are shown **in AI Studio**; they're applied **per project, not per API key**, and RPD resets at **midnight Pacific** ([aistudio.google.com/docs/rate-limits](https://aistudio.google.com/docs/rate-limits)).
- A third-party measurement on **2026-09-02**, read from `quotaValue` fields in 429 responses ([aiplug.work](https://aiplug.work/en/blog/gemini-free-tier-limits)) — **unofficial, treat as indicative**:

| Model | RPM | RPD |
|---|---|---|
| `gemini-3.6-flash` (and other Flash) | 5 | 20 |
| `gemini-3.5-flash-lite` / `gemini-3.1-flash-lite` | 15 | 500 |
| `gemini-embedding-2` | 100 | 1,000 |

**Your first verification task (Milestone 6, sub-step 1):** open AI Studio → rate limits for your project and record the real numbers in `PROGRESS.md`. The design below works under the numbers above; if yours differ, only config values change.

## 2. Model assignment

| Task | Model (config key) | Why |
|---|---|---|
| Specialist agents (5) | `gemini-3.5-flash-lite` (`MODEL_SPECIALIST`) | Stable, structured output, highest free RPD (~500), cheap paid rate |
| Conflict resolution | `gemini-3.6-flash` (`MODEL_REASONER`) | Stronger reasoning; called **only** on conflicts, because free Flash quota (~20 RPD) is scarce and the paid price doubles on 2027-01-01 |
| Report summary (optional) | none by default; template-generated | Saves quota; a deterministic report is also more trustworthy |
| Embeddings (Phase 2) | `gemini-embedding-001` (`MODEL_EMBEDDING`) | Text-only, cheaper; compare vs `-2` in Milestone 13 |
| Eval fallback | `gemini-2.5-flash-lite` | Cost comparison data point in eval reports |

All model IDs are **env config**, validated at startup (call the models list endpoint once; fail readiness if a configured model is missing).

## 3. Rate-limit design (from day one)

```
LLMClient.generate(request)
  ├─ cache lookup: key = sha256(chunk_sha | agent | prompt_version | model | schema_version)
  │     hit  → return, record agent_run(status=cached, cost=0)
  ├─ budget check: quota_usage[today_pacific, model] < RPD_LIMIT * 0.9
  │                and today's spend < MAX_DAILY_LLM_USD
  │     fail → raise QuotaExhausted  (orchestrator routes to degraded mode)
  ├─ acquire: per-model asyncio semaphore (concurrency) + token bucket (RPM, TPM)
  ├─ call with timeout
  │     429 → honor server retry delay if provided, else exponential backoff with full jitter
  │           (base 2 s, cap 60 s, max 4 attempts); if the 429 says the *daily* quota is hit → QuotaExhausted
  │     5xx / timeout → same backoff, max 3 attempts
  ├─ parse + validate structured output (Pydantic); 1 repair retry on invalid JSON
  └─ record: tokens (input, output, thinking), latency, cost, attempts → agent_runs; increment quota_usage
```
**Graceful degradation ladder:** full review → skip low-priority agents (Testing, then Quality) → static-only + banner. Security and Bug agents run first, so if quota runs out mid-review, the most valuable work is done.

## 4. Hard limits (env-configurable defaults, [ASSUMPTION] until you confirm)
| Limit | Default (demo) | Default (local dev) |
|---|---|---|
| `MAX_UPLOAD_MB` | 5 | 50 |
| `MAX_UNCOMPRESSED_MB` | 20 | 200 |
| `MAX_FILES_PER_REVIEW` | 50 | 500 |
| `MAX_LINES_PER_FILE` | 2,000 | 10,000 |
| `MAX_TOKENS_PER_REVIEW` (LLM input) | 150,000 | 1,000,000 |
| `MAX_REPO_SIZE_KB` (GitHub metadata) | 10,000 | 100,000 |
| `LIVE_REVIEWS_PER_USER_PER_DAY` | 3 | unlimited |
| `MAX_DAILY_LLM_USD` | from your budget | — |
Oversized inputs: **reject** with a clear message for uploads; for repos, **prioritize** (skip tests/vendor/generated/minified, then largest files) and list skipped files in the report.

## 5. Cost estimate per review (estimate, not measurement)

**Assumptions (to be replaced by measured `agent_runs` data in Milestone 8):**
- ~12 tokens per line of code (varies a lot by language and style).
- Per agent call: ~1,500 tokens of instructions/schema + chunk + ~300 tokens of static-finding context; ~800 output tokens; thinking budget ≈ 0.
- Chunks ≈ 8K tokens of code.

### Small: one 200-line file
- Code ≈ 2,400 tokens → 1 chunk × 5 agents = **5 calls**.
- Input ≈ 5 × (1,500 + 2,400 + 300) = 21,000 tokens; output ≈ 5 × 800 = 4,000.
- Flash-Lite paid cost: 21,000 × $0.30/1M + 4,000 × $2.50/1M = $0.0063 + $0.0100 = **≈ $0.016**.
- Plus at most one conflict call on Flash at 2027 prices (~2,000 in / 500 out): $0.003 + $0.00375 ≈ **$0.007**.
- **Total ≈ $0.02 per small review** (paid tier). Free tier: $0, uses ~5 of ~500 Flash-Lite RPD and ≤ 1 of ~20 Flash RPD.

### Medium: 50 files, 5,000 lines
- Code ≈ 60,000 tokens → ~8 chunks × 5 agents = **40 calls**.
- Input ≈ 40 × (1,500 + 7,500 + 300) ≈ 372,000; output ≈ 40 × 1,000 = 40,000.
- Cost: $0.112 + $0.100 = **≈ $0.21**, plus conflicts (say 5 × $0.007 = $0.035) → **≈ $0.25 per medium review** (paid).
- Free tier: 40 Flash-Lite calls at ~15 RPM means **at least ~3 minutes of throttling alone**, and ~12 medium reviews would use a whole day's ~500 RPD. That's why the demo uses pre-computed reviews and caps live reviews.

**Re-review of unchanged code costs $0** thanks to the cache.

### Budget translation
With a monthly demo budget of `$B`, set `MAX_DAILY_LLM_USD = B / 30`. Example: $5/month → $0.17/day → about 8 small or 0–1 medium live reviews per day on the paid tier. **Your budget is still a placeholder** (Decision A).

## 6. Telemetry stored per review
`agent_runs`: model, prompt_version, status, input/output/thinking tokens, cost_usd, latency_ms, attempts, error. `review_jobs`: totals. The report page shows a cost/latency table per agent. The README will quote only real aggregates from eval reports.
