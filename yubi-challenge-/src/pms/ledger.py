"""Account state. Only the compliance gate mutates it during a simulation."""
from dataclasses import dataclass, field

from .domain import BPS


@dataclass
class Account:
    cash: int
    holdings: dict = field(default_factory=dict)  # instrument_id -> units

    def nav(self, quotes):
        return self.cash + sum(q * quotes[i].price for i, q in self.holdings.items())

    def apply(self, instrument_id, side, qty, price, fee):
        signed = qty if side == "BUY" else -qty
        new_qty = self.holdings.get(instrument_id, 0) + signed
        new_cash = self.cash - signed * price - fee
        if new_qty < 0 or new_cash < 0:
            raise ValueError("ledger invariant: no short positions, no overdraft")
        self.cash = new_cash
        if new_qty:
            self.holdings[instrument_id] = new_qty
        else:
            self.holdings.pop(instrument_id, None)


def fee_for(notional, fee_bps):
    return -(-notional * fee_bps // BPS)  # integer ceiling
