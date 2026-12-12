# MEME INTELLIGENCE (MI)
## Product Requirements Document & Technical System Specification

**Product:** Meme Intelligence (MI)  
**Category:** AI-assisted Solana meme coin intelligence, trading and risk-management platform  
**Initial blockchain:** Solana  
**Primary interface:** Telegram Bot  
**Backend:** Python / FastAPI  
**Development approach:** Data-first, risk-first, approval-first  
**Execution model:** Human approval initially, controlled automation in a later phase.

---

# 1. PRODUCT VISION

Meme Intelligence (MI) is an intelligent trading system designed to identify potentially profitable opportunities in the Solana meme coin ecosystem, discover and evaluate successful traders, monitor emerging market activity, and execute approved trades under strict risk controls.

MI should continuously monitor the market, analyse wallet behaviour, evaluate tokens, identify patterns, assess risk and notify its operator when opportunities meet predefined criteria.

Its long-term ambition is to become a highly capable, adaptive trading intelligence system that can compound capital over time while controlling downside exposure.

### Core philosophy

- Identify evidence before entering a trade.
- Find profitable traders before attempting to copy them.
- Understand why an opportunity exists.
- Never confuse a rising token with a good entry.
- Protect capital before pursuing returns.
- Monitor whether the system's trading edge is improving or deteriorating.
- Stop trading when conditions no longer support the strategy.

**Success is not measured by the number of trades executed. It is measured by sustainable, risk-adjusted performance after all costs.**

# 2. PRODUCT OBJECTIVES

MI must:

1. Discover consistently profitable Solana wallets.
2. Reconstruct wallet trading histories accurately.
3. Identify potentially profitable trading patterns.
4. Monitor multiple Solana launchpads, DEXs and trading venues.
5. Detect emerging token opportunities.
6. Analyse market, liquidity and token risks.
7. Identify suspicious wallet behaviour and coordinated activity.
8. Generate ranked trading opportunities.
9. Send actionable alerts through Telegram.
10. Require human approval before initial live execution.
11. Execute approved trades through supported Solana swap infrastructure.
12. Apply automatic stop-loss and portfolio-level risk controls.
13. Monitor open positions continuously.
14. Evaluate trading strategy performance.
15. Detect when a previously profitable strategy loses its edge.
16. Automatically pause trading when risk limits or system-health conditions are breached.

# 3. ECOSYSTEM COVERAGE

MI must be designed around Solana rather than being permanently dependent on one launchpad.

### Initial ecosystem integrations

**Launchpads and token discovery**
- Pump.fun
- BONK.fun / LetsBonk
- Raydium LaunchLab
- Bags
- Moonshot
- Jupiter Studio
- Other relevant Solana token launch platforms as integrations mature.

**DEX and liquidity monitoring**
- PumpSwap
- Raydium
- Meteora
- Other supported Solana liquidity venues.

**Trade routing**
- Jupiter aggregation and swap infrastructure.

### Integration principle

The same token may launch on one platform, graduate to another liquidity venue and eventually be traded through an aggregator.

MI must identify tokens by their mint addresses and follow their activity across venues.

The system must not mistake a venue migration for a new token.

Integrations should use verified program IDs, documented APIs, indexed on-chain transactions and reliable event sources.

# 4. CORE SYSTEM MODULES

## MODULE A: WALLET INTELLIGENCE ENGINE

This is one of MI's most important components.

The system must discover, monitor, evaluate and rank potentially profitable wallets.

### A1. Wallet discovery

Sources may include:
- Public wallet leaderboards.
- On-chain transaction analysis.
- Public trading analytics.
- Wallets discovered through observed market activity.
- Wallet addresses identified from legitimate public community discussions.

The system must not blindly trust third-party rankings.

### A2. Wallet performance reconstruction

For every candidate wallet, MI must reconstruct:
- Total buys.
- Total sells.
- Entry prices.
- Exit prices.
- Token quantities.
- Partial exits.
- Remaining token balances.
- Realized profit and loss.
- Unrealized profit and loss.
- SOL transaction fees.
- Priority fees.
- Relevant transfer activity.
- Estimated execution costs.
- Holding duration.

Wallet performance must be based on reconstructed positions rather than screenshots, self-reported profits or simple token price appreciation.

Transfers between wallets must not automatically be counted as sales or purchases.

### A3. Wallet evaluation metrics

Every wallet should have measurable performance indicators:

