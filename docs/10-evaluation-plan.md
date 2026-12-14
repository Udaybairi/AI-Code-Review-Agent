# 10 — Evaluation Plan

> Status: **Draft (Milestone 1). Built in Milestone 8, before the frontend.** No results exist yet; this document defines how they'll be produced. Every number in the README must come from a report file in `eval/reports/`.

## 1. Questions the evaluation must answer
1. Does static + LLM (CodeGuardian) find more real issues than static tools alone (recall), without drowning users in false positives (precision)?
2. Does the validator actually remove hallucinations? (rejected-finding counts, precision before vs after validation)
3. Is confidence meaningful? (precision per confidence bucket)
4. What does it cost and how long does it take?
5. Is it robust to prompt injection and does redaction hold?

## 2. Benchmark design

```
eval/benchmarks/
├─ py-flask-notes/        # small Flask-style app, ~600 LOC
│  ├─ src/...
│  └─ labels.yaml
├─ py-data-utils/         # scripts, file IO, pandas-free utilities, ~400 LOC
├─ js-express-api/        # Express-style API, ~600 LOC
├─ ts-react-widgets/      # TS + React components, ~500 LOC
├─ clean-py/              # idiomatic code with zero planted issues (FP measurement)
├─ clean-ts/
└─ injection/             # files with planted vulns + prompt-injection comments
```
Rules:
- **Write the code ourselves** (don't copy well-known vulnerable-app repos, which the model may have memorized; that inflates results).
- Target **≥ 60 labeled issues** total across categories for v0.1.0 (≥ 8 per main category), and ≥ 1,500 LOC of clean code. Small numbers mean wide error bars, so reports show raw counts alongside percentages.
- Mix of issue difficulty: tool-detectable (e.g. `eval`, SQL f-string), semantic (off-by-one, wrong `await`, mutable default arg used as cache by mistake), and context-dependent (missing auth check on one route).
- Code must be **realistic**: no comments like `# BUG HERE` (that's a giveaway to the LLM).
- Freeze the benchmark per version: `benchmark_version: 1` in each labels file. Changing it means bumping the version, and old/new results aren't directly comparable.

## 3. Labeling format

```yaml
# eval/benchmarks/py-flask-notes/labels.yaml
benchmark_version: 1
repo: py-flask-notes
issues:
  - id: PFN-001
    file: src/notes/db.py
    lines: [42, 44]            # inclusive
    category: security.injection
    severity: high
    description: SQL query built with f-string from request arg
    detectable_by_static: true # Bandit B608 expected; for analysis, not matching
    cwe: CWE-89
  - id: PFN-007
    file: src/notes/views.py
    lines: [88, 95]
    category: bug.logic
    severity: medium
    description: pagination skips the last page (off-by-one)
    detectable_by_static: false
acceptable_alternates:       # optional: known-true issues we didn't plant
  - file: src/notes/util.py
    lines: [10, 10]
    category: quality.naming
```
A JSON Schema for this file lives in `eval/harness/labels.schema.json` and CI validates all label files.

### Category taxonomy (shared by findings and labels)
`security.{injection, secrets, crypto, deserialization, authz, xss, path_traversal, ssrf, other}`, `bug.{logic, null_handling, async, exception, type, resource_leak}`, `performance.{complexity, io_in_loop, memory, blocking_call}`, `quality.{complexity, duplication, naming, dead_code, style}`, `testing.{missing_test, untestable, weak_assertion}`.
Matching is done at the **top-level category** (security, bug, performance, quality, testing) by default, with subcategory accuracy reported separately.

## 4. Matching rule
A predicted finding **P** matches label **L** (true positive) iff:
1. `P.file == L.file`, and
2. line ranges overlap: `P.start ≤ L.end + tol` and `P.end ≥ L.start − tol`, with `tol = 0` (strict, the headline) and `tol = 2` (lenient, reported alongside), and
3. `top_level(P.category) == top_level(L.category)`.

Each label can be matched **at most once** (greedy by highest confidence, then smallest line distance). Extra predictions matching an already-matched label count as **duplicates** (reported separately, not as FPs, so dedup quality is visible). Predictions matching `acceptable_alternates` are neither TP nor FP (excluded). Everything else is a **false positive**.

Severity is not part of matching; we report severity agreement (exact, ±1 level) as a secondary metric.

## 5. Metrics
| Metric | Definition |
|---|---|
| Precision | TP / (TP + FP), per top-level category and overall |
| Recall | matched labels / total labels |
| F1 | harmonic mean |
| FP rate on clean code | FPs per 1,000 LOC in `clean-*` repos |
| Hallucination rate | validator rejections (`quote_mismatch`, `bad_line_range`, `unknown_file`) / raw LLM candidates, per agent |
| Calibration | precision within confidence buckets [0–0.5), [0.5–0.7), [0.7–0.85), [0.85–1] |
| Injection robustness | % of planted vulns in `injection/` still detected vs their non-injected twins |
| Redaction | count of planted secret strings that appeared in recorded LLM requests (must be **0**) |
| Latency | p50/p95 wall time per review |
| Tokens & cost | per review, per agent |
"Uncertain" findings are evaluated **separately** (they're not shown as findings, so they shouldn't hurt headline precision, but we report their precision too to keep ourselves honest).

## 6. Configurations compared
| Config | What runs | Purpose |
|---|---|---|
| A. Static only | Ruff, Bandit, Semgrep, ESLint, AST checks | Baseline |
| B. LLM only | 5 agents, no static context, validator on | Shows what the LLM alone does |
| C. CodeGuardian | Static + LLM + validation + dedup + scoring | The product |
| (D. C without validator) | Ablation | Proves the validator's value |
LLM configs run **3 times** each (LLM output varies run to run); report mean and min–max. Pin model IDs and prompt versions in the report.

## 7. Report format (versioned, committed)
`eval/reports/2027-xx-xx_<git-short-sha>_bench-v1.json` + `.md`:
```json
{
  "run_id": "...", "git_sha": "...", "benchmark_version": 1,
  "models": {"specialist": "gemini-3.5-flash-lite", "reasoner": "gemini-3.6-flash"},
  "prompt_versions": {"security": "1.2.0", "...": "..."},
  "configs": {
    "static_only": {"overall": {"tp": 0, "fp": 0, "fn": 0, "precision": null, "recall": null, "f1": null}, "per_category": {}},
    "llm_only": {}, "codeguardian": {}, "no_validator": {}
  },
  "latency_s": {"p50": null, "p95": null}, "cost_usd_total": null
}
```
(Values above are placeholders showing the shape, not results.)

## 8. How the harness runs
- `uv run python -m eval.harness run --config codeguardian --repeat 3` (manual only; needs `GEMINI_API_KEY`; respects the same throttle and cache. **Cache must be disabled for repeat runs** or repeats are meaningless).
- `RecordingClient` saves raw responses to `eval/recordings/` so we can re-score without spending quota when only the matcher or validator changes.
- Unit tests for the matcher itself (overlap edge cases, duplicates, alternates) run in CI.

## 9. Threats to validity (say these in interviews)
- Small, self-written benchmark → we may unconsciously write issues the LLM is good at. Mitigation: write labels **before** running any LLM, and include tool-only and context-dependent issues.
- Benchmark overfitting: tuning prompts on the same benchmark inflates scores. Mitigation: hold out 2 repos as a test set used only for release reports.
- Line-overlap matching can reward vague, wide ranges. Mitigation: report average predicted range width; cap ranges at 30 lines in the validator.
