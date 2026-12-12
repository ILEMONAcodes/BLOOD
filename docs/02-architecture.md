# Architecture

## Stack
Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, PostgreSQL 16, Redis (streams),
aiogram 3, httpx, pytest, Hypothesis, ruff, mypy, Docker Compose. One repo, one package.
Frontend (Next.js) and ML libraries are not added until Phase 7.

## Processes
    Helius ─▶ ingestor ─▶ Redis stream ─▶ worker ─▶ PostgreSQL
                                            │
                              intelligence ─▶ risk ─▶ telegram bot ◀─ you
                                                       │ approval
                    position monitor ─▶ risk ─▶ executor ─▶ signer ─▶ Jupiter / chain
- `ingestor`: subscriptions/webhooks, reconnect, backfill from a saved cursor.
- `worker`: decoding, accounting, scoring, snapshots.
- `monitor`: open positions and stops. Runs independently of bot and intelligence.
- `executor`: order state machine and reconciliation.
- `signer`: isolated, holds the key, enforces its own policy.
- `bot`, `api`: interfaces only, no trading logic.

## Layout
    mi/
      core/        config, money types, clock, logging
      db/          models, migrations, repositories
      providers/   helius, jupiter, marketdata (each behind an interface)
      ingest/  decode/  wallets/  tokens/  market/  opportunities/
      strategy/  backtest/  paper/  risk/  execution/  signer/  bot/  api/
    tests/{unit,integration,fault,fixtures}

`risk/` is pure functions over explicit inputs. It imports nothing from strategy, bot or any LLM.
Backtest, paper and live use the same strategy and risk code; only clock, data and fills differ.

## Data model
UUID keys, UTC timestamps, amounts as integers plus decimals. Every external record carries `source` and `confidence`.

| Group | Tables | Key rule |
|---|---|---|
| Chain | wallet_transactions, swaps | unique (signature, instruction_index, inner_index) |
| Tokens | tokens, token_metadata, venues, pools | token identity = mint; migration adds a pool, not a token |
| History | liquidity_snapshots, holder_snapshots, quote_snapshots | append-only |
| Wallets | wallets, wallet_clusters, wallet_positions, wallet_fills, wallet_scores, wallet_score_history | scores carry formula version |
| Signals | opportunities, opportunity_evidence, strategies, strategy_versions, social_mentions | versions are immutable |
| Trading | paper_trades, live_trades, trade_approvals, execution_attempts, stop_loss_orders, pnl_records | paper and live never share a table |
| Safety | risk_profiles, risk_events, portfolio_snapshots, system_events, audit_logs, users | audit is append-only |

Add tables only when a task needs them.
