# PRD review

The PRD is strong on risk-first thinking. These gaps would hurt during the build.

| # | Problem | Fix used in this pack |
|---|---|---|
| 1 | The core bet is untested. A profitable wallet may not be profitable to **copy**: you buy later, at a worse price, and may sell after they do. | Phase 2 ends with a copy-delay experiment. If it fails, change the idea before building execution. |
| 2 | Automatic stop-losses need signing without your approval, but the PRD also wants minimal key exposure. | Separate signer: buys need your approval; it may only auto-sell held tokens back to SOL. |
| 3 | "Kill switch" does not say whether protective sells stop too. | Kill blocks buys. Exits keep working. A separate HALT stops all signing. |
| 4 | No numbers for any risk limit. | Conservative placeholders in `config/risk.example.yaml`. |
| 5 | Daily loss and drawdown are undefined. | Defined in `docs/03-risk.md`. |
| 6 | Backtests need historical liquidity and sell routes, which are hard to buy or rebuild later. | Start recording snapshots in Phase 1. |
| 7 | "Long enough" paper trading is not testable. | Numeric go-live gates in `docs/07`. |
| 8 | Pump.fun has changed: new coins use Token-2022, some are not SOL-paired, and programs get breaking upgrades. | Detect per mint; SOL-paired only at first; follow official IDLs; route trades through Jupiter. |
| 9 | Jupiter's current stop-loss service (Trigger V2) deposits tokens into a custodial vault. | MI monitors stops itself. Trigger is an optional backup you must choose. |
| 10 | Too broad for one builder: 6+ venues, social, ML, dashboard. | Pump.fun + PumpSwap only. Social, ML and dashboard come after the edge is shown. |
| 11 | The social module has no roadmap phase. | Placed in Phase 7. |

**Reality check:** this can be built. Nothing here shows it will make money. Meme coins can
lose nearly everything faster than any stop can act. Trade only what you can lose completely.

## Open decisions (answer before the phase shown)
- [ ] Phase 1: monthly budget for data and hosting?
- [ ] Phase 6: trading capital amount?
- [ ] Phase 6: accept the limits in `config/risk.example.yaml`, or set your own?
- [ ] Phase 6: use Jupiter Trigger as a backup stop, accepting custody risk? Default: no.
- [ ] Phase 6: check the rules on crypto trading and tax where you live.
