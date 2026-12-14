# ADR-0005: GitHub App (not OAuth App) for Phase 2 integration

- Status: **Proposed** (Phase 2, Milestone 11; not implemented yet)
- Date: 2026-12-14

## Context
Phase 2 reads PRs and posts review comments after human approval. We want least privilege, no long-lived broad tokens, and clear attribution of AI-generated comments.

## Options considered
1. **OAuth App.** Simple; but `repo` scope grants all private repos read/write, tokens are long-lived, and comments post as the user (AI text looks like yours).
2. **GitHub App.** Fine-grained permissions (Contents: read, Pull requests: read & write, Metadata: read), per-repository installation, installation tokens that expire after 1 hour and can be narrowed to one repo, built-in webhooks, comments posted as the app bot. User sign-in via the app's user-to-server OAuth.
3. **Personal access token (fine-grained).** Fine for a personal CLI, not for a multi-user web app.

## Decision
Option 2. Never request Contents: write. Post reviews only with `event=COMMENT` and only for drafts approved in the UI.

## Consequences
- Must handle JWT signing (RS256) with the app private key and the installation-token exchange.
- Webhooks to a sleeping free instance may be missed; Phase 2 is user-triggered, webhooks are informational.
- Private key stored as a platform env var (documented residual risk).
