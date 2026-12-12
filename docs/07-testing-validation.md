# Testing and validation

## Invariants (property tests)
- No buy without a valid approval; duplicate approvals create one order.
- Position never exceeds a limit; sold quantity never exceeds held.
- Replaying events changes nothing.
- PAUSED or KILLED blocks every buy and no protective sell.
- A failed or unknown transaction is never a completed exit.

## Fault tests
Dropped stream, duplicate and out-of-order events, stale price, RPC outage, timeout after submit,
partial outcome, no sell route, restart mid-order, database or Redis down.

## Accounting fixtures
Hand-check at least 20 real wallet histories, including partial exits, transfers and Token-2022.

## Backtest
Point-in-time data only. Model latency, fees, priority fees, slippage by liquidity, failures,
no-route and total losses. Select wallets using only data before each test window.
Walk-forward, with an untouched holdout used once.
Report: net PnL, return, max drawdown, win rate, profit factor, average win and loss, expectancy,
risk-adjusted return, frequency, fee and slippage share, results by regime.
Compare with holding SOL and with random entries among eligible tokens.

## Paper trading
Live data, real quotes, no transactions. Record proposal, quote, delay, simulated entry and exit,
stop behaviour, fees, PnL. Simulate approval delay. Paper fills are optimistic: assume live is worse.

## Go-live gates (proposed minimums; passing them does not prove profit)
- [ ] 200+ paper trades over 8+ weeks, strategy frozen
- [ ] Positive expectancy after costs, lower confidence bound above zero
- [ ] Still positive without the 3 best trades
- [ ] Max drawdown within the configured limit
- [ ] All invariant and fault tests pass; kill switch and restore drilled
- [ ] You completed the signer review

Then live with very small size for 50+ trades; compare fills with paper before any increase.

## Strategy health
Rolling windows of win rate, profit factor, average loss and return, drawdown, slippage, delay,
entry quality, liquidity, wallet behaviour, by strategy and regime, against backtest and benchmark.
HEALTHY → WARNING → DEGRADED → PAUSED → RETIRED. Downgrades may be automatic; upgrades need you.
Thresholds are set from validation results and versioned. Rules never change silently.

## Success metrics
Net PnL, return, drawdown, profit factor, expectancy, win rate, average win and loss, fees and
slippage, capital efficiency, stability, regime results, limit breaches, execution failure rate.
