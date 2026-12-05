import argparse
import json
import sys
from pathlib import Path

from .audit import audit
from .data_io import DataError, load, save
from .llm import StrategyAgent
from .market import generate_clients, generate_market
from .orchestrator import simulate
from .report import summarize, write_html


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pms", description="Multi-agent portfolio simulation")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--days", type=int, default=504, help="504 = two trading years")
    ap.add_argument("--accounts", type=int, default=50)
    ap.add_argument("--data", help="load instruments.csv, quotes.csv, clients.json from here")
    ap.add_argument("--export", help="write the generated input data here")
    ap.add_argument("--out", default="out")
    ap.add_argument("--llm", action="store_true",
                    help="add the Gemini strategy agent (needs GEMINI_API_KEY or a saved cache)")
    ap.add_argument("--llm-cache", default="llm_cache.json")
    args = ap.parse_args(argv)
    if args.days < 1 or args.accounts < 1:
        ap.error("--days and --accounts must be positive")
    try:
        if args.data:
            market, clients = load(args.data)
        else:
            market = generate_market(args.seed, args.days)
            clients = generate_clients(args.seed, args.accounts)
    except (DataError, OSError, KeyError, json.JSONDecodeError) as exc:
        print(f"input error: {exc}", file=sys.stderr)
        return 2
    if args.export:
        save(args.export, market, clients)

    advisor = StrategyAgent.from_env(args.llm_cache) if args.llm else None
    if advisor and not advisor.transport and not advisor.cache:
        print("--llm needs GEMINI_API_KEY (or an existing cache file)", file=sys.stderr)
        return 2
    result = simulate(market, clients, advisor=advisor)
    violations = audit(market, clients, result.journal, result.accounts)
    summary = summarize(market, clients, result, violations)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    write_html(out / "report.html", summary)
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    for key, value in summary.items():
        if key != "rows":
            print(f"{key:30} {value}")
    for v in violations[:20]:
        print("VIOLATION", v)
    if advisor:
        rules = simulate(market, clients)

        def mean_return(r):
            return sum(r.nav_history[c.client_id][-1] / c.initial_cash - 1
                       for c in clients) / len(clients)

        print("strategy agent", advisor.stats)
        print(f"mean account return: with Gemini {mean_return(result):+.2%}, "
              f"rules only {mean_return(rules):+.2%} (one synthetic market)")
    print(f"report: {out / 'report.html'}")
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