| Metric | Purpose |
|---|---|
| Realized PnL | Actual closed-trade performance |
| Win rate | Percentage of profitable closed trades |
| Profit factor | Gross profits divided by gross losses |
| Maximum drawdown | Largest historical peak-to-trough decline |
| Average return | Average performance per trade |
| Median return | Typical trade performance |
| Trade frequency | Activity level |
| Holding duration | Trading behaviour |
| Consistency | Performance across different periods |
| Sample size | Reliability of available evidence |
| Copyability | Whether its entries remain executable |
| Execution latency | Delay between observed and possible entry |

### A4. Wallet ranking

Develop a weighted scoring engine.

Initial experimental weighting:

- Profitability: 25%.
- Consistency: 20%.
- Risk and drawdown: 20%.
- Win rate and profit factor: 15%.
- Historical sample size: 10%.
- Copyability and execution quality: 10%.

These weights are starting hypotheses and must be validated through historical testing.

The system must account for:
- Small sample sizes.
- Survivorship bias.
- Wallets with unusually concentrated returns.
- Market-regime dependence.
- Wallets that have recently stopped performing.
- Coordinated wallets controlled by the same operator.

### A5. Wallet clustering

MI should detect potentially related wallets using:
- Shared funding sources.
- Common transaction patterns.
- Repeated coordinated entries.
- Similar timing and token selections.
- Transfer relationships.
- Other defensible on-chain indicators.

Wallet clusters must not be treated as independent confirmation.

## MODULE B: LIVE WALLET MONITORING

MI must continuously monitor selected wallets.

Required functionality:
- Detect new token purchases.
- Detect additional purchases.
- Detect partial and complete exits.
- Detect changes in holdings.
- Track newly discovered wallets.
- Detect unusual trading behaviour.
- Notify the intelligence engine of relevant activity.

Every observed trade should have:
- Wallet address.
- Token mint.
- Transaction signature.
- Venue or program.
- Timestamp.
- Trade direction.
- Quantity.
- Estimated execution price.
- Transaction cost.
- Data-source confidence.

The monitoring service must use event subscriptions where available and reliable polling or backfill mechanisms where necessary.

It must recover from dropped connections and avoid duplicate events.

## MODULE C: TOKEN DISCOVERY ENGINE

MI must continuously discover emerging Solana tokens.

### Discovery inputs

- New token creation events.
- New liquidity pools.
- Trading volume increases.
- Unique buyer growth.
- Wallet activity.
- Liquidity changes.
- Price momentum.
- Holder distribution.
- Trading venue migration.
- Relevant public community activity.

### Token evaluation

For each token, assess:

1. Token mint and metadata validity.
2. Liquidity depth.
3. Market capitalisation estimates.
4. Trading volume.
5. Unique holders.
6. Holder concentration.
7. Liquidity concentration.
8. Buy/sell activity.
9. Price movement.
10. Large-wallet participation.
11. Token authority configuration.
12. Freeze authority and mint authority status where applicable.
13. Token-program characteristics.
14. Sellability and route availability.
15. Potential suspicious activity.

The system must distinguish verified on-chain facts from estimated market data.

### Token rejection conditions

Reject or strongly penalise tokens with:
- Insufficient liquidity.
- Unreliable pricing data.
- Unacceptable holder concentration.
- Suspicious coordinated trading.
- Unavailable or unreliable exit routes.
- Excessive expected slippage.
- Unacceptable token authority risks.
- Unverifiable token information.
- Other configured security violations.

No token should qualify for a trade solely because its price is increasing.

## MODULE D: MARKET INTELLIGENCE ENGINE

MI must monitor activity across the wider Solana meme coin market.

Required indicators:
- Market momentum.
- Volume changes.
- Liquidity inflows and outflows.
- New buyer activity.
- Sell pressure.
- Market concentration.
- Launchpad activity.
- DEX migration.
- Short-term volatility.
- Broader SOL market conditions.

The engine should classify market conditions, for example:
- High momentum.
- Low momentum.
- High volatility.
- Low liquidity.
- Broad market weakness.
- Strong speculative activity.

Strategy rules must adapt to market conditions only when validated by evidence.

## MODULE E: SOCIAL INTELLIGENCE ENGINE

Telegram and other accessible public information sources may provide additional market intelligence.

