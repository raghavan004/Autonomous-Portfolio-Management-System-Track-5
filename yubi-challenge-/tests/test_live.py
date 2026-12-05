import json

import pytest

from pms.audit import audit
from pms.live import LiveMarket
from pms.market import Market, MarketStream, generate_clients, generate_market
from pms.orchestrator import simulate


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture(scope="module")
def world():
    market, clients = generate_market(7, 120), generate_clients(7, 9)
    return market, clients, simulate(market, clients)


def run(world, ticks):
    clock = Clock()
    live = LiveMarket(world[0], world[2], seed=7, clock=clock)
    for _ in range(ticks):
        clock.now += 5
        live.snapshot()
    return live, clock


def test_stream_continues_the_same_market():
    stream = MarketStream(7)
    days = [stream.next_day() for _ in range(60)]
    assert days == generate_market(7, 60).days


def test_live_equals_one_longer_run_and_leaves_history_alone(world):
    market, clients, result = world
    before = (len(result.journal), {c: dict(a.holdings) for c, a in result.accounts.items()})
    live, _ = run(world, 40)
    assert live.snapshot()["tick"] == 40 and live.violations == 0
    assert (len(result.journal),
            {c: a.holdings for c, a in result.accounts.items()}) == before
    full = Market(market.instruments, generate_market(7, 160).days)
    assert audit(full, clients, live.engine.gate.journal, live.engine.accounts) == []
    assert len(live.engine.gate.journal) > len(result.journal)  # trades really happen


def test_one_session_per_interval_pause_and_reset(world):
    live, clock = run(world, 0)
    for _ in range(5):
        live.snapshot()
    assert live.snapshot()["tick"] == 0
    clock.now += 500
    assert live.snapshot()["tick"] == 1  # no burst after a long absence
    live.control("pause")
    clock.now += 500
    assert live.snapshot()["tick"] == 1
    live.control("reset")
    assert live.snapshot()["tick"] == 0
    for bad in (("explode", None), ("speed", 0), ("speed", "5")):
        with pytest.raises(ValueError):
            live.control(*bad)


def test_client_sees_only_own_activity(world):
    live, _ = run(world, 30)
    own = live.snapshot("C001")
    assert {d["client"] for d in own["decisions"]} <= {"C001"}
    assert {b["client"] for b in own["breaches"]} <= {"C001"}
    json.dumps(own)


def test_unknown_market_disables_live(world):
    assert LiveMarket(world[0], world[2], seed=8).snapshot() == {"available": False}
