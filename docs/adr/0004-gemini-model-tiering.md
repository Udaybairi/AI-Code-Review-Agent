# ADR-0004: Gemini model tiering, rate-limit-first LLM client

- Status: **Proposed, implemented provisionally** with the recommended option (2026-12-14); becomes Accepted when the owner confirms
- Date: 2026-12-14

## Context
Gemini free-tier limits are no longer published in Google's docs; a third-party measurement (2026-09-02) reports ~5 RPM / 20 RPD for Flash models and ~15 RPM / 500 RPD for Flash-Lite models per project. Paid prices (Google pricing page, 2026-12-14): `gemini-3.5-flash-lite` $0.30/$2.50 per 1M in/out; `gemini-3.6-flash` $0.75/$3.75, doubling to $1.50/$7.50 on 2027-01-01. CI must never call Gemini.

## Options considered
1. **One strong model for everything.** Best per-call quality; burns the scarce Flash quota in one review; ~3–5× cost.
2. **Flash-Lite for specialists, Flash only for conflict resolution.** Fits free tier; stronger reasoning only where it changes outcomes.
3. **Cheapest model (`gemini-2.5-flash-lite`) everywhere.** Lowest cost; older generation, deprecation risk, probably lower quality.

## Decision
Option 2, with model IDs in env config. All calls go through one `LLMClient` with cache, token-bucket throttle, exponential backoff with jitter, daily quota counter, daily spend cap and graceful degradation. Tests use `FakeLLMClient`; the eval harness may use `RecordingClient`.

## Consequences
- The eval harness reports Option 3 as a cost/quality data point, so this decision is revisited with real numbers after Milestone 8.
- Model deprecations become a config change plus a startup check.
