"""Paper trading on top of the finished simulation, one session after the last day.

User orders pass the SAME compliance gate as agent orders. The simulation's own accounts and
journal are never modified.
"""
import copy
import threading

from .agents import PortfolioAgent, ResearchAgent, RiskAgent
from .audit import audit
from .compliance import breaches, exposures, is_over, suitable
from .domain import BPS, Order
from .insights import _shock
from .ledger import fee_for
from .market import Market
from .newsfeed import AVOID_BELOW, NewsAgent
from .performance import RULES, instrument_outlook

MEANING = {
    "unknown_instrument": "No such instrument.",
    "bad_quantity": "Quantity must be a positive whole number.",
    "bad_side": "Side must be BUY or SELL.",
    "not_tradable": "Trading in this instrument is halted.",
    "odd_lot": "Quantity must be a multiple of the lot size (or your whole holding).",
    "liquidity": "Larger than the daily liquidity limit (10% of average volume).",
    "short_sale": "You cannot sell more units than you hold.",
    "overdraft": "Not enough cash for the value plus the fee.",
    "unsuitable": "Unsuitable for this mandate: rating too high or on a restricted list.",
    "min_cash": "Cash would fall below the mandate's minimum.",
    "class_limit": "The asset class cap would be exceeded.",
    "sector_limit": "The sector cap would be exceeded.",
    "issuer_limit": "The single-issuer cap would be exceeded.",
    "risk_limit": "The average risk rating cap would be exceeded.",
    "turnover": "The 21-day turnover limit would be exceeded.",
}


def rule_checks(gate, order, account, mandate, quotes):
    """Each rule with its numbers. Explanation only: the gate's verdict is what counts."""
    ins, quote = gate.instruments[order.instrument_id], quotes[order.instrument_id]
    held = account.holdings.get(ins.id, 0)
    value = order.qty * quote.price
    fee = fee_for(value, gate.fee_bps)
    buy = order.side == "BUY"
    checks = []

    def add(name, ok, detail):
        checks.append(dict(name=name, ok=bool(ok), detail=detail))

    add("Trading open", quote.tradable, "trading" if quote.tradable else "halted")
    full_exit = not buy and order.qty == held
    add("Lot size", order.qty % ins.lot == 0 or full_exit, f"lot is {ins.lot}")
    limit = ins.adv * gate.participation_bps // BPS
    used = gate.used_volume.get(ins.id, 0)
    add("Liquidity", used + order.qty <= limit, f"{used + order.qty:,} of {limit:,} units today")
    nav = account.nav(quotes)
    recent = sum(n for d, n in gate.turnover.get(mandate.client_id, [])
                 if d > gate.day - gate.window)
    add("21-day turnover", not is_over(recent + value, mandate.max_turnover_bps, nav),
        f"{(recent + value) / nav:.1%} of {mandate.max_turnover_bps / BPS:.0%} allowed")
    if not buy:
        add("No short selling", order.qty <= held, f"you hold {held:,} units")
        add("Fee covered", account.cash + value >= fee, "sale proceeds pay the fee")
        return checks
    add("Suitability", suitable(ins, quote, mandate),
        f"rating {quote.rating} (maximum {mandate.max_rating}), sector {ins.sector}")
    cash = account.cash - value - fee
    holdings = {**account.holdings, ins.id: held + order.qty}
    nav_pre, pre = exposures(account.cash, account.holdings, quotes, gate.instruments, mandate)
    nav_post, post = exposures(cash, holdings, quotes, gate.instruments, mandate)
    add("Minimum cash", cash >= 0 and cash * BPS >= mandate.min_cash_bps * nav_post,
        f"cash after {cash / nav_post:.1%}, minimum {mandate.min_cash_bps / BPS:.0%}")
    for key, (amount, cap) in sorted(post.items()):
        before = pre.get(key, (0, cap))[0]
        ok = not is_over(amount, cap, nav_post) or (amount == before
                                                    and is_over(before, cap, nav_pre))
        if key[0] == "risk":
            detail = f"average rating {amount / nav_post:.2f}, maximum {cap / BPS:.2f}"
        else:
            detail = f"{amount / nav_post:.1%}, maximum {cap / BPS:.0%}"
        add(f"{RULES[key[0]][0]} {key[1]}".strip(), ok, detail)
    return checks


