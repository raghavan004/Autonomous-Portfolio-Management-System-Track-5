# Submission Header: Problem 5, Autonomous Portfolio Management System

- Candidate Name: Raghavan R
- Institution & Roll Identifier: VIT Chennai - 23BCE1110
- GitHub Repository Link: https://github.com/raghavan004/Autonomous-Portfolio-Management-System-Track-5/
- Target Commit Hash: a70de5d8c8c9b374346822a43acb3a60a0c50bda

## 1. Problem Definition
Manage 50 mandates over two simulated years with zero non-compliant or unsuitable trades, repairing market-driven breaches. **Portfolio Desk** is a compliance-first, multi-agent prototype on simulated data, offline-capable, with optional Gemini agents.

## 2. Solution Approach with Use Case
1. `make run` simulates two years for 50 accounts, audits every fill and writes a report.
2. **Admin** supervises all accounts, the live market, system health and logs.
3. **Each client** signs in to their own account: performance, holdings, trades, decisions, compliance, outlook, simulator, paper trading, assistant.

**Agents deliberate before every decision:** Research (momentum vs volatility) → News (decaying sentiment) → Risk (drawdown budget) → Portfolio (targets) → Trader (orders) → Compliance (approve, clip, refuse) → independent Auditor. Remediation repairs breaches. In live mode a **Gemini analyst** proposes, a **Gemini risk critic** challenges, and the cautious view wins; a **Gemini assistant** answers client questions from that client's facts.

Rationale: **LLMs reason, code enforces.** Models improve ranking and explanation; one deterministic gate guarantees compliance, keeps rule runs replayable and works with no key.

## 3. User Interface Design
- **Returns:** net capital, net/realised/unrealised profit, fees, **TWRR**, **XIRR**, drawdown, period returns, profit by instrument, coupon estimate.
- **Positions:** units, cost, value, open P&L, weights, ratings, sparklines, allocation charts.
- **Live market:** moving prices, autonomous orders, news wire, running audit, controls.
- **Explainability:** colour-coded decision cards, agent discussion, reasons, breach reports with mitigation.
- **Trade desk:** buy or sell with before/after, every rule check, agent opinions and shock outcomes.
- 52-week/two-year replay of 60 instruments, forecasts, event simulator, CSV, printable report.

## 4. System Architecture & Technical Approach
With NAV = cash + sum(quantity*price), every limit is `used * 10000 <= limit_bps * NAV` for asset class, sector, issuer and weighted risk. Integer paise make boundaries exact.

- One engine serves historical and live sessions.
- Binary search sizes the largest compliant order; block bootstrap builds forecast ranges.
- Immutable messages; append-only journal.
- **LRU cache**, **background warm-up queue**, request coalescing and a threaded server keep views instant.
- Batched, validated, cached LLM calls with model fallback.
- Atomic JSON store; pure standard library, so containers start reliably.

**Rules:** per-profile rating, risk, cash, concentration, asset-class and turnover limits; exclusions, lots, liquidity, halts.

**Security:** role-based access, salted hashes, lockout, activity log; MFA and TLS planned.

## 5. Invariants, Concurrency & Edge Conditions
Long only; no overdraft; no unsuitable buy; no trade creating or worsening a breach; liquidity and turnover caps; no look-ahead; deterministic replay. Rotating priority shares liquidity fairly; locks protect live state.

**AI compliance controls**
- Models never place orders; views pass through the same gate.
- Replies are untrusted: strict JSON, unknown instruments dropped, scores clipped to -1..1.
- Headlines and questions are data, resisting prompt injection; the critic can only lower views.
- Failures fall back to rules.
- The assistant sees only the signed-in client's facts; questions are logged.

115 tests cover exact boundaries, halts, mass downgrades, hostile orders and model replies, forged journals, access isolation, cache concurrency and profit reconciliation.

## 6. Empirical Benchmarks & Performance Metrics
Python 3.13, 2 vCPU Xeon 2.1 GHz, synthetic data, rule agents.

| Measure | Result |
|---|---|
| 50 accounts, 504 sessions | 1.5 s; p50 2.3 ms, p99 18 ms |
| 500 accounts | 12.6 s |
| 100 seeds, 611,184 fills | **0 audit violations** |
| Market breaches resolved same day | 99.1% of 29,456 account-days |
| Open at final day | 0 |
| Gate removed (ablation) | 850 violations |
| Client view, cold / cached | 104 ms / under 0.1 ms |

## 7. Trade-Off Analysis & Scalability Limits
Trade-offs: in-memory state buys speed; rule-first decisions buy replayability. 10x accounts costs about 8x runtime, so execution order and shared liquidity (28,173 orders cut or refused) are the first bottlenecks.

**Scale-out architecture**
- Account-partitioned workers; central liquidity reservation with pro-rata netting.
- Message broker between agents, idempotent order IDs.
- **Multiple LLMs:** model router, parallel specialist agents, small models for triage and strong ones for critique, shared prompt cache, per-provider limits and fallback.
- Transactional database, distributed cache.

## 8. AI Assistance Audit Log
**Tools:** Development and Test Case Executions by Claude(Anthropic).

**Runtime agents:** deterministic rule-based agents (Research, News, Risk, Portfolio, Trader, Remediation, Compliance, Auditor) and Gemini LLM agents (analyst, risk critic, assistant), all bounded by the compliance gate.

**Flaw:** Claude's first allocator ranked all asset classes together, crowding out equity (about 2% held). **Diagnosis:** implausibly low drawdown prompted an allocation check. **Fix:** per-class risk sleeves, a holding preference to curb churn, and a regression test.