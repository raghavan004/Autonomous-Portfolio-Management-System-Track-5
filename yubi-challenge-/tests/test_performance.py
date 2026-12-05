import pytest

from pms import performance
from pms.market import generate_clients, generate_market
from pms.orchestrator import simulate


@pytest.fixture(scope="module")
def world():
    market, clients = generate_market(7, 300), generate_clients(7, 15)
    return market, clients, simulate(market, clients)


def test_profit_reconciles_exactly_for_every_client(world):
    market, clients, result = world
    for c in clients:
        r = performance.report(market, c, result)
        assert r["profit"] == r["realised"] + r["unrealised"] == r["nav"] - c.initial_cash
        assert sum(r["by_instrument"].values()) == r["profit"]
        assert {i: p["units"] for i, p in r["positions"].items()} \
            == result.accounts[c.client_id].holdings
        if r["trades"]:
            assert r["trades"][-1]["cash_after"] == result.accounts[c.client_id].cash


def test_every_trade_carries_its_own_decision(world):
    market, clients, result = world
    for c in clients:
        for t in performance.report(market, c, result)["trades"]:
            why = t["why"]
            assert (why["day"], why["id"], why["side"], why["filled"], why["kind"]) \
                == (t["day"], t["id"], t["side"], t["qty"], t["kind"])


def test_returns_and_series_lengths(world):
    market, clients, result = world
    r = performance.report(market, clients[1], result)
    assert r["twrr"][-1] == pytest.approx(r["nav"] / r["capital"] - 1)
    assert (1 + r["xirr"][-1]) ** (300 / 252) == pytest.approx(r["nav"] / r["capital"])
    assert len(r["twrr"]) == len(r["income"]) == len(r["profit_series"]) == 300
    assert len(r["xirr"]) == 300 - r["xirr_start"]
    assert all(b >= a for a, b in zip(r["income"], r["income"][1:]))


def test_xirr_with_several_cash_flows():
    assert performance.xirr([(0, -100), (1, 110)]) == pytest.approx(0.10)
    assert performance.xirr([(0, -100), (1, -100), (2, 231)]) == pytest.approx(0.10)
    assert performance.xirr([(0, -100), (1, 50)]) == pytest.approx(-0.50)
    assert performance.xirr([]) is None
    assert performance.xirr([(0, 100), (1, 100)]) is None


def test_market_view_and_outlook(world):
    market, _, result = world
    rows = performance.market_view(market, result.news)
    assert len(rows) == len(market.instruments)
    assert all(r["low"] <= r["prices"][-1] <= r["high"] and len(r["prices"]) == 300
               for r in rows)
    bands = performance.instrument_outlook(market, "EQ00")
    assert all(a <= b <= c for a, b, c in zip(bands["p5"], bands["p50"], bands["p95"]))


def test_one_day_market_does_not_crash():
    market, clients = generate_market(1, 1), generate_clients(1, 1)
    result = simulate(market, clients)
    r = performance.report(market, clients[0], result)
    assert r["xirr"] == [] and performance.instrument_outlook(market, "EQ00") is None
