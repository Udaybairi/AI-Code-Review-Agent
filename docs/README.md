# CodeGuardian AI: Design Documents

| # | Document | What it answers |
|---|---|---|
| 01 | [Project analysis](01-project-analysis.md) | What we're building, key challenges, quality targets |
| 02 | [v1 vs v2](02-v1-vs-v2.md) | What this project improves over the earlier agent |
| 03 | [System architecture](03-system-architecture.md) | Components, data flow, deployment, repo layout |
| 04 | [LangGraph workflow](04-langgraph-workflow.md) | State, nodes, edges, parallelism, validation, confidence |
| 05 | [Database schema](05-database-schema.md) | Tables, relationships, indexes, retention |
| 06 | [API](06-api.md) | REST + WebSocket endpoints (Phase 1), Phase 2 sketch |
| 07 | [GitHub integration](07-github-integration.md) | GitHub App vs OAuth App, permissions, webhook flow |
| 08 | [Threat model](08-threat-model.md) | Threats, mitigations, scalability risks |
| 09 | [Model & cost strategy](09-model-cost-strategy.md) | Models per task, rate limits, cost per review |
| 10 | [Evaluation plan](10-evaluation-plan.md) | Benchmark, labels, matching rule, metrics, baselines |
| 11 | [Roadmap](11-roadmap.md) | Hours per milestone, calendar, cut list |
| 12 | [ADRs](adr/) | Architecture Decision Records |
| — | [PROGRESS.md](PROGRESS.md) | Where we are; paste this to resume a session |
| — | [DECISIONS-NEEDED.md](DECISIONS-NEEDED.md) | Open decisions for Milestone 1 |

Conventions: **[ASSUMPTION]** marks a placeholder awaiting confirmation. External facts carry a source link and the date they were checked.
