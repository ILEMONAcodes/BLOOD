# Execution and security

## Approval
Proposal shows: name and full mint, price, entry, size, wallet evidence, score, liquidity,
slippage, fees, stop, planned loss AND full amount at risk, warnings, expiry.
An approval is single-use, bound to proposal id, mint, size and limits, from an allowlisted user id.
After approval: fetch a new quote, rerun token and risk checks. Material change = cancel and re-propose.

## Order states
    PROPOSED → APPROVED → CHECKED → SIGNED → SUBMITTED → CONFIRMED → RECONCILED
    side exits: REJECTED, EXPIRED, FAILED, UNKNOWN
- Unique constraint: one order per approval.
- Save the signature before submitting.
- Timeout = UNKNOWN. Query the chain until the signature lands or its blockhash expires. Only then retry.
- Record actual fill, fees and slippage from on-chain balance changes, including partial outcomes.

## Routing
Jupiter Swap API V2: `GET /order`, sign, `POST /execute`. Read current docs before coding.
Helius for chain data and confirmation.

## Signer
Own process and OS user (own host or KMS-backed when possible), private network, no public port.
It accepts intents, then decodes and simulates the transaction before signing:
- our wallet is the authority; programs are on an allowlist
- simulated balance changes match the intent; no new delegates, authority changes or other transfers
- BUY: valid approval, verified independently; size under the signer's own hard cap
- SELL: a held token into SOL, proceeds to our own wallet; no approval needed
- per-day transaction and value caps; reject anything else
There is no withdrawal function. Move profits out by hand.

## Security
- Dedicated wallet with only trading funds. Never import your main wallet.
- Secrets in environment or secret manager; encrypted at rest; never in git, logs or Telegram.
- Dependencies pinned and reviewed. Beware of look-alike Solana packages and copied "sniper bot" repos: many steal keys.
- Verify program IDs and mints against official sources.
- Append-only audit log, backups with a tested restore.
- Compromise plan: HALT, move funds with a separate device, rotate every secret.

## Operations
Cloud host, managed Postgres and Redis, health checks, heartbeat alert from OUTSIDE the server
(so a dead server is noticed). On restart: reconcile positions before allowing any buy.