class Sandbox:
    def __init__(self, market, mandates, result, saved=()):
        self.market, self.book, self.result = market, mandates, result
        self.quotes = market.days[-1]
        self.lock = threading.Lock()
        research, news = ResearchAgent(), NewsAgent()
        for day in market.days:
            research.observe(day)
        news.publish(result.news)
        self.scores, self.mood = research.scores(), news.sentiment(len(market.days))
        self.orders = []
        self._rebuild(saved)

    def _rebuild(self, saved):
        self.gate = copy.deepcopy(self.result.gate)
        self.gate.journal = []
        self.gate.start_day(len(self.market.days))
        self.accounts, self.orders = {}, []
        for item in saved:
            try:
                self._apply(item["client"], item["id"], item["side"], item["qty"])
            except (KeyError, TypeError):
                continue  # a damaged saved entry is ignored

    def account(self, cid):
        if cid not in self.accounts:
            self.accounts[cid] = copy.deepcopy(self.result.accounts[cid])
        return self.accounts[cid]

    def _order(self, cid, iid, side, qty):
        if iid not in self.market.instruments:
            raise ValueError("unknown instrument")
        if side not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")
        if type(qty) is not int or not 0 < qty <= 10**9:
            raise ValueError("quantity must be a whole number from 1 to 1,000,000,000")
        return Order(cid, iid, side, qty, "REBALANCE")

    def _max_qty(self, order, account, mandate):
        ins = self.market.instruments[order.instrument_id]
        held = account.holdings.get(ins.id, 0)
        most = held if order.side == "SELL" else account.cash // self.quotes[ins.id].price
        if most <= 0:
            return 0
        trial = Order(order.client_id, ins.id, order.side, int(most), "REBALANCE")
        return self.gate.max_permitted(trial, account, mandate, self.quotes)

    def _apply(self, cid, iid, side, qty):
        order = self._order(cid, iid, side, qty) if cid in self.book else None
        if order is None:
            raise KeyError(cid)
        account, mandate = self.account(cid), self.book[cid]
        reason = self.gate.check(order, account, mandate, self.quotes)
        if reason:
            return None, reason  # refused outright: a user's order is never silently resized
        fill = self.gate.submit(order, account, mandate, self.quotes)
        self.orders.append(dict(client=cid, id=iid, side=side, qty=qty))
        return fill, None

    def _snapshot(self, account, mandate, iid):
        nav, exp = exposures(account.cash, account.holdings, self.quotes,
                             self.market.instruments, mandate)
        units = account.holdings.get(iid, 0)
        return dict(cash=account.cash, nav=nav, units=units,
                    weight=units * self.quotes[iid].price / nav,
                    risk=exp[("risk", "")][0] / nav,
                    breaches=[f"{k} {n}".strip() for k, n in breaches(
                        account, self.quotes, self.market.instruments, mandate)])

    def _opinions(self, cid, order, account, after, reason):
        mandate, iid = self.book[cid], order.instrument_id
        ins, quote = self.market.instruments[iid], self.quotes[iid]
        buy = order.side == "BUY"
        out = []

        def say(agent, stance, text):
            out.append(dict(agent=agent, stance=stance, text=text))

        def judge(positive, negative):
            if positive:
                return "agrees" if buy else "disagrees"
            if negative:
                return "disagrees" if buy else "agrees"
            return "neutral"

        score = self.scores.get(iid, (0.0, 0.0))
        say("Research", judge(score[0] > 0.05, score[0] < -0.05),
            f"63-day momentum score is {score[0]:+.2f}; daily volatility {score[1]:.1%}.")
        mood, heads = self.mood.get(iid, (0.0, []))
        say("News", judge(mood > 0.1, mood < -0.1),
            f"Simulated sentiment is {mood:+.2f}. " + (" ".join(heads) or "No recent stories.")
            + (" This is bad enough that the agents would not buy." if mood < AVOID_BELOW else ""))
        risk, scale = RiskAgent(), 1.0
        for nav in self.result.nav_history[cid]:
            scale = risk.scale(cid, nav)
        say("Risk", "neutral" if scale == 1 else judge(False, True),
            (f"Account risk budget is cut to {scale:.0%} after a drawdown. " if scale < 1
             else "Full risk budget is available. ") +
            f"This instrument is rated {quote.rating} of 5.")
        weights = PortfolioAgent(self.market.instruments).targets(
            mandate, self.quotes, self.scores, scale, account.holdings, self.mood,
            self.result.views)
        target = weights.get(iid, 0.0)
        now = account.holdings.get(iid, 0) * quote.price / account.nav(self.quotes)
        say("Portfolio", judge(target > now + 0.01, target < now - 0.01),
            f"My target for {iid} is {target:.1%}; you hold {now:.1%} now and "
            f"{after['weight']:.1%} after this order.")
        say("Compliance", "disagrees" if reason else "agrees",
            MEANING.get(reason, reason) if reason else
            f"Every rule passes. Issuer {ins.issuer}, sector {ins.sector}.")
        say("Remediation", "disagrees" if after["breaches"] else "agrees",
            "I would have to act on: " + ", ".join(after["breaches"]) if after["breaches"]
            else "No breach to repair afterwards. If prices move you into one, I sell the "
                 "riskiest affected holding first.")
        return out

    def preview(self, cid, iid, side, qty):
        """What would happen if this order were placed now. Changes nothing."""
        with self.lock:
            order = self._order(cid, iid, side, qty)
            mandate, account = self.book[cid], self.account(cid)
            quote, ins = self.quotes[iid], self.market.instruments[iid]
            reason = self.gate.check(order, account, mandate, self.quotes)
            value = qty * quote.price
            fee = fee_for(value, self.gate.fee_bps)
            trial = copy.deepcopy(account)
            if not reason:
                trial.apply(iid, side, qty, quote.price, fee)
            before = self._snapshot(account, mandate, iid)
            after = self._snapshot(trial, mandate, iid)
            bands = instrument_outlook(self.market, iid)
            outlook = None if not bands else {
                k: after["units"] * v[-1] for k, v in bands.items()}
            shocks = []
            for name, pct, down in (("Price +10%", 10, 0), ("Price -10%", -10, 0),
                                    ("Price -30%", -30, 0), ("Downgraded 2 notches with price -10%", -10, 2)):
                _, shocked = _shock(self.market, iid, pct, down)
                shocks.append(dict(
                    name=name, change=trial.nav(shocked) - trial.nav(self.quotes),
                    breaches=[f"{k} {n}".strip() for k, n in breaches(
                        trial, shocked, self.market.instruments, mandate)]))
            return dict(
                allowed=reason is None, reason=reason,
                message=MEANING.get(reason, reason) if reason else "This order passes all rules.",
                price=quote.price, value=value, fee=fee, rating=quote.rating, lot=ins.lot,
                max_qty=self._max_qty(order, account, mandate), before=before, after=after,
                checks=rule_checks(self.gate, order, account, mandate, self.quotes),
                position_now=after["units"] * quote.price, outlook=outlook, shocks=shocks,
                opinions=self._opinions(cid, order, account, after, reason))

    def place(self, cid, iid, side, qty):
        with self.lock:
            fill, reason = self._apply(cid, iid, side, qty)
            if reason:
                return dict(filled=False, reason=reason, message=MEANING.get(reason, reason))
            return dict(filled=True, fill=fill.__dict__,
                        message=f"{side} {qty:,} {iid} filled; fee charged.")

    def reset(self, cid):
        with self.lock:
            self._rebuild([o for o in self.orders if o["client"] != cid])

    def state(self, cid):
        with self.lock:
            account, mandate = self.account(cid), self.book[cid]
            fills = [f for f in self.gate.journal if f.client_id == cid]
            extended = Market(self.market.instruments, self.market.days + [self.quotes])
            history = [f for f in self.result.journal if f.client_id == cid]
            violations = audit(extended, [mandate], history + fills, {cid: account})
            original = self.result.accounts[cid].nav(self.quotes)
            return dict(
                cash=account.cash, nav=account.nav(self.quotes), original_nav=original,
                holdings=account.holdings, fills=[f.__dict__ for f in fills],
                audit_violations=violations,
                breaches=[f"{k} {n}".strip() for k, n in breaches(
                    account, self.quotes, self.market.instruments, mandate)],
                mandate=dict(
                    profile=mandate.profile, max_rating=mandate.max_rating,
                    max_avg_risk=mandate.max_avg_risk_x100 / 100,
                    min_cash=mandate.min_cash_bps / BPS,
                    issuer_cap=mandate.issuer_cap_bps / BPS,
                    sector_cap=mandate.sector_cap_bps / BPS,
                    class_caps={k: v / BPS for k, v in mandate.class_cap_bps.items()},
                    turnover=mandate.max_turnover_bps / BPS,
                    restricted_sectors=sorted(mandate.restricted_sectors),
                    restricted_issuers=sorted(mandate.restricted_issuers)))
