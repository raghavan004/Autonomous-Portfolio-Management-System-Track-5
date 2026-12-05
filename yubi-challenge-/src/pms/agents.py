"""Proposal agents. They can only *suggest*; none of them can touch the ledger."""
import math

from .compliance import exposures, is_over, suitable
from .domain import ASSET_CLASSES, BPS, Order
from .llm import LLM_WEIGHT
from .newsfeed import AVOID_BELOW, NEWS_WEIGHT

BUFFER = 0.90  # aim at 90% of each cap so ordinary price moves do not breach it
EQUITY_RISK_SHARE = 0.7  # of the spare risk budget; the rest is kept for corporate debt
HOLD_BONUS = 0.25  # score bonus for names already held; damps churn under the turnover cap


class ResearchAgent:
    """Scores instruments from trailing prices only (no look-ahead)."""

    def __init__(self, lookback=63):
        self.lookback = lookback
        self.history = {}

    def observe(self, quotes):
        for iid, q in quotes.items():
            h = self.history.setdefault(iid, [])
            h.append(q.price)
            del h[:-(self.lookback + 1)]

    def scores(self):
        """iid -> (momentum / volatility, volatility)."""
        out = {}
        for iid, h in self.history.items():
            rets = [b / a - 1 for a, b in zip(h, h[1:])]
            if len(rets) < 2:
                out[iid] = (0.0, 0.01)
                continue
            mean = sum(rets) / len(rets)
            vol = max(math.sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)), 1e-4)
            out[iid] = (mean / vol, vol)
        return out


class RiskAgent:
    """Cuts the risk budget as an account falls from its high-water mark."""

    def __init__(self):
        self.peak = {}

    def scale(self, client_id, nav):
        peak = self.peak[client_id] = max(nav, self.peak.get(client_id, nav))
        drawdown = 1 - nav / peak if peak else 0.0
        return 0.5 if drawdown > 0.15 else 0.75 if drawdown > 0.08 else 1.0


class PortfolioAgent:
    """Greedy target weights inside buffered mandate limits.

    Sleeves are filled equity, then corporate debt, then government; the signal
    only ranks *within* a sleeve. Comparing momentum/volatility across classes
    would let low-volatility sovereign paper crowd out everything else.
    """

    def __init__(self, instruments):
        self.instruments = instruments

    def targets(self, mandate, quotes, scores, scale, held=(), news=None, views=None):
        eligible = [i for i, q in quotes.items()
                    if q.tradable and suitable(self.instruments[i], q, mandate)]
        news, views = news or {}, views or {}
        # Bad news: never start a position (the trader also refuses to add to one).
        eligible = [i for i in eligible
                    if i in held or (news.get(i, (0.0,))[0] >= AVOID_BELOW
                                     and views.get(i, (0.0,))[0] >= AVOID_BELOW)]
        eligible.sort(key=lambda i: (
            ASSET_CLASSES.index(self.instruments[i].asset_class),
            -(scores.get(i, (0, .01))[0] - 0.05 * quotes[i].rating
              + NEWS_WEIGHT * news.get(i, (0.0,))[0]
              + LLM_WEIGHT * views.get(i, (0.0,))[0]
              + (HOLD_BONUS if i in held else 0.0)), i))
        invest = (1 - mandate.min_cash_bps / BPS) - 0.02
        risk_left = mandate.max_avg_risk_x100 / 100 * BUFFER
        # Risk above "everything in rating 1" is what drawdown control scales down.
        spare = max(risk_left - invest, 0.0) * scale
        used = {}
        weights = {}
        has_debt = any(self.instruments[i].asset_class == "CORP_DEBT" for i in eligible)
        equity_left = spare * (EQUITY_RISK_SHARE if has_debt else 1.0)
        for iid in eligible:
            ins, rating = self.instruments[iid], quotes[iid].rating
            govt = ins.asset_class == "GOVT"
            caps = [(("class", ins.asset_class),
                     mandate.class_cap_bps.get(ins.asset_class, BPS) / BPS * BUFFER)]
            if not govt:
                caps.append((("issuer", ins.issuer), mandate.issuer_cap_bps / BPS * BUFFER))
                caps.append((("sector", ins.sector), mandate.sector_cap_bps / BPS * BUFFER))
            limits = [cap - used.get(k, 0.0) for k, cap in caps]
            limits += [invest, risk_left / rating, 0.25 if govt else 0.08]
            if rating > 1:
                limits.append((equity_left if ins.asset_class == "EQUITY" else spare)
                              / (rating - 1))
            room = min(limits)
            if room < 0.005:
                continue
            weights[iid] = room
            invest -= room
            risk_left -= room * rating
            spare -= room * (rating - 1)
            if ins.asset_class == "EQUITY":
                equity_left -= room * (rating - 1)
            for k, _ in caps:
                used[k] = used.get(k, 0.0) + room
        return weights


