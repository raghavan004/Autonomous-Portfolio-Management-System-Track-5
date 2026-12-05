import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pms.market import generate_clients, generate_market
from pms.orchestrator import simulate
from pms.sandbox import Sandbox, rule_checks


@pytest.fixture(scope="module")
def world():
    market, clients = generate_market(7, 200), generate_clients(7, 9)
    book = {c.client_id: c for c in clients}
    return market, book, simulate(market, clients)


def fresh(world, saved=()):
    return Sandbox(*world, saved)


def some_buy(box, cid):
    for iid in box.market.instruments:
        p = box.preview(cid, iid, "BUY", box.market.instruments[iid].lot)
        if p["allowed"]:
            return iid, p
    pytest.fail("no permitted buy found")


def test_preview_changes_nothing_and_place_matches_it(world):
    box = fresh(world)
    iid, p = some_buy(box, "C002")
    assert box.state("C002")["fills"] == []
    assert box.place("C002", iid, "BUY", p["lot"])["filled"]
    state = box.state("C002")
    assert state["cash"] == p["after"]["cash"] and state["nav"] == p["after"]["nav"]
    assert state["audit_violations"] == []
    assert world[2].accounts["C002"].cash == p["before"]["cash"]  # simulation untouched


@pytest.mark.parametrize("side,qty,reason", [("SELL", 10**8, "liquidity"),
                                             ("BUY", 10**9, "liquidity")])
def test_refused_orders_are_not_resized(world, side, qty, reason):
    box = fresh(world)
    iid = "EQ03"
    out = box.place("C002", iid, side, qty)
    assert not out["filled"] and out["reason"] == reason
    assert box.state("C002")["fills"] == []


def test_user_cannot_buy_unsuitable(world):
    box = fresh(world)
    out = box.place("C000", "EQ00", "BUY", 1)  # conservative: no equity
    assert not out["filled"]


@pytest.mark.parametrize("bad", [("NOPE", "BUY", 1), ("EQ00", "SHORT", 1), ("EQ00", "BUY", 0),
                                 ("EQ00", "BUY", 1.5), ("EQ00", "BUY", True)])
def test_bad_input(world, bad):
    with pytest.raises(ValueError):
        fresh(world).place("C002", *bad)


def test_saved_trades_replay_and_reset(world):
    box = fresh(world)
    iid, p = some_buy(box, "C002")
    box.place("C002", iid, "BUY", p["lot"])
    again = fresh(world, json.loads(json.dumps(box.orders)) + [{"junk": 1}])
    assert again.state("C002")["cash"] == box.state("C002")["cash"]
    again.reset("C002")
    assert again.state("C002")["fills"] == [] and again.orders == []


@settings(max_examples=150, deadline=None)
@given(st.integers(0, 8), st.integers(0, 59), st.sampled_from(["BUY", "SELL"]),
       st.integers(1, 200_000))
def test_rule_explanations_agree_with_the_gate(world, client, instrument, side, qty):
    box = fresh(world)
    cid, iid = f"C{client:03d}", list(box.market.instruments)[instrument]
    order = box._order(cid, iid, side, qty)
    account, mandate = box.account(cid), box.book[cid]
    reason = box.gate.check(order, account, mandate, box.quotes)
    checks = rule_checks(box.gate, order, account, mandate, box.quotes)
    assert (reason is None) == all(c["ok"] for c in checks), (reason, checks)
