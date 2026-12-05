"""Daily loop. Signals use data up to day t-1. Sizing, checks and fills use day-t prices,
i.e. we assume a fill at the observed price with no slippage."""
import time
from dataclasses import dataclass, replace

from .agents import PortfolioAgent, RemediationAgent, ResearchAgent, RiskAgent, TraderAgent
from .compliance import ComplianceGate, breaches
from .ledger import Account
from .newsfeed import NewsAgent, day_news


@dataclass
class Result:
    accounts: dict
    journal: list
    rejections: dict
    nav_history: dict      # client_id -> [nav per day]
    open_breaches: list    # (day, client_id, key) still open after that day's trading
    day_seconds: list
    orders_proposed: int
    detected_breach_days: int  # account-days breached before remediation ran
    decisions: list            # one record per proposed order, with the inputs behind it
    gate: ComplianceGate       # final turnover state, used to preview the next session
    news: list                 # simulated stories, in publication order
    breach_log: list           # (day, client_id, [keys]) found before remediation
    views: dict                # latest strategy-agent opinions (empty without an advisor)
    engine: object             # final agent state, so a live session can continue from it


class Engine:
    """All agent state. step() processes one session; history and live mode share it."""

    def __init__(self, instruments, mandates, rebalance_every=21, gate_class=ComplianceGate,
                 use_news=True, advisor=None):
        self.instruments, self.rebalance_every = instruments, rebalance_every
        self.use_news, self.advisor = use_news, advisor
        self.research, self.risk = ResearchAgent(), RiskAgent()
        self.portfolio, self.trader = PortfolioAgent(instruments), TraderAgent(instruments)
        self.remediation = RemediationAgent(instruments)
        self.gate = gate_class(instruments)
        self.ids = sorted(m.client_id for m in mandates)
        self.book = {m.client_id: m for m in mandates}
        if len(self.book) != len(mandates):
            raise ValueError("duplicate client_id")
        self.accounts = {c: Account(self.book[c].initial_cash) for c in self.ids}
        self.nav_history = {c: [] for c in self.ids}
        self.open_breaches, self.day_seconds = [], []
        self.proposed = self.detected = 0
        self.decisions, self.breach_log = [], []
        self.news = NewsAgent()
        self.views = {}
        self.day, self.previous = 0, None

    def _submit(self, order, account, mandate, quotes, context):
        gate = self.gate
        self.proposed += 1
        fill = gate.submit(order, account, mandate, quotes)
        filled = fill.qty if fill else 0
        blocked = None
        if filled < order.qty:  # evaluated on the post-trade state: what stops the rest
            rest = replace(order, qty=order.qty - filled)
            blocked = gate.check(rest, account, mandate, quotes) or "clipped"
        self.decisions.append(dict(
            day=gate.day, client=mandate.client_id, id=order.instrument_id, side=order.side,
            asked=order.qty, filled=filled, kind=order.reason, blocked=blocked, **context))

    def step(self, quotes):
        started = time.perf_counter()
        day, instruments, ids = self.day, self.instruments, self.ids
        rebalance = day % self.rebalance_every == 0
        self.gate.start_day(day)
        scores = self.research.scores()  # yesterday's information
        mood = self.news.sentiment(day) if self.use_news else {}
        if self.advisor and day and rebalance:
            known = {i: q.rating for i, q in self.previous.items()}  # no look-ahead
            self.views = self.advisor.views(day, instruments, known, scores, mood)
        views = self.views
        # Rotate priority so no client always gets first call on shared liquidity.
        offset = day % len(ids) if ids else 0
        for cid in ids[offset:] + ids[:offset]:
            mandate, account = self.book[cid], self.accounts[cid]
            found = breaches(account, quotes, instruments, mandate)
            self.detected += bool(found)
            if found:
                self.breach_log.append((day, cid, [f"{k} {n}".strip() for k, n in found]))
            for order in self.remediation.orders(mandate, account, quotes):
                self._submit(order, account, mandate, quotes,
                             dict(breaches=[f"{k} {n}".strip() for k, n in found]))
            scale = self.risk.scale(cid, account.nav(quotes))
            if rebalance:
                weights = self.portfolio.targets(mandate, quotes, scores, scale,
                                                 account.holdings, mood, views)
                for order in self.trader.orders(cid, account, quotes, weights, mood, views):
                    iid = order.instrument_id
                    self._submit(order, account, mandate, quotes, dict(
                        target=round(weights.get(iid, 0.0), 4),
                        signal=round(scores.get(iid, (0.0, 0.0))[0], 3),
                        risk_scale=scale, rating=quotes[iid].rating,
                        news=round(mood.get(iid, (0.0, []))[0], 2),
                        headlines=mood.get(iid, (0.0, []))[1],
                        llm_view=views.get(iid, (0.0, ""))[0],
                        llm_reason=views.get(iid, (0.0, ""))[1]))
        for cid in ids:
            self.nav_history[cid].append(self.accounts[cid].nav(quotes))
            self.open_breaches += [
                (day, cid, k) for k in breaches(self.accounts[cid], quotes, instruments,
                                                self.book[cid])]
        self.research.observe(quotes)
        if day:  # published after the close: visible from tomorrow
            self.news.publish(day_news(day, self.previous, quotes, instruments))
        self.previous = quotes
        self.day += 1
        self.day_seconds.append(time.perf_counter() - started)


def simulate(market, mandates, rebalance_every=21, gate_class=ComplianceGate, use_news=True,
             advisor=None):
    engine = Engine(market.instruments, mandates, rebalance_every, gate_class, use_news, advisor)
    for quotes in market.days:
        engine.step(quotes)
    return Result(engine.accounts, engine.gate.journal, dict(engine.gate.rejections),
                  engine.nav_history, engine.open_breaches, engine.day_seconds,
                  engine.proposed, engine.detected, engine.decisions, engine.gate,
                  engine.news.stories, engine.breach_log, engine.views, engine)
