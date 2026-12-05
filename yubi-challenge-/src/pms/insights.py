"""Read-only analytics for the dashboard. Nothing here can change the simulation."""
import copy
import math
import random

from .agents import PortfolioAgent, RemediationAgent, ResearchAgent, RiskAgent, TraderAgent
from .compliance import breaches
from .domain import Quote
from .ledger import Account
from .newsfeed import NewsAgent, story

HORIZON, BLOCK, LOOKBACK = 63, 5, 252


def market_events(market):
    """Downgrades, halts and large one-day moves observed in the data."""
    events = []
    for day in range(1, len(market.days)):
        for iid, q in market.days[day].items():
            old = market.days[day - 1][iid]
            move = q.price / old.price - 1
            if q.rating != old.rating:
                word = "downgraded" if q.rating > old.rating else "upgraded"
                events.append(dict(day=day, id=iid, type=word,
                                   text=f"risk rating {old.rating} to {q.rating}"))
            if q.tradable != old.tradable:
                word = "resumed" if q.tradable else "halted"
                events.append(dict(day=day, id=iid, type=word, text=f"trading {word}"))
            if abs(move) >= 0.08:
                events.append(dict(day=day, id=iid, type="price move",
                                   text=f"price {move:+.1%} in one day"))
    return events


def next_trades(market, mandate, result, quotes=None, extra_news=()):
    """What the agents would propose next session, optionally under hypothetical conditions."""
    quotes, instruments = quotes or market.days[-1], market.instruments
    news = NewsAgent()
    news.publish(result.news + list(extra_news))
    mood = news.sentiment(len(market.days))
    account = copy.deepcopy(result.accounts[mandate.client_id])
    gate = copy.deepcopy(result.gate)
    gate.start_day(len(market.days))
    research = ResearchAgent()
    for day in market.days:
        research.observe(day)
    risk = RiskAgent()
    for nav in result.nav_history[mandate.client_id]:
        scale = risk.scale(mandate.client_id, nav)
    weights = PortfolioAgent(instruments).targets(mandate, quotes, research.scores(), scale,
                                                  account.holdings, mood, result.views)
    proposals = RemediationAgent(instruments).orders(mandate, account, quotes)
    proposals += TraderAgent(instruments).orders(mandate.client_id, account, quotes, weights, mood, result.views)
    out = []
    for order in proposals:
        fill = gate.submit(order, account, mandate, quotes)
        if fill:
            out.append(dict(id=order.instrument_id, side=order.side, qty=fill.qty,
                            value=fill.qty * fill.price, kind=order.reason,
                            target=round(weights.get(order.instrument_id, 0.0), 4)))
    due_in = -len(market.days) % 21
    return dict(sessions_until_rebalance=due_in, risk_scale=scale, orders=out)


def _paths(daily, rng, n):
    """Moving-block bootstrap of HORIZON-day growth paths."""
    paths = []
    for _ in range(n):
        value, path = 1.0, []
        while len(path) < HORIZON:
            start = rng.randrange(0, len(daily) - BLOCK + 1)
            for r in daily[start:start + BLOCK]:
                value *= 1 + r
                path.append(value)
        paths.append(path[:HORIZON])
    return paths


def _returns(market, account, day):
    """Daily returns today's mix would have had over the trailing window."""
    quotes = market.days[day]
    nav = account.nav(quotes)
    weights = {i: q * quotes[i].price / nav for i, q in account.holdings.items()}
    return [sum(w * (market.days[d][i].price / market.days[d - 1][i].price - 1)
                for i, w in weights.items())
            for d in range(max(1, day - LOOKBACK + 1), day + 1)]


def _quantile(values, p):
    s = sorted(values)
    return s[min(int(p * len(s)), len(s) - 1)]