MI should monitor permitted public sources, including:
- Public Telegram groups.
- Public trading channels.
- Relevant token discussions.
- Public wallet mentions.
- Token launch announcements.
- Community sentiment.

The system should extract:
- Token mint addresses.
- Wallet addresses.
- Mention frequency.
- Discussion growth.
- Sentiment indicators.
- Repeated promotional patterns.
- Potential coordinated campaigns.

Social sentiment is supplementary evidence, never an independent reason to buy.

### Social monitoring requirements

- Respect Telegram platform rules and API limits.
- Use authorised bot access or permitted client integrations.
- Do not bypass private-group access controls.
- Do not scrape private messages without permission.
- Identify duplicated promotional content.
- Detect suspicious paid-promotion patterns where possible.
- Avoid treating community size as evidence of trading quality.

# 5. OPPORTUNITY DETECTION ENGINE

This module combines wallet intelligence, token analysis and market conditions.

It should answer:

**Is there an opportunity worth investigating, and is it still possible to enter safely?**

### Opportunity signals

Potential indicators:
- Multiple independent high-quality wallets entering.
- A wallet with a verified history of profitable early entries.
- Increasing unique buyer activity.
- Improving liquidity.
- Healthy trading volume.
- Strong market participation.
- Acceptable token risk.
- A viable entry price.
- Sufficient remaining upside relative to downside.

### Opportunity score

Each candidate receives a score from 0–100.

Possible components:
- Wallet quality.
- Independent wallet confirmation.
- Token quality.
- Liquidity.
- Market momentum.
- Entry timing.
- Execution feasibility.
- Risk profile.

The score must not be presented as a probability of profit unless separately calibrated and validated.

### Decision outputs

**BUY CANDIDATE:** Meets the configured evidence and risk criteria.

**WAIT:** Interesting activity, but timing or confirmation is insufficient.

**REJECT:** Risk conditions or evidence quality are unacceptable.

**EXPIRED:** Opportunity is no longer valid because the entry conditions have changed.

MI must re-evaluate an opportunity immediately before an approved trade executes.

# 6. TRADE APPROVAL AND EXECUTION

## Approval-first architecture

MI must not execute a live trade without explicit human approval during the initial live-trading phase.

### Approval workflow

1. Intelligence engine identifies an opportunity.
2. Risk engine evaluates it.
3. MI generates a trade proposal.
4. Telegram sends the proposal.
5. User reviews the details.
6. User approves or rejects.
7. MI checks whether the opportunity is still valid.
8. Execution engine submits the transaction.
9. MI verifies transaction confirmation.
10. Position monitor begins tracking the trade.

### Trade proposal must include

- Token name and mint address.
- Current price.
- Proposed entry.
- Position size.
- Wallet evidence.
- Opportunity score.
- Liquidity.
- Estimated slippage.
- Expected fees.
- Proposed stop loss.
- Maximum planned loss.
- Major risk warnings.
- Quote expiry time.

### Approval safeguards

- Approval requests must expire.
- Rejected opportunities must not execute.
- Duplicate approvals must not create duplicate trades.
- The execution engine must verify the approved token and amount.
- Changed prices must trigger a fresh risk check.
- Approval must be authenticated.
- Telegram commands must be restricted to authorised user IDs.

### Execution infrastructure

Evaluate:
- Jupiter Swap API.
- Jupiter Trigger API.
- Appropriate Solana RPC providers.
- Helius for transaction and account data.
- Solana transaction confirmation and monitoring.

Execution must handle:
- Failed transactions.
- Priority fees.
- Slippage.
- Stale quotes.
- Transaction timeouts.
- Duplicate submissions.
- Partial or uncertain execution states.

# 7. RISK MANAGEMENT ENGINE

This is a critical subsystem.

MI must have independent risk controls that cannot be bypassed by the AI recommendation engine.

## A. Per-trade risk limits

The user must configure:
- Maximum position size.
- Maximum planned loss per trade.
- Stop-loss percentage or price.
- Maximum slippage.
- Minimum liquidity.
- Maximum concurrent positions.

Position size must be calculated from the approved loss budget and estimated exit risk, not chosen independently of the stop loss.

## B. Stop-loss management

MI must monitor every open position.

Supported exit mechanisms:
- Fixed percentage stop loss.
- Fixed-price stop loss.
- Trailing stop loss.
- Time-based exit.
- Thesis invalidation exit.
- Emergency liquidity-risk exit.

