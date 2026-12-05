import pytest

from helpers import INSTRUMENTS, QUOTES, account, buy, gate, mandate, sell
from pms.compliance import breaches
from pms.domain import Instrument, Order, Quote


@pytest.mark.parametrize("kw,reason", [
    (dict(issuer_cap_bps=1000), "issuer_limit"),
    (dict(sector_cap_bps=1000), "sector_limit"),
    (dict(class_cap_bps={"EQUITY": 1000}), "class_limit"),
    (dict(min_cash_bps=9000), "min_cash"),
    (dict(max_avg_risk_x100=40), "risk_limit"),
    (dict(max_turnover_bps=1000), "turnover"),
])
def test_exact_boundary_allowed_one_unit_over_rejected(kw, reason):
    m, a = mandate(**kw), account()
    assert gate().check(buy(100), a, m, QUOTES) is None
    assert gate().check(buy(101), a, m, QUOTES) == reason


def test_fee_counts_against_cash():
    g = gate(fee_bps=10)
    assert g.check(buy(1000), account(), mandate(), QUOTES) == "overdraft"
    assert g.max_permitted(buy(1000), account(), mandate(), QUOTES) == 999


def test_government_paper_exempt_from_issuer_and_sector_caps():
    m = mandate(issuer_cap_bps=0, sector_cap_bps=0)
    assert gate().check(buy(1000, "GOV"), account(), m, QUOTES) is None


@pytest.mark.parametrize("kw", [
    dict(max_rating=3), dict(restricted_sectors=frozenset({"IT"})),
    dict(restricted_issuers=frozenset({"A"}))])
def test_unsuitable_buy_rejected_but_exit_allowed(kw):
    m = mandate(**kw)
    assert gate().check(buy(1), account(), m, QUOTES) == "unsuitable"
    assert gate().submit(sell(5), account(EQ=5), m, QUOTES).qty == 5


@pytest.mark.parametrize("order,reason", [
    (buy(0), "bad_quantity"), (buy(-5), "bad_quantity"), (buy(1.5), "bad_quantity"),
    (buy(True), "bad_quantity"), (buy(1, "NOPE"), "unknown_instrument"),
    (Order("X", "EQ", "BUY", 1, "REBALANCE"), "wrong_client"),
    (Order("C", "EQ", "SHORT", 1, "REBALANCE"), "bad_side"),
    (buy(1, reason="FREE"), "bad_reason"), (sell(1), "short_sale"),
    (buy(15, "LOT"), "odd_lot")])
def test_malformed_orders(order, reason):
    g, a = gate(), account()
    assert g.check(order, a, mandate(), QUOTES) == reason


def test_odd_lot_only_allowed_as_full_exit():
    a = account(LOT=15)
    assert gate().check(sell(5, "LOT"), a, mandate(), QUOTES) == "odd_lot"
    assert gate().check(sell(15, "LOT"), a, mandate(), QUOTES) is None


def test_halted_instrument_cannot_trade():
    quotes = {**QUOTES, "EQ": Quote(100, 4, False)}
    assert gate().submit(sell(5), account(EQ=5), mandate(), quotes) is None


def test_liquidity_is_shared_across_accounts_and_resets_daily():
    g = gate({**INSTRUMENTS, "EQ": Instrument("EQ", "EQUITY", "IT", "A", 1, 1000)})
    assert g.submit(buy(80), account(), mandate(), QUOTES).qty == 80
    assert g.submit(buy(80), account(), mandate(), QUOTES).qty == 20
    assert g.submit(buy(1), account(), mandate(), QUOTES) is None
    g.start_day(1)
    assert g.submit(buy(80), account(), mandate(), QUOTES).qty == 80
    with pytest.raises(ValueError):
        g.start_day(1)


def test_turnover_window_expires():
    g, a, m = gate(window=3), account(), mandate(max_turnover_bps=1000)
    assert g.submit(buy(100), a, m, QUOTES)
    g.start_day(2)
    assert g.submit(buy(1), a, m, QUOTES) is None
    g.start_day(3)
    assert g.submit(buy(1), a, m, QUOTES)


def test_remediation_label_cannot_bypass_turnover():
    m = mandate(max_turnover_bps=0)
    assert gate().check(sell(5, reason="REMEDIATE"), account(EQ=5), m,
                        QUOTES) == "no_breach_to_remediate"
    bad = mandate(max_turnover_bps=0, max_rating=1)
    assert gate().check(sell(5, reason="REMEDIATE"), account(EQ=5), bad, QUOTES) is None
    assert gate().check(buy(1, reason="REMEDIATE"), account(EQ=5), bad,
                        QUOTES) == "remediation_must_sell"


def test_passive_breach_blocks_adding_but_not_unrelated_buys():
    m = mandate(class_cap_bps={"EQUITY": 1000})
    a = account(cash=50_000, EQ=500)  # 50% equity: breached by the market
    assert ("class", "EQUITY") in breaches(a, QUOTES, INSTRUMENTS, m)
    assert gate().check(buy(1, "EQ2"), a, m, QUOTES) == "class_limit"
    assert gate().check(buy(1, "GOV"), a, m, QUOTES) is None