def forecast(market, account, seed=0, n=500):
    """Scenario range, not a prediction. Includes a check of how often it was right."""
    last = len(market.days) - 1
    if last < BLOCK + 1:
        return None
    nav = account.nav(market.days[last])
    paths = _paths(_returns(market, account, last), random.Random(seed), n)
    bands = {f"p{int(p * 100)}": [round(nav * _quantile([x[t] for x in paths], p))
                                  for t in range(HORIZON)]
             for p in (0.05, 0.5, 0.95)}
    # Walk-forward: did the 90% band built then contain what that same mix did next?
    hits = trials = 0
    for day in range(126, last - HORIZON + 1, HORIZON):
        past = _paths(_returns(market, account, day), random.Random(seed + day), 200)
        ends = [p[-1] for p in past]
        realised = math.prod(1 + r for r in _returns(market, account, day + HORIZON)[-HORIZON:])
        hits += _quantile(ends, 0.05) <= realised <= _quantile(ends, 0.95)
        trials += 1
    return dict(horizon=HORIZON, backtest_hits=hits, backtest_trials=trials, **bands)


def _shock(market, target, price_pct, downgrade):
    if not -90 <= price_pct <= 100 or not 0 <= downgrade <= 4:
        raise ValueError("price_pct must be -90..100 and downgrade 0..4")
    quotes = market.days[-1]
    hit = {i for i, ins in market.instruments.items()
           if target in (i, ins.sector, ins.issuer, ins.asset_class, "ALL")}
    if not hit:
        raise ValueError("unknown target")
    shocked = {i: (Quote(max(1, round(q.price * (1 + price_pct / 100))),
                         min(5, q.rating + downgrade), q.tradable) if i in hit else q)
               for i, q in quotes.items()}
    return hit, shocked


def simulate_event(market, mandate, result, target, price_pct=0.0, downgrade=0):
    """Invent a news event and compare the agents' decisions with and without it."""
    hit, shocked = _shock(market, target, price_pct, downgrade)
    day, rng = len(market.days) - 1, random.Random(0)
    kind = "downgrade" if downgrade else "crash" if price_pct < 0 else "rally"
    stories = [story(day, i, market.instruments[i], kind, rng) for i in sorted(hit)
               if price_pct or downgrade]
    before = next_trades(market, mandate, result)["orders"]
    after = next_trades(market, mandate, result, shocked, stories)["orders"]
    return dict(headlines=[s["headline"] for s in stories[:5]], before=before, after=after,
                impact=stress(market, mandate, result.accounts[mandate.client_id],
                              target, price_pct, downgrade))


SCENARIOS = (("Market -10%", "ALL", -10, 0), ("Market -30%", "ALL", -30, 0),
             ("Equity -20%", "EQUITY", -20, 0), ("Corporate debt downgraded 1", "CORP_DEBT", -3, 1),
             ("Equity downgraded 2", "EQUITY", -15, 2), ("Everything: -30%, 4 notches", "ALL", -30, 4),
             ("Equity +20%", "EQUITY", 20, 0))


def scenario_matrix(market, mandate, account):
    out = []
    for name, target, price, down in SCENARIOS:
        r = stress(market, mandate, account, target, price, down)
        out.append(dict(name=name, change=r["nav_after"] / r["nav_before"] - 1,
                        breaches=len(r["breaches"]), sells=len(r["sells"]),
                        sell_value=sum(s["value"] for s in r["sells"])))
    return out


def stress(market, mandate, account, target, price_pct=0.0, downgrade=0):
    """Apply a hypothetical shock to a sector or instrument and report the effect."""
    instruments, quotes = market.instruments, market.days[-1]
    hit, shocked = _shock(market, target, price_pct, downgrade)
    trial = Account(account.cash, dict(account.holdings))
    before, after = trial.nav(quotes), trial.nav(shocked)
    return dict(
        nav_before=before, nav_after=after,
        affected=sorted(i for i in hit if i in account.holdings),
        breaches=[f"{k} {n}".strip() for k, n in breaches(trial, shocked, instruments, mandate)],
        sells=[dict(id=o.instrument_id, qty=o.qty, value=o.qty * shocked[o.instrument_id].price)
               for o in RemediationAgent(instruments).orders(mandate, trial, shocked)])
