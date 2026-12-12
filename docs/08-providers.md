# Providers (checked 12 December 2026; recheck before coding)

## Helius
- Free: 1M credits/month, 10 requests/s. Developer: $49/month, 10M credits. Business: $499/month.
- Mainnet LaserStream gRPC needs Business or higher. MI does not need it at first.
- `getTransactionsForAddress` (wallet history) needs Developer or higher and costs 100 credits per call.
  Budget for this from Phase 2.
- https://www.helius.dev/docs/billing/plans and https://www.helius.dev/docs/billing/credits

## Jupiter
- Use Swap API V2 (`https://api.jup.ag/swap/v2`). Older Ultra and V1 APIs are not for new work.
- API key in `x-api-key`. https://developers.jup.ag/docs/changelog
- Trigger V2 (stop-loss/take-profit): custodial vault, USD triggers, 10 USD minimum, output not
  guaranteed, stop-loss slippage defaults to 20%. https://developers.jup.ag/docs/trigger

## Pump.fun / PumpSwap
- Source of truth: https://github.com/pump-fun/pump-public-docs (instructions and IDLs).
- `create_v2` coins use Token-2022; older ones use the legacy token program.
- Coins can be paired with assets other than SOL. Check the quote mint.
- Programs receive breaking upgrades: alert on decode failures and pin fixtures.

## Market data
Birdeye or similar: not chosen. First measure what on-chain data and Jupiter quotes cannot provide.
