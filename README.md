# BLOOD

BLOOD is the build pack for Meme Intelligence (MI), a Solana market intelligence and paper-trading project.

## Setup (once)
1. Unzip into an empty folder and run `git init`.
2. Save your original PRD as `docs/PRD.md`. The specs here build on it.
3. Read `docs/01-review.md` and answer the **Open decisions** at the bottom.
4. Open the folder in an AI coding tool. Claude Code reads `CLAUDE.md`; many other tools read `AGENTS.md`.
5. Paste the first prompt from `PROMPTS.md`.

## The loop
One task → AI plans → you approve → AI writes code and tests → commit → cloud CI verifies → next task.
Do not ask for "the whole bot". You will get something that looks finished and loses money.

## You will need
Use Git to edit and track the project. The cloud runner supplies Python 3.12 and Docker.
Later integrations will need a Telegram bot token (from @BotFather), a Helius API key,
and a Jupiter API key. No funded wallet until Phase 6.

## Verify the foundation in the cloud

The [Check workflow](.github/workflows/check.yml) runs on GitHub-hosted Ubuntu
for pushes and pull requests. On the runner, `make up` starts PostgreSQL and
Redis and waits for them to become healthy. `make migrate` applies the Alembic
migrations to `DATABASE_URL`. CI checks the resulting schema against the models
and runs Ruff, mypy, and pytest. The database tests use a disposable PostgreSQL
instance configured through `TEST_DATABASE_URL`. The workflow needs no provider
credentials.

Task 1.1 is verified when the **Check** workflow succeeds. Continuous paper-mode
monitoring will require an always-on cloud host.

## Run the ingestor on a cloud host

Supply `REDIS_URL`, `HELIUS_API_KEY`, and `INGEST_ADDRESSES` in the host environment and
run `make run-ingestor`. Each of up to five addresses gets a Helius subscription.
On first use an address starts at the current finalized slot. After reconnecting,
the ingestor pages finalized history through the saved cursor slot, then advances
the cursor. It also reconciles while connected so quiet gaps can be recovered.

Redis stores one stream entry per transaction signature, even across overlapping
addresses. Stream order is delivery order, since later recovery can append older
slots. The ingestor stops when `INGEST_STREAM_CAPACITY` is reached and retains the
backlog and cursor for recovery. The fixture tests use disposable Redis and never
contact Helius. Continuous running and stream consumption are separate milestones.

## Map
| File | Purpose |
|---|---|
| CLAUDE.md | Rules the AI always follows |
| docs/01-review.md | Problems found in the PRD and the fixes |
| docs/02-architecture.md | Services, stack, folder layout, data model |
| docs/03-risk.md | Risk engine (highest authority) |
| docs/04-intelligence.md | Wallets, tokens, market, social, scoring |
| docs/05-execution-security.md | Approval, trading, signer, security |
| docs/06-telegram-dashboard.md | Commands, alerts, dashboard |
| docs/07-testing-validation.md | Tests, backtest, paper trading, go-live gates |
| docs/08-providers.md | External APIs, checked 12 Dec 2026 |
| tasks/ | Phase-by-phase work and progress log |
