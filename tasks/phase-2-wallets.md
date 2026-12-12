# Phase 2: wallet intelligence
Specs: 04, 07.
- [x] 2.1 Candidate discovery with source recorded.
- [x] 2.2 History backfill with credit budget. **Done when:** resumable and completeness labelled.
- [ ] 2.3 FIFO positions and PnL. **Done when:** 20 hand-checked wallets match.
- [x] 2.4 Metrics and versioned score. **Done when:** a one-lucky-trade wallet ranks low.
- [x] 2.5 Clustering with evidence.
- [x] 2.6 Live monitoring and /wallets /topwallets.
- [ ] 2.7 **Copy-delay experiment.** Rank on an earlier period. On a later one, simulate copying at 2s, 10s,
  60s and human-approval delay with costs, size limits and stops.
  **Done when:** a written report shows results with sample sizes and without the best 3 trades.

**Gate (most important):** positive after costs at a delay you can really achieve. If not, stop and
rethink: different signals, longer holds, or use MI for research and alerts only.
