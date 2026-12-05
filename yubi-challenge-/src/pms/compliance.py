"""Compliance agent: the only path from a proposed order to the ledger.

Every limit is checked in integer arithmetic as  used * 10_000 <= limit_bps * NAV,
so there is no floating-point tolerance at the boundary.
"""
from collections import defaultdict

from .domain import BPS, SIDES, Fill
from .ledger import fee_for


def exposures(cash, holdings, quotes, instruments, mandate):
    """Return (nav, {key: (used, limit_bps)}) for every upper-bound limit."""
    nav = cash
    by_class, by_sector, by_issuer = defaultdict(int), defaultdict(int), defaultdict(int)
    risk = 0
    for iid, qty in holdings.items():
        ins, quote = instruments[iid], quotes[iid]
        value = qty * quote.price
        nav += value
        risk += value * quote.rating
        by_class[ins.asset_class] += value
        if ins.asset_class != "GOVT":
            by_sector[ins.sector] += value
            by_issuer[ins.issuer] += value
    out = {("class", k): (v, mandate.class_cap_bps.get(k, BPS)) for k, v in by_class.items()}
    out.update({("sector", k): (v, mandate.sector_cap_bps) for k, v in by_sector.items()})
    out.update({("issuer", k): (v, mandate.issuer_cap_bps) for k, v in by_issuer.items()})
    # risk/NAV <= max_avg_risk_x100/100, rescaled to the common basis-point form
    out[("risk", "")] = (risk, mandate.max_avg_risk_x100 * 100)
    return nav, out


def is_over(used, limit_bps, nav):
    return used * BPS > limit_bps * nav


def suitable(ins, quote, mandate):
    return (quote.rating <= mandate.max_rating
            and ins.sector not in mandate.restricted_sectors
            and ins.issuer not in mandate.restricted_issuers)


def breaches(account, quotes, instruments, mandate):
    """All limits currently violated by the account, as a sorted list of keys."""
    nav, exp = exposures(account.cash, account.holdings, quotes, instruments, mandate)
    found = [k for k, (used, lim) in exp.items() if is_over(used, lim, nav)]
    if account.cash * BPS < mandate.min_cash_bps * nav:
        found.append(("cash", ""))
    found += [("unsuitable", i) for i in account.holdings
              if not suitable(instruments[i], quotes[i], mandate)]
    return sorted(found)


class ComplianceGate:
    def __init__(self, instruments, fee_bps=10, participation_bps=1_000, window=21):
        self.instruments = instruments
        self.fee_bps = fee_bps
        self.participation_bps = participation_bps
        self.window = window
        self.day = -1
        self.used_volume = defaultdict(int)  # shared by all accounts, reset daily
        self.turnover = defaultdict(list)    # client -> [(day, notional)]
        self.journal = []
        self.rejections = defaultdict(int)

    def start_day(self, day):
        if day <= self.day:
            raise ValueError("days must strictly increase")
        self.day = day
        self.used_volume.clear()

    def check(self, order, account, mandate, quotes):
        """Return None if the order is permitted, else the rejection reason."""
        ins = self.instruments.get(order.instrument_id)
        quote = quotes.get(order.instrument_id)
        if ins is None or quote is None:
            return "unknown_instrument"
        if order.client_id != mandate.client_id:
            return "wrong_client"
        if order.side not in SIDES:
            return "bad_side"
        if type(order.qty) is not int or order.qty <= 0:
            return "bad_quantity"
        if order.reason not in ("REBALANCE", "REMEDIATE"):
            return "bad_reason"
        # The turnover exemption cannot be claimed by merely relabelling a trade.
        if order.reason == "REMEDIATE" and not breaches(account, quotes, self.instruments,
                                                        mandate):
            return "no_breach_to_remediate"
        if not quote.tradable:
            return "not_tradable"
        held = account.holdings.get(ins.id, 0)
        # A full exit may include an odd lot; everything else must be whole lots.
        if order.qty % ins.lot and not (order.side == "SELL" and order.qty == held):
            return "odd_lot"
        if (self.used_volume[ins.id] + order.qty) * BPS > ins.adv * self.participation_bps:
            return "liquidity"
        notional = order.qty * quote.price
        fee = fee_for(notional, self.fee_bps)
        if order.side == "SELL":
            if order.qty > held:
                return "short_sale"
            if account.cash + notional < fee:
                return "overdraft"
        else:
            if order.reason != "REBALANCE":
                return "remediation_must_sell"
            if not suitable(ins, quote, mandate):
                return "unsuitable"
            reason = self._check_buy_limits(order, account, mandate, quotes, notional, fee)
            if reason:
                return reason
        if order.reason != "REMEDIATE":
            recent = sum(n for d, n in self.turnover[mandate.client_id]
                         if d > self.day - self.window)
            if is_over(recent + notional, mandate.max_turnover_bps, account.nav(quotes)):
                return "turnover"
        return None

    def _check_buy_limits(self, order, account, mandate, quotes, notional, fee):
        cash_after = account.cash - notional - fee
        if cash_after < 0:
            return "overdraft"
        holdings = dict(account.holdings)
        holdings[order.instrument_id] = holdings.get(order.instrument_id, 0) + order.qty
        nav_pre, pre = exposures(account.cash, account.holdings, quotes, self.instruments, mandate)
        nav_post, post = exposures(cash_after, holdings, quotes, self.instruments, mandate)
        if cash_after * BPS < mandate.min_cash_bps * nav_post:
            return "min_cash"
        for key, (used, limit) in post.items():
            if not is_over(used, limit, nav_post):
                continue
            # Tolerated only if already breached (by the market) AND untouched by this buy.
            before = pre.get(key, (0, limit))[0]
            if not (used == before and is_over(before, limit, nav_pre)):
                return key[0] + "_limit"
        return None

    def max_permitted(self, order, account, mandate, quotes):
        """Largest whole-lot quantity <= order.qty that passes. Limits are monotonic in qty."""
        ins = self.instruments.get(order.instrument_id)
        if ins is None or type(order.qty) is not int or order.qty <= 0:
            return 0
        if self.check(order, account, mandate, quotes) is None:
            return order.qty
        lo, hi = 0, order.qty // ins.lot
        while lo < hi:
            mid = (lo + hi + 1) // 2
            trial = type(order)(order.client_id, order.instrument_id, order.side,
                                mid * ins.lot, order.reason)
            if self.check(trial, account, mandate, quotes) is None:
                lo = mid
            else:
                hi = mid - 1
        return lo * ins.lot

    def submit(self, order, account, mandate, quotes):
        """Clip to the permitted size, execute, journal. Returns the Fill or None."""
        qty = self.max_permitted(order, account, mandate, quotes)
        if qty < order.qty:
            self.rejections[self.check(order, account, mandate, quotes) or "invalid"] += 1
        if qty == 0:
            return None
        price = quotes[order.instrument_id].price
        fee = fee_for(qty * price, self.fee_bps)
        account.apply(order.instrument_id, order.side, qty, price, fee)
        self.used_volume[order.instrument_id] += qty
        if order.reason != "REMEDIATE":
            self.turnover[mandate.client_id].append((self.day, qty * price))
        fill = Fill(self.day, mandate.client_id, order.instrument_id, order.side,
                    qty, price, fee, order.reason)
        self.journal.append(fill)
        return fill
