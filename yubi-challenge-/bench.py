"""Reproduces the numbers in SUBMISSION.md: seed sweep, ablation, 10x scale."""
import platform
import sys
import time

from pms.audit import audit
from pms.compliance import ComplianceGate
from pms.market import generate_clients, generate_market
from pms.orchestrator import simulate


class NoGate(ComplianceGate):
    """Ablation only: keeps ledger feasibility, drops every policy rule."""

    def check(self, order, account, mandate, quotes):
        quote = quotes[order.instrument_id]
        if not quote.tradable:
            return "not_tradable"
        if order.side == "SELL":
            held = account.holdings.get(order.instrument_id, 0)
            return None if 0 < order.qty <= held else "short_sale"
        cost = order.qty * quote.price
        return None if order.qty > 0 and cost * 1.001 + 1 <= account.cash else "overdraft"


def run(seed, accounts=50, days=504, **kw):
    market, clients = generate_market(seed, days), generate_clients(seed, accounts)
    start = time.perf_counter()
    result = simulate(market, clients, **kw)
    seconds = time.perf_counter() - start
    return result, audit(market, clients, result.journal, result.accounts), seconds


def main(seeds=20):
    print(f"python {platform.python_version()} on {platform.machine()}")
    total = dict(fills=0, violations=0, detected=0, left_open=0, open_end=0)
    for seed in range(seeds):
        r, bad, _ = run(seed)
        total["fills"] += len(r.journal)
        total["violations"] += len(bad)
        total["detected"] += r.detected_breach_days
        total["left_open"] += len({(d, c) for d, c, _ in r.open_breaches})
        total["open_end"] += sum(d == 503 for d, _, _ in r.open_breaches)
    print(f"sweep of {seeds} seeds: {total}")
    for flag in (True, False):
        rets = []
        for seed in range(seeds):
            r, bad, _ = run(seed, use_news=flag)
            start = {c.client_id: c.initial_cash for c in generate_clients(seed)}
            rets += [h[-1] / start[c] - 1 for c, h in r.nav_history.items()]
            assert not bad
        print(f"news agent {'on' if flag else 'off'}: mean account return "
              f"{sum(rets) / len(rets):+.3%}")
    r, bad, _ = run(7, gate_class=NoGate)
    print(f"ablation, no gate (seed 7): fills={len(r.journal)} audit_violations={len(bad)}")
    for n in (50, 500):
        r, bad, secs = run(7, accounts=n)
        print(f"accounts={n}: {secs:.2f}s, {r.orders_proposed / secs:,.0f} proposals/s, "
              f"fills={len(r.journal)}, violations={len(bad)}, "
              f"rejected_liquidity={r.rejections.get('liquidity', 0)}")


if __name__ == "__main__":
    main(*map(int, sys.argv[1:]))
