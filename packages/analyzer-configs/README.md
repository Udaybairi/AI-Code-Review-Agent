# analyzer-configs

CodeGuardian's own, pinned analyzer configurations. Analyzers **never** use
configuration found inside submitted code (doc 08 §3.1):

| Tool | How the config is enforced |
|---|---|
| Ruff | `--config ruff/ruff.toml --no-cache` (in-repo `pyproject.toml`/`ruff.toml` ignored) |
| Bandit | `-c bandit/bandit.yaml --ignore-nosec` (in-repo `.bandit` ignored; `# nosec` reported, not honored) |
| Semgrep | `--config semgrep/rules.yml --metrics=off` (never `--config auto`) |
| ESLint | `--config eslint/eslint.config.mjs --no-inline-config`; plugins resolve from `eslint/node_modules` |

Install ESLint and its plugins once: `pnpm --dir packages/analyzer-configs/eslint install`.
