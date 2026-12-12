# Telegram and dashboard

## Commands
| Command | Does |
|---|---|
| /start /help /status | welcome, reference, service health and mode |
| /wallets /topwallets | monitored and ranked wallets |
| /market /opportunities | regime and live candidates |
| /positions /portfolio /pnl /history | holdings, equity, realized and unrealized, past trades |
| /risk /limits /strategy | breaker state, configured limits, strategy health |
| /pause /kill | stop buys at once, no confirmation needed |
| /resume | safety checks, then explicit confirmation |

## Alerts
Wallet buy or sell, token qualifies, opportunity actionable or expired, approval waiting, trade
executed, stop triggered, **exit failed**, limit reached, strategy degraded, service down.
Critical alerts repeat until acknowledged. Batch the noisy ones.

## Rules
Allowlisted numeric user ids only; private chat only. Signed, expiring, single-use button data.
Ignore replays. Log commands. Label every message PAPER or LIVE. Escape token names. No secrets.
/kill writes the breaker state directly and must work if intelligence is down.
Also provide a server command for kill, for when Telegram is down.

## Dashboard (Phase 7, read-only first)
Overview, wallets, tokens, opportunities, positions, trades, portfolio, risk, strategy health,
market, system, audit. Charts: equity, drawdown, daily PnL, wallet and strategy performance,
trade distribution, slippage, execution quality. Authentication required.