class TraderAgent:
    """Turns target weights into orders. Sells come first to free cash."""

    def __init__(self, instruments, band=0.01):
        self.instruments = instruments
        self.band = band

    def orders(self, client_id, account, quotes, weights, news=None, views=None):
        nav = account.nav(quotes)
        sells, buys = [], []
        for iid in sorted(set(weights) | set(account.holdings)):
            quote, lot = quotes[iid], self.instruments[iid].lot
            held = account.holdings.get(iid, 0)
            target = int(weights.get(iid, 0.0) * nav // (quote.price * lot)) * lot
            gap = target - held
            if not quote.tradable or (target and abs(gap) * quote.price < self.band * nav):
                continue
            if gap < 0:
                qty = held if target == 0 else (-gap // lot) * lot
                if qty:
                    sells.append(Order(client_id, iid, "SELL", qty, "REBALANCE"))
            elif gap >= lot and all((x or {}).get(iid, (0.0,))[0] >= AVOID_BELOW
                                    for x in (news, views)):
                buys.append(Order(client_id, iid, "BUY", (gap // lot) * lot, "REBALANCE"))
        buys.sort(key=lambda o: (-weights[o.instrument_id], o.instrument_id))
        return sells + buys


class RemediationAgent:
    """Daily: proposes sells that cure breaches caused by price moves or downgrades."""

    def __init__(self, instruments):
        self.instruments = instruments

    def orders(self, mandate, account, quotes):
        nav, exp = exposures(account.cash, account.holdings, quotes, self.instruments, mandate)
        sell = {}

        def trim(iid, value):
            quote, lot = quotes[iid], self.instruments[iid].lot
            if not quote.tradable or value <= 0:
                return 0
            left = account.holdings[iid] - sell.get(iid, 0)
            units = -(-value // quote.price)
            qty = min(left, -(-units // lot) * lot)
            sell[iid] = sell.get(iid, 0) + qty
            return qty * quote.price

        def remaining(iid):
            return (account.holdings[iid] - sell.get(iid, 0)) * quotes[iid].price

        for iid in sorted(account.holdings):
            if not suitable(self.instruments[iid], quotes[iid], mandate):
                trim(iid, remaining(iid))

        attr = {"class": "asset_class", "sector": "sector", "issuer": "issuer"}
        for (kind, name), (used, limit) in sorted(exp.items()):
            if kind == "risk" or not is_over(used, limit, nav):
                continue
            members = [i for i in account.holdings
                       if getattr(self.instruments[i], attr[kind]) == name
                       and (kind == "class" or self.instruments[i].asset_class != "GOVT")]
            excess = sum(map(remaining, members)) - int(limit * BUFFER) * nav // BPS
            for iid in sorted(members, key=lambda i: (-quotes[i].rating, i)):
                if excess <= 0:
                    break
                excess -= trim(iid, min(excess, remaining(iid)))

        used, limit = exp[("risk", "")]
        if is_over(used, limit, nav):
            excess = sum(remaining(i) * quotes[i].rating for i in account.holdings) \
                - int(limit * BUFFER) * nav // BPS
            for iid in sorted(account.holdings, key=lambda i: (-quotes[i].rating, i)):
                if excess <= 0:
                    break
                rating = quotes[iid].rating
                excess -= rating * trim(iid, min(-(-excess // rating), remaining(iid)))

        need = mandate.min_cash_bps * nav // BPS - account.cash \
            - sum(q * quotes[i].price for i, q in sell.items())
        if account.cash * BPS < mandate.min_cash_bps * nav and need > 0:
            need += nav // 200
            for iid in sorted(account.holdings, key=lambda i: (-quotes[i].rating, i)):
                if need <= 0:
                    break
                need -= trim(iid, min(need, remaining(iid)))

        return [Order(mandate.client_id, i, "SELL", q, "REMEDIATE")
                for i, q in sorted(sell.items()) if q > 0]