The system should distinguish:
- Trigger price.
- Estimated executable price.
- Actual execution price.

A stop-loss trigger should initiate an exit attempt, not be represented as a guaranteed sale at that price.

### Important implementation requirements

- Use reliable price sources.
- Avoid acting on a single anomalous price observation.
- Account for liquidity and expected slippage.
- Monitor whether a sell route exists.
- Detect failed exit transactions.
- Retry safely under configured rules.
- Escalate unresolved exit failures immediately.
- Never silently mark an unexecuted sale as completed.

Where possible, compare on-chain or executable quotes rather than relying only on displayed market prices.

## C. Daily loss limit

The user must configure a maximum daily loss.

Once reached:
- Block new entries.
- Cancel eligible pending entry orders.
- Alert the user.
- Record the trigger reason.
- Require an explicit review before reactivation.

Define clearly how daily realised losses, open-position losses, fees and deposits/withdrawals affect the calculation.

## D. Total drawdown protection

MI must track portfolio equity relative to its historical high-water mark.

If configured drawdown is exceeded:
- Stop new trades.
- Apply the configured emergency position policy.
- Alert the user.
- Require manual review.

## E. Exposure limits

The risk engine must enforce:
- Maximum exposure per token.
- Maximum total open exposure.
- Maximum number of concurrent positions.
- Maximum exposure to correlated tokens.
- Maximum exposure to a single wallet signal.
- Maximum daily turnover.

## F. Global kill switch

The user must be able to disable new trading immediately.

Automatic kill-switch conditions should include:
- Daily loss limit reached.
- Portfolio drawdown limit reached.
- Repeated execution failures.
- Price-feed failure.
- RPC outage.
- Inconsistent position accounting.
- Abnormal slippage.
- Unresolved transaction state.
- Critical data-integrity failure.

The kill switch must remain effective even if the AI or Telegram interface is unavailable.

## G. Risk reality

No stop-loss mechanism guarantees a maximum loss in an illiquid or rapidly collapsing meme coin.

MI must therefore:
- Never risk the entire trading balance on one position.
- Maintain conservative liquidity requirements.
- Avoid averaging down by default.
- Use a separate trading wallet.
- Never expose private keys or seed phrases.
- Keep essential personal funds outside the trading wallet.

# 8. STRATEGY HEALTH AND EDGE DECAY DETECTION

MI must know when its strategy stops working.

This is a defining feature of the product.

### Indicators to monitor

- Falling win rate.
- Falling profit factor.
- Increasing average loss.
- Increasing maximum drawdown.
- Declining average return.
- Increasing slippage.
- Increasing execution delays.
- Poorer entry prices.
- Reduced liquidity.
- Changing wallet behaviour.
- Deteriorating performance by market regime.

### Strategy health states

**HEALTHY:** Performance is within validated expectations.

**WARNING:** Performance is deteriorating.

**DEGRADED:** Evidence suggests the strategy is losing its edge.

**PAUSED:** New trades are blocked pending review.

**RETIRED:** Strategy is no longer suitable for use.

### Required behaviour

- Monitor rolling performance windows.
- Compare live results with backtest expectations.
- Compare results with a suitable benchmark.
- Account for fees and slippage.
- Separate performance by strategy and market regime.
- Detect changes in wallet behaviour.
- Retain historical strategy versions.
- Never silently change trading rules.

Strategy changes must be tested and versioned before deployment.

# 9. BACKTESTING AND PAPER TRADING

MI must not move directly from development into live trading.

## Historical backtesting

The backtesting engine must simulate:
- Wallet discovery.
- Wallet entry and exit signals.
- Token availability at historical timestamps.
- Historical liquidity.
- Price movements.
- Trading fees.
- Priority fees.
- Slippage.
- Execution latency.
- Failed transactions.
- Unavailable exit routes.
- Partial exits.
- Unsellable positions.

It must avoid look-ahead bias and data leakage.

### Required evaluation metrics

- Net profit and loss.
- Return on capital.
- Maximum drawdown.
- Win rate.
- Profit factor.
- Average win.
- Average loss.
- Expectancy.
- Risk-adjusted return.
- Trading frequency.
- Fees as a percentage of returns.
- Slippage impact.
- Performance by market regime.

Testing must include out-of-sample periods and walk-forward validation.

## Paper trading

Paper trading should run against live market data without submitting real transactions.

