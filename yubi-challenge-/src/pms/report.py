"""Metrics and a static HTML dashboard."""
import hashlib
import html
from collections import Counter
from pathlib import Path


def summarize(market, clients, result, violations):
    last_day = len(market.days) - 1
    rows = []
    for c in sorted(clients, key=lambda m: m.client_id):
        navs = result.nav_history[c.client_id]
        peak, worst = c.initial_cash, 0.0
        for v in navs:
            peak = max(peak, v)
            worst = max(worst, 1 - v / peak)
        rows.append(dict(client=c.client_id, profile=c.profile,
                         ret=navs[-1] / c.initial_cash - 1, drawdown=worst,
                         breach_days=len({d for d, cid, _ in result.open_breaches
                                          if cid == c.client_id}),
                         open_end=sum(1 for d, cid, _ in result.open_breaches
                                      if cid == c.client_id and d == last_day)))
    secs = sorted(result.day_seconds)
    digest = hashlib.sha256("\n".join(map(repr, result.journal)).encode()).hexdigest()[:16]
    return dict(
        accounts=len(clients), days=len(market.days), proposed=result.orders_proposed,
        fills=len(result.journal),
        remediation_fills=sum(f.reason == "REMEDIATE" for f in result.journal),
        audit_violations=len(violations),
        breached_account_days_detected=result.detected_breach_days,
        passive_breach_account_days=len({(d, c) for d, c, _ in result.open_breaches}),
        passive_by_kind=dict(Counter(k[0] for _, _, k in result.open_breaches)),
        open_at_end=sum(r["open_end"] for r in rows),
        gate_interventions=dict(sorted(result.rejections.items())),
        day_ms_p50=secs[len(secs) // 2] * 1000, day_ms_p99=secs[int(len(secs) * .99)] * 1000,
        total_s=sum(secs), journal_sha=digest, rows=rows)


def write_html(path, summary):
    esc = html.escape
    cards = "".join(
        f"<div class=c><b>{esc(str(summary[k]))}</b><span>{label}</span></div>"
        for k, label in (("audit_violations", "trade violations (independent audit)"),
                         ("fills", "fills"), ("remediation_fills", "remediation fills"),
                         ("breached_account_days_detected", "account-days breached by market moves"),
                         ("passive_breach_account_days", "still breached after that day"),
                         ("open_at_end", "breaches open at end")))
    body = "".join(
        f"<tr><td>{esc(r['client'])}</td><td>{esc(r['profile'])}</td><td>{r['ret']:.2%}</td>"
        f"<td>{r['drawdown']:.2%}</td><td>{r['breach_days']}</td></tr>" for r in summary["rows"])
    Path(path).write_text(f"""<!doctype html><meta charset=utf-8><title>Portfolio run</title>
<style>body{{font:15px system-ui;margin:24px;color:#1b1f24}}.c{{display:inline-block;
border:1px solid #ccd;border-radius:8px;padding:12px;margin:4px;min-width:150px}}
.c b{{display:block;font-size:24px}}table{{border-collapse:collapse}}
td,th{{border-bottom:1px solid #dde;padding:4px 14px;text-align:right}}</style>
<h1>Portfolio run</h1><p>{summary['accounts']} accounts, {summary['days']} days, synthetic data.
Journal {summary['journal_sha']}</p>{cards}<h2>Accounts</h2><table><tr><th>Client<th>Profile
<th>Return<th>Max drawdown<th>Breach days</tr>{body}</table>""")
