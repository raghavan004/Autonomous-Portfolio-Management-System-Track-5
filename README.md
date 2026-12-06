# ◆ Portfolio Desk
### A compliance-first, multi-agent autonomous portfolio management prototype

**Yubi Campus Challenge · Problem 5** · 50 clients · 60 instruments · 2 simulated years + live mode

`Python 3.12+` · `Zero runtime dependencies` · `115 tests` · `Gemini LLM agents (optional)`

> **LLMs reason. Code enforces.** Every order, whether from a rule agent or a user, passes the
> same deterministic compliance gate. LLM views can only rank or block; they never place trades.

![Admin console](yubi-challenge-/docs/admin.png)

## 🚀 Get started

**1. Get the code and enter the project folder** (the folder that contains `src`, `Makefile` and `Dockerfile`):

    git clone <THIS_REPO_URL>
    cd <repo-name>/yubi-challenge-

Needs **Python 3.12+** (and `make` on Mac/Linux; Docker is optional).

**2. Run it (one command)**

    make run                  # two-year run + independent audit + HTML report
    make docker-run           # same, in a container

**3. Open the dashboard**

| Goal | Mac / Linux | Windows PowerShell |
|---|---|---|
| Dashboard | `make dashboard` | `$env:PYTHONPATH="src"` then `python -m pms.webapp` |
| Core run | `make run` | `python -m pms` |

Open **http://localhost:8000**. Users: `admin`, `C000`–`C049`; passwords are generated into
`out/credentials.txt`.

**4. Turn on the Gemini agents (use your own key)**

The app works fully without a key (rule agents only). To add the Gemini analyst, risk critic and
assistant, create your own key and set it **in your
terminal only**, before starting the dashboard. Never put it in a file or commit it.

| | Mac / Linux | Windows PowerShell |
|---|---|---|
| Set key | `export GEMINI_API_KEY="your-key"` | `$env:GEMINI_API_KEY="your-key"` |
| Test it | `PYTHONPATH=src python3 -m pms.llm` | `$env:PYTHONPATH="src"` then `python -m pms.llm` |
| Start | `make dashboard` | `python -m pms.webapp` |

A working key prints `OK: <model> replied ...`. The dashboard then shows **Gemini agents: ON**.
Tip: start without `--llm` for a fast launch; the live committee and the Ask Gemini tab use the key
on demand. `--llm` also adds Gemini views to the two-year run, which takes longer to start.

Docker dashboard:
`docker run --rm --name desk -p 8000:8000 -e GEMINI_API_KEY pms python -m pms.webapp --host 0.0.0.0`
(after `make docker-run` has built it; passwords: `docker exec desk cat out/credentials.txt`).

## 👥 Try both accounts

Run the dashboard, open **http://localhost:8000** and sign in twice. Passwords are in
`out/credentials.txt`.

| Sign in as | What to check |
|---|---|
| **`admin`** | All 50 clients, drill-down into any of them, live market controls, market replay, system status and logs |
| **A client, e.g. `C000`** | Only that client's data: summary, TWRR/XIRR, holdings, trades, decisions, compliance, trade desk, outlook, simulator, report |

Log out between the two, or use a private window for the second.

## ✨ Features

| Area | What you get |
|---|---|
| 📊 **Performance** | Net capital, current value, net / realised / unrealised profit, fees, **TWRR**, **XIRR**, drawdown, 21-day period returns, profit by instrument, estimated accrued coupon |
| 💼 **Holdings & positions** | Units, price, cost basis, value, open P&L, weight, 21-day move, 52-week sparkline, rating; asset and sector donuts |
| ⚡ **Live market** | Simulated prices every 3/5/10 s, autonomous trading, order tape, news wire, running audit; pause / resume / restart |
| 📈 **Market replay** | All 60 instruments, 52-week or 2-year charts, highs/lows, trade markers, scenario bands |
| 🧾 **Trades** | Every fill with price, fee, realised P&L, cash and units after; CSV export |
| 🧠 **Decisions** | Colour-coded reason cards with agent discussion; filters and search |
| 🛡️ **Compliance** | Limit usage and headroom, breach-by-breach report, actions taken, mitigation advice, cut/refused orders |
| 🛒 **Paper trade desk** | Buy/sell with pre-trade preview: before/after, every rule, agent opinions, outlook, shocks |
| 🔮 **Outlook** | 63-day bootstrap range with walk-forward check, likely next trades, preset shocks |
| 🧪 **Event simulator** | Invent a crash or downgrade and compare decisions |
| 📰 **News** | Simulated issuer news driving sentiment; optional real sector headlines (`--news`, display only) |
| 🤖 **Gemini** | Analyst + risk-critic committee, client Q&A assistant |
| 📄 **Reports** | Printable full client report, static HTML report, JSON summary |
| 🔐 **Platform** | Role-based logins, salted hashes, lockout, activity log, cache and queue |

