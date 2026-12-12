# Risk engine (highest authority)

Input: proposal, portfolio state, limits, data freshness.
Output: `ALLOW(size)` or `BLOCK(reasons[])`. Every result is stored. Any error means BLOCK.

## Position size
    loss_budget = equity * risk_per_trade
    loss_pct    = stop_pct + expected_exit_slippage + round_trip_costs
    size        = min(loss_budget / loss_pct, equity * max_position,
                      pool_liquidity * max_pool_share, remaining_exposure)
`max_position` is the real worst case: a rug can take 100% of it. If `size` is below the minimum
economic size (fees too large relative to it), BLOCK.

## Entry checks
Kill switch off · system healthy · strategy state allows · data fresh · token checks pass ·
liquidity minimum · quoted price impact and slippage within limits · a sell quote exists ·
per-token, total, position-count, correlated, per-wallet-signal and daily-turnover limits.
No averaging down.

## Definitions
- **Equity:** SOL balance + open positions valued at the executable sell quote. No route = zero.
- **Daily loss:** fall in equity since 00:00 UTC, including open positions and fees, excluding deposits and withdrawals.
- **Drawdown:** fall from the high-water mark, with the mark adjusted for deposits and withdrawals.

## Breaker states (persisted, survive restarts)
| State | Buys | Protective sells | Left by |
|---|---|---|---|
| NORMAL | yes | yes | |
| PAUSED | no | yes | /resume after checks |
| KILLED | no | yes | manual review and confirmation |
| HALTED | no | no (suspected key or signer compromise) | manual, on the server |

Automatic KILLED: daily loss, drawdown, repeated execution failures, price or RPC outage,
accounting mismatch, abnormal slippage, unresolved transaction, data-integrity failure.
Daily loss and drawdown also cancel pending entries and record the reason.
Drawdown position policy defaults to "keep stops, alert", not dumping everything.

## Stops
Types: fixed %, fixed price, trailing, time, thesis invalid, liquidity collapse.
- Trigger from the executable sell quote for your size. Require confirmation (2 readings or a
  second source) but cap the delay; a liquidity collapse fires at once.
- Store trigger price, quoted price and actual fill separately.
- Exit retries: fresh quote each time, slippage widens in steps up to the emergency cap,
  never resubmit while an earlier attempt might still land.
- No route or repeated failure: alert loudly and keep the position OPEN.
- A stop is an exit attempt, never a guaranteed price.
