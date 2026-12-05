"""Live simulated market: new prices keep arriving and the same agents keep trading.

It continues from a COPY of the finished two-year run, so that run never changes.
Time only advances while somebody is watching (a request arrives), one session per tick.
"""
import copy
import threading
import time

from .audit import audit
from .committee import market_table
from .compliance import breaches
from .llm import LLMError
from .market import Market, MarketStream

REBALANCE_EVERY, AUDIT_EVERY, MAX_TICKS, SPARK = 5, 10, 1000, 80
INTERVALS = (3, 5, 10)
MEET_EVERY, MAX_MEETINGS, MAX_FAILURES = 20, 15, 3  # protects a free API quota


class LiveMarket:
    def __init__(self, market, result, seed, interval=5, clock=time.monotonic, committee=None):
        self.market, self.result, self.seed, self.clock = market, result, seed, clock
        self.lock = threading.Lock()
        self.interval, self.running = interval, True
        self.committee, self.meeting = committee, None
        self.meetings = self.failures = self.generation = 0
        self._reset()

    def _reset(self):
        stream = MarketStream(self.seed)
        replayed = [stream.next_day() for _ in self.market.days]
        self.available = (stream.instruments == self.market.instruments
                          and replayed[-1] == self.market.days[-1])
        self.stream = stream
        self.engine = copy.deepcopy(self.result.engine, {id(self.result.engine.advisor): None})
        self.engine.rebalance_every = REBALANCE_EVERY
        self.start = len(self.market.days)
        self.days = []
        self.fills_at_start = len(self.engine.gate.journal)
        self.decisions_at_start = len(self.engine.decisions)
        self.violations, self.audited_through = 0, 0
        self.generation += 1
        self.minutes, self.llm_error = None, ""
        self.last = self.clock()

    def _step(self):
        quotes = self.stream.next_day()
        self.engine.step(quotes)
        self.days.append(quotes)
        if len(self.days) % AUDIT_EVERY == 0:
            self._audit()
        if len(self.days) % MEET_EVERY == 1:
            self._convene()

    def _convene(self):
        """Ask the LLM agents in the background; prices keep moving while they think."""
        if (not self.committee or (self.meeting and self.meeting.is_alive())
                or self.meetings >= MAX_MEETINGS or self.failures >= MAX_FAILURES):
            return False
        engine = self.engine
        ratings = {i: q.rating for i, q in engine.previous.items()} if engine.previous else {
            i: q.rating for i, q in self.market.days[-1].items()}
        table = market_table(engine.day, self.market.instruments, ratings,
                             engine.research.scores(), engine.news.sentiment(engine.day))
        self.meetings += 1
        self.meeting = threading.Thread(
            target=self._meet, args=(table, self.generation, engine.day), daemon=True)
        self.meeting.start()
        return True

    def _meet(self, table, generation, day):
        try:
            analyst, critic, final, note = self.committee.meet(table, self.market.instruments)
        except LLMError as exc:
            with self.lock:
                self.failures += 1
                self.llm_error = str(exc)[:300]
            return
        with self.lock:
            if generation != self.generation:
                return  # live was restarted while the agents were thinking
            self.failures, self.llm_error = 0, note
            self.engine.views = final  # advisory: ranks names and can block buys

            def rows(views):
                ranked = sorted(views.items(), key=lambda kv: -abs(kv[1][0]))[:8]
                return [dict(id=i, view=v, reason=r) for i, (v, r) in ranked]

            self.minutes = dict(day=day, analyst=rows(analyst), critic=rows(critic),
                                final=rows(final))

    def _audit(self):
        full = Market(self.market.instruments, self.market.days + self.days)
        self.violations = len(audit(full, list(self.engine.book.values()),
                                    self.engine.gate.journal, self.engine.accounts))
        self.audited_through = len(self.days)

    def tick(self):
        """Advance at most one session, and only when the interval has passed."""
        now = self.clock()
        if (self.available and self.running and len(self.days) < MAX_TICKS
                and now - self.last >= self.interval):
            self.last = now
            self._step()

    def control(self, action, interval=None):
        with self.lock:
            if action == "pause":
                self.running = False
            elif action == "resume":
                self.running, self.last = True, self.clock()
            elif action == "reset":
                self._reset()
            elif action == "meet":
                if not self._convene():
                    raise ValueError("agents unavailable, busy or out of meetings")
            elif action == "speed" and type(interval) is int and interval in INTERVALS:
                self.interval = interval
            else:
                raise ValueError("unknown action or interval")

    def snapshot(self, client=None):
        """client=None is the admin view. A client sees only its own account and trades."""
        with self.lock:
            if not self.available:
                return dict(available=False)
            self.tick()
            engine = self.engine
            recent = (self.market.days + self.days)[-SPARK:]
            quotes = recent[-1]
            base = self.market.days[-1]
            instruments = [dict(
                id=i, sector=ins.sector, price=quotes[i].price, rating=quotes[i].rating,
                tradable=quotes[i].tradable, change=quotes[i].price / recent[-2][i].price - 1,
                since=quotes[i].price / base[i].price - 1,
                spark=[d[i].price for d in recent])
                for i, ins in self.market.instruments.items()]
            decisions = [d for d in engine.decisions[self.decisions_at_start:]
                         if client in (None, d["client"])]
            fills = [f for f in engine.gate.journal[self.fills_at_start:]
                     if client in (None, f.client_id)]
            ids = engine.ids if client is None else [client]
            ticks = len(self.days)
            series = [sum(engine.nav_history[c][d] for c in ids)
                      for d in range(max(0, self.start + ticks - 200), self.start + ticks)]
            account = None
            if client:
                held = engine.accounts[client]
                account = dict(cash=held.cash, holdings=[
                    dict(id=i, units=q, value=q * quotes[i].price,
                         change=quotes[i].price / recent[-2][i].price - 1)
                    for i, q in sorted(held.holdings.items())])
            news = [s for s in engine.news.stories if s["day"] >= self.start][-12:]
            due = -engine.day % REBALANCE_EVERY
            return dict(
                llm=None if not self.committee else dict(
                    minutes=self.minutes, error=self.llm_error, meetings=self.meetings,
                    limit=MAX_MEETINGS, every=MEET_EVERY,
                    thinking=bool(self.meeting and self.meeting.is_alive())),
                available=True, running=self.running, interval=self.interval, tick=ticks,
                day=engine.day - 1, next_rebalance=due + 1, finished=ticks >= MAX_TICKS,
                nav=series[-1], start_nav=sum(engine.nav_history[c][self.start - 1] for c in ids),
                series=series, account=account, instruments=instruments,
                trades=len(fills), forced=sum(f.reason == "REMEDIATE" for f in fills),
                decisions=decisions[-25:][::-1], decision_count=len(decisions),
                breaches=[dict(client=c, key=f"{k} {n}".strip()) for c in ids
                          for k, n in breaches(engine.accounts[c], quotes,
                                               engine.instruments, engine.book[c])],
                news=news[::-1], violations=self.violations,
                audited_through=self.audited_through)
