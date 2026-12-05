"""A hostile proposal agent: random orders must never get past the gate."""
from hypothesis import given, settings
from hypothesis import strategies as st

from helpers import INSTRUMENTS, QUOTES, account, mandate
from pms.audit import audit
from pms.compliance import ComplianceGate
from pms.domain import Order, Quote
from pms.market import Market

bps = st.integers(0, 10_000)
mandates = st.builds(
    mandate, max_rating=st.integers(0, 5), max_avg_risk_x100=st.integers(0, 500),
    min_cash_bps=bps, issuer_cap_bps=bps, sector_cap_bps=bps,
    max_turnover_bps=st.integers(0, 100_000),
    class_cap_bps=st.fixed_dictionaries({"EQUITY": bps, "CORP_DEBT": bps, "GOVT": bps}))
orders = st.builds(
    Order, st.just("C"), st.sampled_from(sorted(INSTRUMENTS)), st.sampled_from(["BUY", "SELL"]),
    st.integers(-10, 3000), st.sampled_from(["REBALANCE", "REMEDIATE"]))
days = st.lists(st.tuples(
    st.fixed_dictionaries({i: st.builds(Quote, st.integers(1, 5000), st.integers(1, 5),
                                        st.booleans()) for i in INSTRUMENTS}),
    st.lists(orders, max_size=12)), min_size=1, max_size=8)


@settings(max_examples=500, deadline=None)
@given(mandates, days)
def test_random_orders_never_violate(m, plan):
    gate, acct = ComplianceGate(INSTRUMENTS), account()
    for day, (quotes, proposed) in enumerate(plan):
        gate.start_day(day)
        for order in proposed:
            gate.submit(order, acct, m, quotes)
            assert acct.cash >= 0 and all(q > 0 for q in acct.holdings.values())
    market = Market(INSTRUMENTS, [q for q, _ in plan])
    assert audit(market, [m], gate.journal, {"C": acct}) == []


@settings(max_examples=300, deadline=None)
@given(mandates, st.sampled_from(sorted(INSTRUMENTS)), st.integers(1, 1500))
def test_clipping_matches_brute_force(m, iid, qty):
    gate, acct = ComplianceGate(INSTRUMENTS), account(cash=60_000, EQ=200, LOT=200)
    gate.start_day(0)
    lot = INSTRUMENTS[iid].lot
    qty *= lot
    order = Order("C", iid, "BUY", qty, "REBALANCE")
    best = next((q for q in range(qty, 0, -lot)
                 if gate.check(Order("C", iid, "BUY", q, "REBALANCE"), acct, m, QUOTES) is None), 0)
    assert gate.max_permitted(order, acct, m, QUOTES) == best
