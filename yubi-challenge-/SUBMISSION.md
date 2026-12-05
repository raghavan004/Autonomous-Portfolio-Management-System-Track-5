# Submission Header: Problem 5, Autonomous Portfolio Management System

- Candidate Name: TODO
- Institution & Roll Identifier: TODO
- GitHub Repository Link: TODO
- Target Commit Hash: TODO

## 1. Problem Definition
Run 50 client mandates autonomously over two years with no compliance-breaching or unsuitable trade, repairing market-driven breaches. **Portfolio Desk** is a compliance-first prototype.

## 2. Solution Approach with Use Case
1. Load or generate mandates and market data.
2. One command runs two years and audits it.
3. Admins and clients log in to analyse, simulate, paper trade and watch live trading.

**Deliberation before decisions:** Research (momentum) → News (sentiment) → Risk (drawdown budget) → Portfolio (targets) → Trader (orders) → Compliance (approve, clip, refuse) → Auditor. Remediation repairs breaches. In live mode, a **Gemini analyst** proposes, a **Gemini risk critic** challenges, and the cautious view wins. A **Gemini assistant** answers client questions.

Trade-off: **LLMs reason, code enforces**; models can never bypass limits. Rules give replayability and work without a key.

## 3. User Interface Design
- **Returns:** net capital, profit, TWRR, XIRR, drawdown, period returns, coupon estimate.
- **Positions:** units, cost, value, open P&L, weights, allocation charts.
- **Live:** moving prices, autonomous orders, news, audit status.
- **Explainability:** agent discussion, reason cards, breach reports and mitigation.
- **Trade desk:** before/after, rule checks, agent opinions, shocks.
- Market replay, forecasts, event simulator, CSV, printable report, admin console.

## 4. System Architecture & Technical Approach
With NAV = cash + sum(quantity*price): `used * 10000 <= limit_bps * NAV` for asset class, sector, issuer and weighted risk. Integer paise gives exact boundaries.

- One engine serves historical and live sessions.
- Binary search sizes orders; block bootstrap forecasts ranges.
- Sparse dictionaries, immutable messages, append-only journal.
- **LRU cache**, **background warm-up queue**, request coalescing, threaded server.
- LLM calls: batched, validated, reply-cached strategy; background committee; model fallback.
- Atomic JSON store, salted hashes, activity log; pure standard library.

## 5. Invariants, Concurrency & Edge Conditions
Long only; no overdraft; no unsuitable buy; no buy creating or worsening a breach; shared liquidity and turnover caps; no look-ahead; deterministic rule replay. Rotating priority gives fairness; locks protect live and paper state.

115 tests: exact boundaries, halts, mass downgrades, hostile orders and model replies, forged journals, malformed data, access isolation, cache concurrency, profit reconciliation.

## 6. Empirical Benchmarks & Performance Metrics
Python 3.13, 2 vCPU Intel Xeon 2.1 GHz, synthetic data, rule agents.

| Measure | Result |
|---|---|
| 50 accounts, 504 sessions | 1.5 s; p50 2.3 ms, p99 18 ms |
| 500 accounts | 12.6 s |
| 100 seeds, 611,184 fills | **0 audit violations** |
| Market breaches resolved same day | 99.1% of 29,456 account-days |
| Open at final day | 0 |
| Gate removed (ablation) | 850 violations |
| Client view, cold / cached | 104 ms / under 0.1 ms |
| 90% forecast range coverage | 86%, overlapping samples |

## 7. Trade-Off Analysis & Scalability Limits
10x accounts costs about 8x runtime. At that scale, sequential execution and shared liquidity (28,173 orders cut or refused) are the bottlenecks. Memory buys speed through in-memory journals and views.

**Scale-out roadmap**
- Account-partitioned workers; central liquidity reservation and order netting.
- Message broker between agents with idempotent order IDs.
- **Multiple LLMs:** a model router, parallel specialist agents, cheap models for triage and stronger ones for critique, shared prompt cache, per-provider rate limits and fallback.
- Transactional database, distributed cache, TLS.

## 8. AI Assistance Audit Log
Claude (Anthropic) wrote code, tests and documentation; Gemini is a runtime component.

**Flaw:** the first allocator ranked all asset classes together, crowding out equity (about 2% held). **Diagnosis:** implausibly low drawdown prompted an allocation check. **Fix:** per-class risk sleeves, a holding preference to curb churn, and a regression test.
