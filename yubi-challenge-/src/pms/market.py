"""Seeded synthetic market with crashes, downgrades, defaults and trading halts."""
import math
import random
from dataclasses import dataclass

from .domain import Instrument, Mandate, Quote

SECTORS = ("BANK", "ENERGY", "IT", "PHARMA", "AUTO", "FMCG", "INFRA", "METALS")


@dataclass
class Market:
    instruments: dict  # id -> Instrument
    days: list         # [ {id: Quote} ]


class MarketStream:
    """The generator as an object, so prices can keep coming after the simulated history."""

    def __init__(self, seed=7, n_equity=32, n_debt=24, n_govt=4):
        rng = self.rng = random.Random(seed)
        instruments, state = self.instruments, self.state = {}, {}

        def add(iid, cls, sector, issuer, lot, rating, vol, beta, drift, price):
            depth = 20 if cls == "GOVT" else 1  # sovereign paper is far deeper
            instruments[iid] = Instrument(iid, cls, sector, issuer, lot,
                                          depth * rng.randrange(500_000, 4_000_000))
            state[iid] = dict(price=float(price), rating=rating, vol=vol, beta=beta,
                              drift=drift, halt=0)

        for k in range(n_equity):
            add(f"EQ{k:02d}", "EQUITY", SECTORS[k % 8], f"ISS{k % 24:02d}", (1, 1, 5, 10)[k % 4],
                rng.choice((3, 4, 4, 5)), rng.uniform(.010, .025), rng.uniform(.6, 1.4),
                rng.uniform(-.0002, .0008), rng.randrange(10_000, 300_000))
        for k in range(n_debt):
            add(f"CD{k:02d}", "CORP_DEBT", SECTORS[k % 8], f"ISS{k % 24:02d}", 1,
                rng.choice((2, 2, 3, 3, 4)), rng.uniform(.001, .004), rng.uniform(.05, .25),
                rng.uniform(.0002, .0004), 100_000)
        for k in range(n_govt):
            add(f"GS{k:02d}", "GOVT", "SOVEREIGN", "GOI", 1, 1, rng.uniform(.0008, .002),
                -.05, .00027, 10_000)
        self.crash = 0

    def next_day(self):
        rng, state, instruments = self.rng, self.state, self.instruments
        if not self.crash and rng.random() < .006:
            self.crash = rng.randrange(3, 12)
        factor = rng.gauss(-.025 if self.crash else .0003, .025 if self.crash else .008)
        self.crash = max(self.crash - 1, 0)
        quotes = {}
        for iid, s in state.items():
            corporate = instruments[iid].asset_class != "GOVT"
            ret = s["drift"] + s["beta"] * factor + rng.gauss(0, s["vol"])
            if corporate and rng.random() < .002 and s["rating"] < 5:  # downgrade
                s["rating"] += 1
                ret -= rng.uniform(.02, .10)
            if corporate and rng.random() < .00005:                    # default
                s["rating"], ret = 5, -.6
            if s["halt"]:
                s["halt"] -= 1
            elif rng.random() < .001:
                s["halt"] = rng.randrange(1, 6)
            s["price"] = max(s["price"] * math.exp(max(min(ret, .3), -.9)), 100.0)
            quotes[iid] = Quote(round(s["price"]), s["rating"], not s["halt"])
        return quotes


def generate_market(seed=7, n_days=504, n_equity=32, n_debt=24, n_govt=4):
    stream = MarketStream(seed, n_equity, n_debt, n_govt)
    return Market(stream.instruments, [stream.next_day() for _ in range(n_days)])


PROFILES = {
    # max_rating, avg_risk_x100, min_cash, issuer, sector, equity, corp_debt, turnover
    "CONSERVATIVE": (2, 140, 800, 800, 1800, 0, 4000, 4000),
    "MODERATE":     (4, 250, 500, 1000, 2500, 4500, 5000, 6000),
    "AGGRESSIVE":   (5, 360, 200, 1200, 3000, 8500, 5000, 8000),
}


def generate_clients(seed=7, n=50):
    rng = random.Random(seed + 1)
    clients = []
    for k in range(n):
        profile = tuple(PROFILES)[k % 3]
        rating, risk, cash, issuer, sector, equity, debt, turnover = PROFILES[profile]
        clients.append(Mandate(
            client_id=f"C{k:03d}", profile=profile,
            initial_cash=rng.randrange(5, 100) * 100_000_000,  # Rs 50 lakh to Rs 9.9 crore
            max_rating=rating, max_avg_risk_x100=risk, min_cash_bps=cash,
            issuer_cap_bps=issuer, sector_cap_bps=sector,
            class_cap_bps={"EQUITY": equity, "CORP_DEBT": debt, "GOVT": 10_000},
            restricted_sectors=frozenset(rng.sample(SECTORS, rng.choice((0, 0, 1, 2)))),
            restricted_issuers=frozenset({f"ISS{rng.randrange(24):02d}"}
                                         if rng.random() < .2 else ()),
            max_turnover_bps=turnover))
    return clients