It must record:
- Proposed entry.
- Actual available quote.
- Simulated entry.
- Simulated exit.
- Price movement.
- Fees.
- Estimated slippage.
- Stop-loss behaviour.
- Execution delay.
- Final simulated PnL.

Paper trading should be long enough to observe a meaningful number of independent trades across different conditions.

A profitable backtest alone is not sufficient evidence for live deployment.

# 10. AI AND MACHINE LEARNING REQUIREMENTS

AI should enhance MI's intelligence, not replace sound trading and risk engineering.

### Initial AI applications

- Wallet behaviour classification.
- Trading-pattern discovery.
- Anomaly detection.
- Token activity analysis.
- Social information extraction.
- Market regime classification.
- Strategy performance explanations.
- Natural-language reporting.

### Potential future models

- Gradient-boosted models for structured trade features.
- Statistical models for wallet ranking.
- Clustering for wallet relationships.
- Time-series analysis for market behaviour.
- Classification models for opportunity filtering.

### LLM integration

An LLM may:
- Explain why an alert was generated.
- Summarise wallet activity.
- Summarise token risks.
- Interpret public market discussions.
- Generate performance reports.
- Answer questions about MI's data.

An LLM must not:
- Override risk limits.
- Approve its own live trades.
- Invent missing market data.
- Treat social hype as verified evidence.
- Access private keys.
- Execute arbitrary transactions.

All trade decisions must be traceable to structured data and versioned rules or models.

# 11. TELEGRAM CONTROL CENTRE

Telegram is the primary user interface.

### Required commands

/start — Start MI.

/status — Current system health.

/wallets — View monitored wallets.

/topwallets — View ranked wallets.

/market — Current market overview.

/opportunities — View active opportunities.

/positions — View open positions.

/portfolio — Portfolio value and performance.

/pnl — Realised and unrealised performance.

/risk — Current risk configuration.

/limits — View configured trading limits.

/pause — Pause new entries.

/resume — Request reactivation after safety checks.

/kill — Immediately disable new trading.

/history — View past trades.

/strategy — View current strategy health.

/help — Command reference.

### Notifications

MI should notify the user when:
- A monitored wallet buys or sells.
- A new token qualifies for analysis.
- An opportunity becomes actionable.
- An opportunity expires.
- A proposed trade is awaiting approval.
- A trade executes.
- A stop loss triggers.
- An exit fails.
- A risk limit is reached.
- Strategy performance deteriorates.
- A critical monitoring service fails.

### Telegram security

- Restrict commands to authorised user IDs.
- Authenticate approvals.
- Expire approval requests.
- Prevent replayed approvals.
- Never expose secrets in messages.
- Log important commands.
- Require explicit confirmation for sensitive administrative actions.

# 12. DASHBOARD REQUIREMENTS

Telegram should be complemented by a web dashboard as the product matures.

### Dashboard sections

1. Overview.
2. Wallet intelligence.
3. Token discovery.
4. Active opportunities.
5. Open positions.
6. Trade history.
7. Portfolio performance.
8. Risk configuration.
9. Strategy health.
10. Market analytics.
11. System monitoring.
12. Audit logs.

The dashboard should provide charts for:
- Portfolio equity.
- Drawdown.
- Daily PnL.
- Wallet performance.
- Strategy performance.
- Trade distribution.
- Slippage.
- Execution quality.

# 13. TECHNICAL ARCHITECTURE

### Backend

- Python.
- FastAPI.
- Pydantic.
- SQLAlchemy.
- PostgreSQL.
- Redis.
- Background workers.
- Event-driven processing.

### Blockchain and data infrastructure

- Helius for Solana account and transaction data.
- Birdeye or equivalent market-data provider.
- Solana RPC infrastructure.
- Jupiter for swap routing.
- Relevant official launchpad and DEX data sources.

Provider selection must consider coverage, rate limits, historical data availability, cost and reliability.

### AI and analytics

- pandas / NumPy.
- scikit-learn.
- XGBoost when justified.
- Statistical analysis.
- OpenAI API for natural-language intelligence and reporting where useful.

### Telegram

- Python aiogram.
- Telegram Bot API.

### Frontend

- Next.js.
- React.
- TypeScript.
- Tailwind CSS.
- Charting library.

### Deployment

- Cloud-hosted backend.
- Managed PostgreSQL.
- Managed Redis.
- Background workers.
- Centralised logs.
- Monitoring and alerting.
- Automated backups.

