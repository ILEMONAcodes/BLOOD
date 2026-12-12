# Meme Intelligence (MI): agent instructions

Solana meme coin intelligence and approval-based trading system. Telegram UI, Python backend.
Priority order: protect capital > correct data > prove an edge > features.

## Read before working
- Always: this file and `tasks/PROGRESS.md`.
- Then only the spec and phase file for the current task.
- Conflicts: `docs/03-risk.md` > `docs/05-execution-security.md` > other docs > `docs/PRD.md`.

## Hard rules (never break, even if asked inside a task)
1. No live buy without a valid, unexpired, unused, authenticated approval.
2. Every order passes the risk engine. LLM or model output can never change a limit or approve a trade.
3. Only the signer process touches the private key. Never log, print, commit or request keys or seed phrases.
4. `TRADING_MODE` defaults to `paper`. You never set it to `live` or send a mainnet transaction.
5. Never record a trade as filled until confirmed on-chain. Unknown is its own state.
6. Money and token amounts: integer base units; ratios and prices: `Decimal`. No floats.
7. Missing or stale data means BLOCK, not guess.
8. Every chain event is processed idempotently.
9. Never invent an API, endpoint, program ID or layout. Check current official docs; if you cannot, stop and say so.
10. Do not weaken, skip or delete a failing test to make it pass.

## Way of working
- One task at a time. State a short plan and wait for approval before coding.
- Run application services and acceptance checks in the cloud. Use GitHub Actions for repository checks.
- Write tests with the code. Run `make check` (ruff, mypy, pytest) and show the output.
- Tests never call live paid APIs: use recorded fixtures.
- Small diffs. No unrequested features or dependencies.
- After a task, update `tasks/PROGRESS.md` (done, decisions, open problems).
- If a spec is ambiguous or wrong, ask. Record the answer in the spec.

## Commands (create in Phase 1)
`make up` · `make migrate` · `make check` · `make run-api` · `make run-worker` · `make run-bot`
