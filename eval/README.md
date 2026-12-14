# Evaluation

Implements [doc 10](../docs/10-evaluation-plan.md). Every number in the project README must
come from a report in `reports/`.

- `benchmarks/<repo>/labels.yaml`: labels written **before** any LLM run (schema:
  `harness/labels.schema.json`, validated in CI). Code is self-written and contains no
  giveaway comments. `clean-*` repos measure false positives per KLOC; `injection/` pairs files
  that carry prompt-injection text with identical twins that don't, plus a planted fake key
  for the redaction check.
- `harness/matcher.py`: same file, overlapping lines (strict `tol=0`, lenient `tol=2`), same
  top-level category; each label matches once (greedy by confidence, then distance); extra
  hits are duplicates, hits on `acceptable_alternates` are excluded.
- Configurations: `static_only`, `llm_only`, `codeguardian`, `no_validator` (ablation).

```bash
uv run python -m harness validate
uv run python -m harness run --config static_only
uv run python -m harness run --config all --repeat 3 --provider record   # needs GEMINI_API_KEY
uv run python -m harness run --config all --provider replay              # re-score recordings
```

Repeats disable the LLM cache (otherwise repeats are meaningless). The run exits non-zero if
any planted secret appears in a recorded LLM request.

Benchmark v1 has 52 labels; the plan targets ≥ 60 with two repos held out for release reports.