The system must not depend on the developer's laptop being online.

# 14. DATABASE REQUIREMENTS

Initial core entities:

- users
- wallets
- wallet_clusters
- wallet_transactions
- tokens
- token_metadata
- venues
- pools
- swaps
- liquidity_snapshots
- holder_snapshots
- wallet_positions
- wallet_fills
- wallet_scores
- wallet_score_history
- opportunities
- opportunity_evidence
- strategies
- strategy_versions
- paper_trades
- live_trades
- trade_approvals
- portfolio_snapshots
- risk_profiles
- risk_events
- stop_loss_orders
- execution_attempts
- pnl_records
- social_mentions
- system_events
- audit_logs

### Data integrity requirements

- Store transaction signatures.
- Enforce idempotent event processing.
- Preserve historical snapshots.
- Track source and confidence of external data.
- Store timestamps consistently.
- Keep an audit trail of every decision.
- Separate paper trades from live trades.
- Separate strategy versions.
- Reconcile positions against on-chain balances.

# 15. SECURITY REQUIREMENTS

Security must be designed into MI from the beginning.

- Use a dedicated trading wallet.
- Keep trading capital separate from long-term holdings.
- Never request or store seed phrases.
- Avoid storing raw private keys.
- Use a secure signing architecture.
- Restrict signing permissions.
- Apply transaction-size limits.
- Validate token mint addresses.
- Validate destination accounts.
- Protect API credentials.
- Encrypt sensitive configuration.
- Use environment-based secrets.
- Implement authentication and access controls.
- Maintain audit logs.
- Use secure infrastructure and backups.

Where practical, signing should be isolated from the main application backend, with narrowly scoped permissions and withdrawal restrictions.

# 16. NON-FUNCTIONAL REQUIREMENTS

MI should be:

**Reliable:** Monitoring must recover from dropped connections and provider outages.

**Observable:** Every major service must expose health and failure information.

**Auditable:** Every signal, approval, decision and transaction must be traceable.

**Scalable:** Additional launchpads, DEXs and wallet sources should be integrable without rewriting the core.

**Efficient:** Avoid unnecessary model calls and expensive data subscriptions.

**Consistent:** Position accounting must reconcile against blockchain records.

**Secure:** No unauthorised person or model should be able to move funds.

**Resilient:** Critical risk controls must continue operating during partial service outages.

# 17. DEVELOPMENT ROADMAP

## PHASE 1 — FOUNDATION

Build:
- FastAPI application.
- PostgreSQL database.
- Redis and background workers.
- Helius integration.
- Solana transaction ingestion.
- Normalised wallet and token data models.
- Event deduplication.
- Initial Telegram bot.

Deliverable: MI can collect and store reliable Solana trading data.

## PHASE 2 — WALLET INTELLIGENCE

Build:
- Wallet discovery.
- Historical trade reconstruction.
- PnL accounting.
- Wallet performance metrics.
- Wallet ranking.
- Wallet clustering.
- Wallet monitoring.

Deliverable: MI can identify and track wallets based on reconstructed performance.

## PHASE 3 — TOKEN AND MARKET INTELLIGENCE

Build:
- Token discovery.
- Liquidity monitoring.
- Holder analysis.
- Token-risk checks.
- Cross-venue token tracking.
- Market activity monitoring.

Deliverable: MI can independently evaluate tokens and market conditions.

## PHASE 4 — OPPORTUNITY ENGINE

Build:
- Opportunity scoring.
- Independent wallet confirmation.
- Entry-timing analysis.
- Risk filtering.
- Opportunity expiry.
- Telegram alerts.

Deliverable: MI can produce evidence-backed trading candidates.

## PHASE 5 — BACKTESTING AND PAPER TRADING

Build:
- Historical replay.
- Execution simulation.
- Paper portfolio.
- Performance analytics.
- Strategy versioning.
- Edge-decay detection.

Deliverable: MI can demonstrate whether its strategies have a measurable edge.

## PHASE 6 — APPROVAL-BASED LIVE EXECUTION

Build:
- Telegram trade approvals.
- Jupiter integration.
- Dedicated wallet signing.
- Position monitoring.
- Stop-loss management.
- Daily loss protection.
- Portfolio drawdown controls.
- Kill switch.
- Execution reconciliation.

Deliverable: MI can execute individually approved trades under strict risk limits.

## PHASE 7 — ADAPTIVE INTELLIGENCE

