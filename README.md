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
backlog and cursor for recovery. The wallet worker below archives queued
signatures and releases consumed entries. The fixture tests use disposable
Redis and never contact Helius.

## Record token snapshots on a cloud host

Apply the database migrations with `make migrate` and run `make run-snapshots`
as a supervised background service. Set `DATABASE_URL` and `JUPITER_API_KEY` in the
host's environment. Set `SNAPSHOT_TARGETS` to comma-separated
`mint:raw_amount` entries. Each sell size is an integer in the mint's smallest
unit. The default cadence is five minutes. The worker aligns intervals to UTC
and saves one set of observations per mint and interval.

[Jupiter Tokens V2](https://developers.jup.ag/docs/api-reference/tokens/search)
supplies estimated total USD liquidity, holder count, top-holder percentage, and
its update timestamp. These are research inputs. Risk validation still requires
a verified pool-excluded concentration measurement.
[Jupiter Swap V2](https://developers.jup.ag/docs/api-reference/swap/order)
supplies historical, size-specific sell quotes in lamports. With
`SNAPSHOT_TAKER` set to a public wallet address, Jupiter also attempts to assemble
an unsigned transaction. The worker records assembly status and discards the
transaction. A successful assembly captures what Jupiter could build at quote
time. The worker has no signer or submission path.

After 48 hours, run the following with the same targets, amounts, taker and
interval. Replace the timestamp with the actual aligned UTC start of the run.

```sh
uv run --locked python -m mi.market --audit-start 2026-12-12T00:00:00Z
```

The audit exits nonzero if any mint is missing a tick, the observations arrived
after the interval, the provider timestamp is absent or older than one interval,
a metric is missing, or the quote is unusable. With a taker configured, every
quote must have successful assembly. Without one, the audit measures route
quote coverage. Historical intervals missed during downtime remain visible.

## Run the Telegram bot on a cloud host

Apply the migrations with `make migrate`. Configure `DATABASE_URL` and
`TELEGRAM_BOT_TOKEN` in the host's secret settings. Set
`TELEGRAM_ALLOWED_USER_IDS` to comma-separated numeric user IDs. Run
`make run-bot` as a supervised cloud worker, with one polling worker per bot
token and Telegram webhook delivery disabled. The commands are `/start`,
`/help`, `/status`, `/kill`, `/wallets`, and `/topwallets`, available in allowlisted private chats.

`/kill` persists the buy breaker in PostgreSQL before the bot replies. The
command preserves a stronger `HALTED` state and records the authorized user.
If Telegram is unavailable, run `make kill-buys` from the cloud server with
`DATABASE_URL` configured. This command uses the same breaker and only needs
database access. The future order entry path must read this breaker before it
allows a buy.

## Discover wallet candidates on a cloud host

Apply the migrations with `make migrate` and configure `DATABASE_URL` and
`HELIUS_API_KEY` in the host's secret settings. Pass a tracked mint and the
address of its Pump.fun bonding curve or PumpSwap pool. The command scans a
bounded page of finalized activity and stores each decoded wallet with its
source swap. Repeating the scan preserves the original observations.

```sh
uv run --locked python -m mi.wallets scan --mint "$TRACKED_MINT" --pool "$TRACKED_POOL" --limit 20
```

Discovery uses Helius's configured RPC rate and credit budget. It reports
transactions it could not check and exits nonzero if evidence was incomplete.
The scan covers recent pool transactions. Wallet history backfill and ranking
are later steps.

To record an unverified lead from a public leaderboard, provide the wallet
address and the public page where it appeared.

```sh
uv run --locked python -m mi.wallets add-leaderboard --wallet "$WALLET" --source-url "$PUBLIC_LEADERBOARD"
```

## Backfill wallet history on a cloud host

After discovering or registering a wallet, run a backfill for an inclusive
slot window. Repeat the same wallet and bounds to resume.

```sh
uv run --locked python -m mi.wallets backfill --wallet "$WALLET" \
  --from-slot "$START_SLOT" --through-slot "$END_SLOT" --max-credits 200
```

PostgreSQL retains the pagination cursor, pending signatures, and exact
transaction JSON, including failed transactions that may have paid fees.
Each invocation uses the smaller of `--max-credits` and
`HELIUS_RPC_CREDIT_BUDGET`, counting each dispatched RPC attempt, including
retries. Provider usage across other processes is accounted for separately.
[Helius credit schedule](https://www.helius.dev/docs/billing/credits)

- `complete` means finalized address-history pagination crossed the lower slot
  boundary and every in-range signature has a validated transaction payload.
- `partial` means pagination or transaction fetching is checkpointed and has
  more work to do.
- `uncertain` means a missing or inconsistent provider response prevented
  verification. Rerun the same window to retry from its saved checkpoint.

The command exits nonzero for partial and uncertain windows. Coverage applies
to transactions that reference the requested wallet address in the provider's
address index. Balance reconciliation, token-account history, and PnL are
separate work before a wallet can be ranked.

## Prepare a wallet for manual audit in GitHub Actions

Run the **Wallet audit** workflow on `main`. It uses `DATABASE_URL`
and `HELIUS_API_KEY` from the `wallet-audit` environment. Supply a
public finalized Pump transaction signature that identifies one wallet.
The workflow applies the migrations, backfills a bounded window within the
selected Helius RPC credit budget (45, 500, 1000, 2500, 5000, or 10000), and prints the
accounting report when the evidence supports reconstruction. Use a larger
budget for active wallets whose target window is behind many newer transactions.
Compare the window's transactions and balances independently before counting
it toward the 20-wallet audit.

The direct Neon URL can retain both `sslmode=require` and
`channel_binding=require`. BLOOD selects a driver that supports those
options when channel binding is supplied.

## Reconstruct FIFO positions on a cloud host

Run against the same wallet and slot window as a completed backfill. The
command reads PostgreSQL and emits a JSON report.

```sh
uv run --locked python -m mi.wallets positions --wallet "$WALLET" \
  --from-slot "$START_SLOT" --through-slot "$END_SLOT"
```

The report reconciles wallet token accounts touched in the history against
their transaction balances. Pump.fun and PumpSwap trades use verified wallet
amounts. Each sale consumes the oldest lots and allocates cost and proceeds
in integer lamports. Wallet-paid network and priority fees are included once
when the transaction's trades can be priced. Unallocated fees are reported
separately. Other SOL movements, such as rent and tips, are outside the trade
PnL figures. Compound curve sells without an attributable SOL credit stay
unpriced.

Opening balances and movements without verified trades carry unknown cost
basis. Any known-basis PnL is a subtotal when the report also lists unpriced
sales. A range with multiple wallet transactions in a slot requires their
verified block indexes. Unrealized PnL requires known basis for the entire
position and an assembled Jupiter quote for the wallet and position size
observed within five seconds before the last wallet transaction. The mark uses
the quote's minimum output before any future network fees.

## Evaluate wallet scores on a cloud host

Use a common, completed history window for the wallets in the evaluation.
Repeat `--wallet` to include peer wallets. The optional peers are used to
compute the scoring prior. Supply the cutoff timestamp with a timezone.

```sh
uv run --locked python -m mi.wallets score --wallet "$WALLET" \
  --from-slot "$START_SLOT" --through-slot "$END_SLOT" --as-of "$UTC_CUTOFF"
```

The command saves a versioned research report in PostgreSQL for each registered
wallet. Repeating the same evaluation preserves one record. Output includes
ineligible wallets with their metrics and eligibility reasons. Live rankings
still require the 20-wallet accounting audit and measured copyability.

## Cluster wallets on a cloud host

Evaluate at least two wallets with complete backfills for the same slot
window. Repeat `--exclude-service` for known exchange and service addresses
and `--non-service-funder` for funders reviewed as non-service wallets.

```sh
uv run --locked python -m mi.wallets cluster --wallet "$WALLET_A" --wallet "$WALLET_B" \
  --from-slot "$START_SLOT" --through-slot "$END_SLOT"
```

The command saves the evidence and rule version in PostgreSQL. Each link
includes the transaction signatures and instruction positions that support
it. The confirmation count treats each linked group as one and withholds the
count if available histories disagree or relevant decoding is incomplete.

## Monitor wallet activity on a cloud host

Configure `WALLET_MONITOR_ADDRESSES` as a comma-separated list of wallets and
include them in the ingestor's `INGEST_ADDRESSES`. Set the same wallet list on
the bot. Run `make run-ingestor` and `make run-worker` as separate supervised
services on the cloud host, with `DATABASE_URL`, `REDIS_URL`, and
`HELIUS_API_KEY` available where required. Use a persistent Redis instance
without eviction. The wallet worker is the archival consumer of the signature
stream. Other services can read accepted transactions from PostgreSQL.

The worker fetches finalized transaction payloads, archives them in
PostgreSQL, then acknowledges and releases the Redis entries. On restart it
reclaims pending entries idle for at least two minutes. A replay after a
database commit reuses the archive. Unavailable provider data stays pending,
and malformed feed entries are archived as rejected. The existing ingestor
reconciles missing signatures from its stored address cursors. Each process
has its own Helius credit estimate. Budget exhaustion stops that process.

The worker reports buys, adds, partial exits, exits of observed token accounts
and unusual movements using balances touched by each transaction. The
classification covers the observed token accounts. Quote amounts are wallet
lamport transfers before network fees where available. `/wallets` displays the
latest recorded activity for each configured wallet. `/topwallets` displays
the latest comparable research score cohort.

## Run the cloud copy-delay experiment

Record an eligible research score cohort before the holdout starts, then
collect finalized wallet activity and exact-size quotes in the later window.
Supply the same `--score-as-of` and `--train-through-slot` as the earlier
score evaluation. Set the human approval delay in seconds from the intended
workflow. Both slot bounds and timestamps must keep training and holdout
separate.

```sh
uv run --locked python -m mi.backtest --quotes "$QUOTE_ARCHIVE" \
  --score-as-of "$TRAINING_UTC" --train-through-slot "$TRAINING_END_SLOT" \
  --from-slot "$HOLDOUT_START_SLOT" --through-slot "$HOLDOUT_END_SLOT" \
  --start "$HOLDOUT_START_UTC" --end "$HOLDOUT_END_UTC" \
  --approval-seconds "$APPROVAL_SECONDS" --capital-lamports "$CAPITAL_LAMPORTS" \
  --trade-lamports "$TRADE_LAMPORTS" --position-cap-lamports "$POSITION_CAP" \
  --exposure-cap-lamports "$EXPOSURE_CAP" --max-open-positions "$MAX_OPEN_POSITIONS" \
  --stop-bps "$STOP_BPS" > copy-delay-report.md
```

The quote archive is JSON with `source` set to `jupiter-swap-v2` or
`synthetic`, a public `taker` address, and a `quotes` array. Each quote
provides a unique `reference`, token `mint`, `side` (`buy` or `sell`),
timezone-aware `observed_at`, exact `input_amount` in raw units, and a
`status` (`buildable`, `no_route` or `unavailable`). Buildable rows also
provide `out_amount`, `min_out_amount`, total taker-paid `fee_lamports`
and, when known, `expires_at`. Use lamports as buy input and sell output.
Platform fees already reflected in quote outputs stay in those outputs.
Retain the original quote evidence behind each reference.
[Jupiter Swap V2 order fields](https://developers.jup.ag/docs/api-reference/swap/order)

For a bounded collection on the cloud host, set `JUPITER_API_KEY` in the
host's secret settings and run:

```sh
uv run --locked python -m mi.backtest.capture --mint "$MINT" --taker "$PUBLIC_TAKER" \
  --trade-lamports "$TRADE_LAMPORTS" --request-budget "$QUOTE_REQUESTS" \
  --output holdout-quotes.jsonl
```

Repeat `--mint` for additional tokens. Supply `--sell-size MINT:RAW_AMOUNT`
for positions from other runs. The collector requests an exact-size sell
quote for each buy's minimum output and rotates through previously observed
sell sizes. It counts every request attempt against the budget and writes
each result to a new JSON Lines file. Pass that file directly to `--quotes`.
It records Jupiter request IDs and the signature, priority, and rent fee
payers, and discards unsigned transaction bytes. HTTP errors, missing fee
details, and failed assembly are recorded as unavailable. The public taker
may need the expected token balance for Jupiter to assemble a sell quote.
Jupiter applies a shared organization rate limit across its main API calls.
[Order fields](https://developers.jup.ag/docs/api-reference/swap/order) ·
[Rate limits](https://developers.jup.ag/docs/portal/rate-limits)

The current snapshot recorder stores sell observations at configured sizes.
This report needs both buy and sell quotes at the replay sizes, including
sell quotes for the conservative token amounts acquired by modeled buys.
Simulated entries require an available sell route. If the sell check comes
after the buy observation, replay records the entry at the sell check only if
the buy quote is still fresh and the entry window remains open. Stops use two sell quotes
within five seconds, and explicit route loss queues an exit until an
executable quote returns. The result includes coverage, paid fees, and PnL
with the three best closed trades removed.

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
