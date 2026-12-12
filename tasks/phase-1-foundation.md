# Phase 1: reliable data
Specs: 02, 08.
- [ ] 1.1 Repo skeleton, Docker Compose, Makefile, CI. **Done when:** `make up && make check` passes from a fresh clone.
- [ ] 1.2 Config, money types, logging with secret redaction. **Done when:** tests show floats rejected and keys masked.
- [ ] 1.3 Models and migrations for chain and token tables. **Done when:** duplicate insert is a no-op.
- [ ] 1.4 Helius client: rate limit, retry, credit counter. **Done when:** tested against fixtures.
- [ ] 1.5 Ingestor with cursor, reconnect, backfill, dedup. **Done when:** a forced disconnect loses and duplicates nothing.
- [ ] 1.6 Decode Pump.fun and PumpSwap swaps and migration. **Done when:** 20 real transactions match an explorer by hand.
- [ ] 1.7 Snapshot recorder (liquidity, holders, sell quotes) for tracked tokens. **Done when:** runs 48h without gaps.
- [ ] 1.8 Bot with allowlist, /start /help /status /kill. **Done when:** a stranger is ignored and kill persists a restart.

**Gate:** 7 days of continuous, verified data.
