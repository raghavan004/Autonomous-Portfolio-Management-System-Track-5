"""Independent auditor: replays the trade journal and re-verifies every fill.

Deliberately imports nothing from compliance.py or ledger.py and uses exact
rationals, so a bug in the gate is not automatically repeated here.
"""
from collections import defaultdict
from fractions import Fraction


def audit(market, mandates, journal, final_accounts, fee_bps=10,
          participation_bps=1_000, window=21):
    """Return a list of violation strings. An empty list means the journal is clean."""
    book = {m.client_id: m for m in mandates}
    cash = {c: m.initial_cash for c, m in book.items()}
    pos = {c: defaultdict(int) for c in book}
    volume, traded, bad = defaultdict(int), defaultdict(list), []
    last_day = 0

    for n, f in enumerate(journal):
        def flag(msg):
            bad.append(f"fill {n} day {f.day} {f.client_id} {f.instrument_id}: {msg}")

        m, ins = book[f.client_id], market.instruments[f.instrument_id]
        quotes = market.days[f.day]
        q = quotes[f.instrument_id]
        c, p = f.client_id, pos[f.client_id]
        if f.day < last_day:
            flag("journal out of order")
        last_day = f.day
        if f.price != q.price or not q.tradable:
            flag("wrong price or untradable")
        notional = f.qty * f.price
        if Fraction(f.fee) < Fraction(notional * fee_bps, 10_000):
            flag("fee understated")
        if f.qty <= 0 or (f.qty % ins.lot and not (f.side == "SELL" and f.qty == p[ins.id])):
            flag("bad quantity")
        volume[f.day, ins.id] += f.qty
        if volume[f.day, ins.id] > Fraction(ins.adv * participation_bps, 10_000):
            flag("liquidity cap")

        def nav_of():
            return cash[c] + sum(u * quotes[i].price for i, u in p.items())

        def weight(match):
            return Fraction(sum(u * quotes[i].price for i, u in p.items()
                                if match(market.instruments[i])), nav_of())

        if f.reason != "REMEDIATE":
            traded[c].append((f.day, notional))
            recent = sum(v for d, v in traded[c] if d > f.day - window)
            if Fraction(recent, nav_of()) > Fraction(m.max_turnover_bps, 10_000):
                flag("turnover cap")

        if f.side == "SELL":
            if f.qty > p[ins.id]:
                flag("short sale")
            p[ins.id] -= f.qty
            cash[c] += notional - f.fee
        elif f.side == "BUY":
            p[ins.id] += f.qty
            cash[c] -= notional + f.fee
            if q.rating > m.max_rating or ins.sector in m.restricted_sectors \
                    or ins.issuer in m.restricted_issuers:
                flag("UNSUITABLE BUY")
            if Fraction(cash[c], nav_of()) < Fraction(m.min_cash_bps, 10_000):
                flag("min cash")
            cap = Fraction(m.class_cap_bps.get(ins.asset_class, 10_000), 10_000)
            if weight(lambda x: x.asset_class == ins.asset_class) > cap:
                flag("class cap")
            if ins.asset_class != "GOVT":
                if weight(lambda x: x.asset_class != "GOVT" and x.issuer == ins.issuer) \
                        > Fraction(m.issuer_cap_bps, 10_000):
                    flag("issuer cap")
                if weight(lambda x: x.asset_class != "GOVT" and x.sector == ins.sector) \
                        > Fraction(m.sector_cap_bps, 10_000):
                    flag("sector cap")
            avg = Fraction(sum(u * quotes[i].price * quotes[i].rating
                               for i, u in p.items()), nav_of())
            if avg > Fraction(m.max_avg_risk_x100, 100):
                flag("risk cap")
        else:
            flag("unknown side")
        if cash[c] < 0:
            flag("overdraft")
        if not p[ins.id]:
            del p[ins.id]

    for c, account in final_accounts.items():
        if account.cash != cash[c] or account.holdings != dict(pos[c]):
            bad.append(f"{c}: final state does not reconcile with the journal")
    return bad