Build:
- Strategy regime classification.
- Advanced wallet clustering.
- Predictive analytics.
- Strategy health monitoring.
- Dynamic opportunity filtering.
- Automated strategy suspension.
- Advanced performance reporting.

Deliverable: MI can identify deteriorating strategies and adapt within validated boundaries.

## PHASE 8 — CONTROLLED AUTOMATION

Only consider this phase after extensive paper trading and controlled live validation.

Potential capabilities:
- Automated execution for pre-approved strategy rules.
- Automated position management.
- Automated risk-based trade sizing.
- Automated strategy suspension.
- Automated reporting.

Human oversight and hard risk limits remain mandatory.

# 18. TESTING AND ACCEPTANCE CRITERIA

MI must not be considered production-ready merely because its Telegram commands work.

### Wallet intelligence acceptance

- Correctly reconstructs buys and sells.
- Handles partial exits.
- Accounts for transaction costs.
- Detects relevant transfers.
- Reconciles token balances.
- Avoids counting transfers as profits.
- Identifies incomplete or uncertain histories.

### Opportunity engine acceptance

- Every signal includes supporting evidence.
- Every signal has a timestamp.
- Expired signals cannot execute.
- Risk-rejected tokens cannot bypass filtering.
- Wallet clusters do not create false independent confirmation.

### Risk engine acceptance

- Per-trade limits are enforced.
- Daily loss limits block new entries.
- Drawdown limits block new entries.
- Position limits cannot be bypassed.
- Kill switch works independently of the AI engine.
- Failed exits generate immediate alerts.
- No failed transaction is recorded as a completed exit.

### Execution acceptance

- Approval is required.
- Duplicate approvals are idempotent.
- Stale quotes are rejected.
- Execution results are reconciled.
- Actual fees and slippage are recorded.
- Signing keys are not exposed to Telegram or the LLM.

### Strategy acceptance

- Backtests include realistic execution costs.
- No look-ahead bias.
- Out-of-sample validation is completed.
- Paper trades are recorded.
- Live and simulated performance are compared.
- Strategy deterioration can pause new entries.

# 19. SUCCESS METRICS

MI's performance must be measured using:

- Net realised PnL.
- Return on trading capital.
- Maximum drawdown.
- Profit factor.
- Expectancy per trade.
- Win rate.
- Average loss.
- Average win.
- Fees and slippage.
- Capital efficiency.
- Strategy stability.
- Performance across market regimes.
- Frequency of risk-limit breaches.
- Execution failure rate.

A high win rate alone is not success.

A strategy that wins frequently but occasionally loses most of its capital is unacceptable.

# 20. INITIAL OPERATING PRINCIPLES

1. Begin with one Solana ecosystem integration, initially Pump.fun and its relevant liquidity migration paths.
2. Expand venue coverage progressively.
3. Start with public wallet discovery and historical reconstruction.
4. Do not pay for multiple expensive data subscriptions before establishing actual requirements.
5. Do not use real funds during initial testing.
6. Run backtests and live paper trading.
7. Start live trading only with capital the operator can afford to lose.
8. Require approval for every live entry.
9. Automate protective position management after an approved entry.
10. Enforce daily and total loss limits.
11. Never allow the AI to override the risk engine.
12. Pause strategies when their edge deteriorates.
13. Keep MI separate from essential personal finances and career plans.

# 21. DEFINITION OF THE FINISHED PRODUCT

Meme Intelligence should ultimately be able to:

- Monitor the Solana meme coin ecosystem continuously.
- Discover profitable wallets based on actual trading histories.
- Identify emerging token opportunities.
- Understand wallet and token behaviour.
- Detect potentially coordinated activity.
- Evaluate liquidity and execution feasibility.
- Rank opportunities using measurable evidence.
- Explain why an opportunity qualifies.
- Present proposed trades through Telegram.
- Wait for human approval.
- Execute approved trades.
- Monitor open positions.
- Attempt protective exits.
- Enforce portfolio-level loss limits.
- Detect deteriorating strategy performance.
- Stop trading when conditions become unacceptable.
- Produce transparent performance reports.

**The ultimate objective is not to build a bot that buys every promising meme coin. It is to build a disciplined trading intelligence system that knows when to enter, when to exit, when to wait and, most importantly, when not to trade.**

---

**Final product principle: Protect capital. Prove the edge. Scale only what works.**