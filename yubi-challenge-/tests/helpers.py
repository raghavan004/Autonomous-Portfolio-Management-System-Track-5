from pms.compliance import ComplianceGate
from pms.domain import Instrument, Mandate, Order, Quote
from pms.ledger import Account

INSTRUMENTS = {
    "EQ": Instrument("EQ", "EQUITY", "IT", "A", 1, 10**9),
    "EQ2": Instrument("EQ2", "EQUITY", "IT", "B", 1, 10**9),
    "LOT": Instrument("LOT", "CORP_DEBT", "BANK", "C", 10, 10**9),
    "GOV": Instrument("GOV", "GOVT", "SOVEREIGN", "GOI", 1, 10**9),
}
QUOTES = {"EQ": Quote(100, 4), "EQ2": Quote(100, 4), "LOT": Quote(100, 2), "GOV": Quote(100, 1)}


def mandate(**kw):
    base = dict(client_id="C", profile="T", initial_cash=100_000, max_rating=5,
                max_avg_risk_x100=500, min_cash_bps=0, issuer_cap_bps=10_000,
                sector_cap_bps=10_000, max_turnover_bps=1_000_000,
                class_cap_bps={"EQUITY": 10_000, "CORP_DEBT": 10_000, "GOVT": 10_000})
    return Mandate(**{**base, **kw})


def gate(instruments=INSTRUMENTS, **kw):
    g = ComplianceGate(instruments, **{"fee_bps": 0, **kw})
    g.start_day(0)
    return g


def buy(qty, iid="EQ", reason="REBALANCE"):
    return Order("C", iid, "BUY", qty, reason)


def sell(qty, iid="EQ", reason="REBALANCE"):
    return Order("C", iid, "SELL", qty, reason)


def account(cash=100_000, **holdings):
    return Account(cash, dict(holdings))
