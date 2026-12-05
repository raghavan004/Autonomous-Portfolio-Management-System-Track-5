"""Read-only performance and compliance reporting, derived from the trade journal.

Cost basis is average cost in integer paise, fees included, so this identity is exact:
    NAV - capital == realised profit + unrealised profit
"""
import random

from .insights import BLOCK, HORIZON, _paths, _quantile

TRADING_DAYS, MONTH = 252, 21
COUPON = {"CORP_DEBT": 0.08, "GOVT": 0.07}  # assumed annual rates, for an estimate only

RULES = {
    "class": ("Asset class cap", "Value in one asset class may not exceed the mandate share.",
              "Keep headroom under the cap; trim the class when it drifts close."),
    "sector": ("Sector cap", "Non-government holdings in one sector are capped.",
               "Spread across more sectors so one rally cannot push a sector over."),
    "issuer": ("Issuer cap", "Non-government holdings of one issuer are capped.",
               "Use smaller positions per issuer."),
    "risk": ("Average risk cap", "Value-weighted risk rating (cash counts as 0) is capped.",
             "Hold more rating 1-2 paper so downgrades leave headroom."),
    "cash": ("Minimum cash", "Cash must stay above the mandate floor.",
             "Keep a larger cash buffer ahead of volatile periods."),
    "unsuitable": ("Suitability", "No holding above the client's rating or on a restricted list.",
                   "Buy one notch below the limit so a downgrade does not force a sale."),
}


def xirr(flows):
    """Annual rate r with sum(amount / (1+r)**years) == 0. flows: [(years, amount)]."""
    def npv(rate):
        return sum(a / (1 + rate) ** t for t, a in flows)

    lo, hi = -0.9999, 100.0
    if not flows or npv(lo) * npv(hi) > 0:
        return None
    for _ in range(100):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def trade_ledger(market, mandate, fills, decisions):
    """Every fill with cost basis, realised profit, cash and position after, and its reason."""
    cash, position, cost, realised_total = mandate.initial_cash, {}, {}, 0
    reasons = [d for d in decisions if d["filled"]]  # one per fill, same order
    out = []
    for fill, why in zip(fills, reasons, strict=True):
        iid, value = fill.instrument_id, fill.qty * fill.price
        held = position.get(iid, 0)
        realised = 0
        if fill.side == "BUY":
            position[iid] = held + fill.qty
            cost[iid] = cost.get(iid, 0) + value + fill.fee
            cash -= value + fill.fee
        else:
            removed = cost[iid] * fill.qty // held
            realised = value - fill.fee - removed
            position[iid], cost[iid] = held - fill.qty, cost[iid] - removed
            cash += value - fill.fee
        realised_total += realised
        out.append(dict(day=fill.day, id=iid, side=fill.side, qty=fill.qty, price=fill.price,
                        value=value, fee=fill.fee, kind=fill.reason, realised=realised,
                        cash_after=cash, units_after=position[iid], why=why))
    return out, position, cost, realised_total


def _estimated_income(market, fills):
    """Cumulative coupon estimate by day. NOT credited to cash or added to profit."""
    by_day = {}
    for f in fills:
        by_day.setdefault(f.day, []).append(f)
    held, total, series = {}, 0.0, []
    for day, quotes in enumerate(market.days):
        total += sum(q * quotes[i].price * COUPON.get(market.instruments[i].asset_class, 0)
                     for i, q in held.items()) / TRADING_DAYS
        series.append(round(total))
        for f in by_day.get(day, []):  # accrues from the day after purchase
            held[f.instrument_id] = held.get(f.instrument_id, 0) + \
                (f.qty if f.side == "BUY" else -f.qty)
    return series


def _breach_report(result, cid, ledger):
    still = {}
    for day, client, key in result.open_breaches:
        if client == cid:
            still.setdefault(day, []).append(f"{key[0]} {key[1]}".strip())
    out = []
    for day, client, keys in result.breach_log:
        if client != cid:
            continue
        sales = [dict(id=t["id"], qty=t["qty"], value=t["value"], realised=t["realised"])
                 for t in ledger if t["day"] == day and t["kind"] == "REMEDIATE"]
        out.append(dict(day=day, keys=keys, sales=sales, still_open=still.get(day, []),
                        rules=sorted({k.split()[0] for k in keys})))
    return out


def report(market, mandate, result):
    cid, capital = mandate.client_id, mandate.initial_cash
    fills = [f for f in result.journal if f.client_id == cid]
    decisions = [d for d in result.decisions if d["client"] == cid]
    ledger, position, cost, realised = trade_ledger(market, mandate, fills, decisions)
    history, quotes = result.nav_history[cid], market.days[-1]
    nav = history[-1]
    positions = {i: dict(units=q, cost=cost[i], value=q * quotes[i].price,
                         unrealised=q * quotes[i].price - cost[i])
                 for i, q in position.items() if q}
    by_instrument = {}
    for t in ledger:
        by_instrument[t["id"]] = by_instrument.get(t["id"], 0) + t["realised"]
    for i, p in positions.items():
        by_instrument[i] = by_instrument.get(i, 0) + p["unrealised"]

    # No deposits or withdrawals, so each day's return needs no cash-flow adjustment.
    twrr, growth, previous = [], 1.0, capital
    for value in history:
        growth *= value / previous if previous else 1.0
        previous = value
        twrr.append(growth - 1)
    start = 63  # annualising only a few days produces meaningless numbers
    rates = [xirr([(0, -capital), ((d + 1) / TRADING_DAYS, history[d])])
             for d in range(start, len(history))]
    months = []
    previous = capital
    for end in range(MONTH - 1, len(history) + MONTH - 1, MONTH):
        value = history[min(end, len(history) - 1)]
        months.append(value / previous - 1)
        previous = value
    income = _estimated_income(market, fills)
    return dict(
        capital=capital, nav=nav, profit=nav - capital, realised=realised,
        unrealised=sum(p["unrealised"] for p in positions.values()),
        fees=sum(f.fee for f in fills), turnover=sum(f.qty * f.price for f in fills),
        profit_series=[v - capital for v in history],
        twrr=twrr, xirr=rates, xirr_start=start,
        monthly=months, positions=positions, by_instrument=by_instrument,
        income=income, coupon_rates=COUPON, trades=ledger,
        breaches=_breach_report(result, cid, ledger),
        rules={k: dict(name=v[0], rule=v[1], reduce=v[2]) for k, v in RULES.items()})


def market_view(market, news):
    """Price history and 52-week statistics for every simulated instrument."""
    out = []
    for iid, ins in market.instruments.items():
        prices = [d[iid].price for d in market.days]
        year = prices[-TRADING_DAYS:]
        out.append(dict(id=iid, asset_class=ins.asset_class, sector=ins.sector,
                        issuer=ins.issuer, prices=prices, high=max(year), low=min(year),
                        rating=market.days[-1][iid].rating,
                        tradable=market.days[-1][iid].tradable,
                        news=[dict(day=s["day"], headline=s["headline"],
                                   sentiment=s["sentiment"])
                              for s in news if s["id"] == iid][-5:]))
    return out


def instrument_outlook(market, iid, seed=0, n=400):
    prices = [d[iid].price for d in market.days][-(TRADING_DAYS + 1):]
    returns = [b / a - 1 for a, b in zip(prices, prices[1:])]
    if len(returns) < BLOCK + 1:
        return None
    paths = _paths(returns, random.Random(seed), n)
    return {f"p{int(p * 100)}": [round(prices[-1] * _quantile([x[t] for x in paths], p))
                                 for t in range(HORIZON)] for p in (0.05, 0.5, 0.95)}