| | |
|---|---|
| ![Live](yubi-challenge-/docs/live.png) | ![Performance](yubi-challenge-/docs/performance.png) |
| ![Trade desk](yubi-challenge-/docs/tradedesk.png) | ![Decisions](yubi-challenge-/docs/decisions.png) |

## 🧩 Multi-agent architecture

```mermaid
flowchart LR
  M[Market + news] --> R[Research] & N[News] & K[Risk]
  R & N & K --> P[Portfolio] --> T[Trader] --> G{Compliance gate}
  B[Remediation] --> G
  A1[Gemini analyst] --> A2[Gemini risk critic] -. cautious views .-> P
  U[User paper trade] --> G
  G --> L[(Ledger)] --> J[(Journal)] --> X[Independent auditor]
  L --> D[Cache + queue] --> UI[Dashboard]
  UI <--> Q[Gemini assistant]
```

**Deliberation before a decision**

1. Research scores momentum against volatility.
2. News weighs decaying sentiment.
3. Risk sets the budget from drawdown.
4. In live mode, the Gemini analyst proposes and the critic challenges; the cautious view wins.
5. Portfolio sets targets; Trader drafts orders.
6. Compliance approves, clips or refuses.
7. Auditor re-verifies fills.

Agents are components coordinated by one engine. The dashboard's discussion view is built from
the values each recorded; the Gemini analyst and critic exchange actual model messages.

## 📜 Rules

| Profile | Max rating (1 safest) | Avg risk | Min cash | Issuer | Sector | Equity | Corp debt | 21-day turnover |
|---|---|---|---|---|---|---|---|---|
| Conservative | 2 | 1.40 | 8% | 8% | 18% | 0% | 40% | 40% |
| Moderate | 4 | 2.50 | 5% | 10% | 25% | 45% | 50% | 60% |
| Aggressive | 5 | 3.60 | 2% | 12% | 30% | 85% | 50% | 80% |

Government securities may be 100% and are exempt from issuer and sector caps. Some clients also
ban sectors or issuers. For everyone: long only, no overdraft, whole lots, 10% of average daily
volume shared across accounts, no trading in halted names, 10 bps fee.

**Breach handling:** targets sit at 90% of caps → every order is pre-checked → accounts are
checked each session → Remediation sells unsuitable, then riskiest holdings → anything that
cannot trade stays logged until it can.

## 🗂️ Code map

| Module | Role |
|---|---|
| `orchestrator.py` | one engine for historical and live sessions |
| `agents.py`, `newsfeed.py` | rule agents and simulated news |
| `compliance.py`, `ledger.py`, `audit.py` | gate, accounts, independent verification |
| `llm.py`, `committee.py` | Gemini client, strategy, committee, assistant |
| `live.py`, `sandbox.py` | live market and paper trading |
| `performance.py`, `insights.py` | returns, reports, forecasts, scenarios |
| `webapp.py`, `store.py`, `cache.py`, `web/` | server, JSON store, LRU + queue, UI |
| `market.py`, `data_io.py` | seeded market; validated CSV/JSON input |

## ✅ Test and benchmark

    python -m venv .venv && . .venv/bin/activate
    pip install --require-hashes -r requirements-dev.txt
    make test && make bench

Your own data: `python -m pms --export data` writes the format; `python -m pms --data data` runs it.

## 🔬 Gemini details

The committee meets every 20 live sessions or on request (at most 15 per server run); account
data sent to Google is simulated. `--llm` also adds a strategy view to the two-year run, one call
per rebalance, cached in `llm_cache.json` for replay. Failures fall back to rules. Set
`GEMINI_MODEL` to change the model. Automated tests use a stand-in model. Never commit a key.

## 🧭 Prototype scope

**Works without internet.** The app runs locally on simulated data. The only outside calls are the
optional Gemini LLM requests (and sector headlines, only if you start it with `--news`).

**Security today:** per-client logins, salted password hashes, role-based access, temporary
lockout and an activity log.

**Needed before real use, to be added:** multi-factor authentication (MFA), HTTPS/TLS, password
change and reset, a managed secrets store and a production database.

**Simulation limits**

- Market, prices and trading news are simulated; fills occur at the simulated price.
- Asset classes: equity, corporate debt, government securities.
- Coupon income is an informational estimate, not paid into cash. No external cash flows.
- "No active breaches" refers to trades; market moves can breach and are repaired and reported.
- Local demo only; not for production or real money.
