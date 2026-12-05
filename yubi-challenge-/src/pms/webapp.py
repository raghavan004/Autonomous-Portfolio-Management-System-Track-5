"""Local dashboard server (standard library only). A demo, not a production web app."""
import argparse
import hashlib
import hmac
import json
import os
import secrets
import time
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import insights, news, performance
from .audit import audit
from .cache import WarmCache
from .committee import Assistant, Committee
from .compliance import breaches, exposures
from .live import LiveMarket
from .llm import GeminiClient, LLMError, StrategyAgent
from .market import generate_clients, generate_market
from .orchestrator import simulate
from .sandbox import Sandbox
from .store import JsonStore

WEB = Path(__file__).parent / "web"
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}
SESSION_SECONDS, MAX_FAILURES, LOCK_SECONDS = 3600, 5, 60
ADMIN = "admin"


class App:
    def __init__(self, market, mandates, live_news=False, data_dir="out/db", advisor=None,
                 seed=7, gemini=None):
        self.market, self.live_news = market, live_news
        self.store = JsonStore(data_dir)
        self.book = {m.client_id: m for m in mandates}
        self.advisor = advisor
        self.result = simulate(market, mandates, advisor=advisor)
        self.violations = audit(market, mandates, self.result.journal, self.result.accounts)
        self.market_cache = performance.market_view(market, self.result.news)
        self.sandbox_path = self.store.dir / "sandbox.json"
        try:
            saved = json.loads(self.sandbox_path.read_text())
        except (OSError, ValueError):
            saved = []
        self.sandbox = Sandbox(market, self.book, self.result, saved)
        self.assistant = Assistant(gemini) if gemini else None
        self.live = LiveMarket(market, self.result, seed,
                               committee=Committee(gemini) if gemini else None)
        self.events = insights.market_events(market)
        self.sessions, self.failures, self.users = {}, {}, self.store.load_users()
        self.cache = WarmCache(self._build_client, capacity=len(self.book) + 8)

    def create_users(self):
        """Random password for each user not yet in the database. Returns only the new ones."""
        plain = {}
        for user in [ADMIN, *sorted(self.book)]:
            if user not in self.users:
                plain[user] = secrets.token_urlsafe(9)
                self.set_password(user, plain[user])
        if plain:
            self.store.save_users(self.users)
        return plain

    def set_password(self, user, password):
        salt = os.urandom(16)
        self.users[user] = (salt, self._hash(password, salt))

    @staticmethod
    def _hash(password, salt):
        return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)

    def login(self, user, password):
        count, since = self.failures.get(user, (0, 0.0))
        if count >= MAX_FAILURES and time.time() - since < LOCK_SECONDS:
            return None
        salt, digest = self.users.get(user, (b"x" * 16, b""))
        if not hmac.compare_digest(self._hash(password, salt), digest):
            self.failures[user] = (count + 1, time.time())
            self.store.log(user, "login_failed")
            return None
        self.failures.pop(user, None)
        token = secrets.token_urlsafe(32)
        self.sessions[token] = (user, time.time() + SESSION_SECONDS)
        self.store.log(user, "login")
        return token

    def user_for(self, token):
        user, expires = self.sessions.get(token, (None, 0))
        return user if time.time() < expires else None

    # ---- data ----------------------------------------------------------
    def overview(self):
        last = self.market.days[-1]
        return [dict(client=c, profile=m.profile, capital=m.initial_cash,
                     history=self.result.nav_history[c][::8],
                     nav=self.result.accounts[c].nav(last),
                     ret=self.result.accounts[c].nav(last) / m.initial_cash - 1,
                     breaches=len(breaches(self.result.accounts[c], last,
                                           self.market.instruments, m)))
                for c, m in sorted(self.book.items())]

    def client(self, cid):
        return self.cache.get(cid)

    def instrument(self, cid, iid):
        return dict(id=iid, prices=[d[iid].price for d in self.market.days],
                    trades=[f.__dict__ for f in self.result.journal
                            if f.client_id == cid and f.instrument_id == iid],
                    news=[s for s in self.result.news if s["id"] == iid][-20:])

    def save_sandbox(self):
        self.store.write_private(self.sandbox_path, json.dumps(self.sandbox.orders))

    def facts(self, cid):
        """Compact, own-account-only context for the assistant."""
        c = self.cache.get(cid)
        r = c["report"]
        rupees = lambda p: round(p / 100)
        return dict(
            note="all data simulated; money in rupees", client=cid, profile=c["profile"],
            capital=rupees(r["capital"]), value=rupees(r["nav"]), profit=rupees(r["profit"]),
            cash=rupees(c["cash"]), trades=len(r["trades"]),
            holdings=[dict(id=h["id"], sector=h["sector"], value=rupees(h["value"]),
                           weight=round(h["weight"], 3), rating=h["rating"])
                      for h in c["holdings"]],
            limits=[dict(name=x["name"], used=round(x["used"], 3), max=round(x["limit"], 3))
                    for x in c["limits"]],
            recent_decisions=[{k: d.get(k) for k in (
                "day", "id", "side", "asked", "filled", "kind", "blocked", "breaches",
                "target", "signal", "news")} for d in c["decisions"][-25:]],
            recent_breaches=[dict(day=b["day"], keys=b["keys"], still_open=b["still_open"])
                             for b in r["breaches"][-8:]],
            rules={k: v["rule"] for k, v in r["rules"].items()})

    def system(self):
        last = self.market.days[-1]
        profiles = {}
        for c, m in self.book.items():
            profiles.setdefault(m.profile, []).append(
                [v / m.initial_cash for v in self.result.nav_history[c]])
        coverage = [self.cache.get(c)["forecast"] for c in sorted(self.book)]
        coverage = [f for f in coverage if f]
        return dict(
            violations=len(self.violations), fills=len(self.result.journal),
            proposals=self.result.orders_proposed,
            breach_days=self.result.detected_breach_days,
            unresolved_days=len({(d, c) for d, c, _ in self.result.open_breaches}),
            open_now=sum(len(breaches(self.result.accounts[c], last, self.market.instruments, m))
                         for c, m in self.book.items()),
            gate=self.result.rejections, news_count=len(self.result.news),
            index={p: [sum(col) / len(col) for col in zip(*rows)] for p, rows in profiles.items()},
            coverage=dict(hits=sum(f["backtest_hits"] for f in coverage),
                          trials=sum(f["backtest_trials"] for f in coverage)),
            cache=self.cache.stats(), activity=self.store.recent(100),
            llm=self.advisor.stats if self.advisor else None)

    def _build_client(self, cid):
        mandate, account = self.book[cid], self.result.accounts[cid]
        quotes, instruments = self.market.days[-1], self.market.instruments
        nav, exp = exposures(account.cash, account.holdings, quotes, instruments, mandate)
        holdings = []
        for iid, qty in sorted(account.holdings.items()):
            ins, q = instruments[iid], quotes[iid]
            base = self.market.days[max(0, len(self.market.days) - 22)][iid].price
            holdings.append(dict(id=iid, asset_class=ins.asset_class, sector=ins.sector,
                                 issuer=ins.issuer, qty=qty, price=q.price, rating=q.rating,
                                 value=qty * q.price, weight=qty * q.price / nav,
                                 change_21d=q.price / base - 1, tradable=q.tradable))
        limits = [dict(name=f"{k} {n}".strip(), used=u / nav / (100 if k == "risk" else 1),
                       limit=lim / 10_000 / (100 if k == "risk" else 1), kind=k)
                  for (k, n), (u, lim) in sorted(exp.items())]
        ever = {f.instrument_id for f in self.result.journal if f.client_id == cid}
        history, peak, drawdown = self.result.nav_history[cid], 0, []
        for v in history:
            peak = max(peak, v)
            drawdown.append(v / peak - 1)
        allocation = {"CASH": account.cash / nav}
        sector_mix = {}
        for h in holdings:
            allocation[h["asset_class"]] = allocation.get(h["asset_class"], 0) + h["weight"]
            sector_mix[h["sector"]] = sector_mix.get(h["sector"], 0) + h["weight"]
        return dict(
            report=performance.report(self.market, mandate, self.result),
            drawdown=drawdown, allocation=allocation, sector_mix=sector_mix,
            news=[s for s in self.result.news if s["id"] in ever][-150:],
            breach_log=[dict(day=d, keys=k) for d, c, k in self.result.breach_log if c == cid],
            unresolved=[dict(day=d, key=f"{k[0]} {k[1]}".strip())
                        for d, c, k in self.result.open_breaches if c == cid],
            scenarios=insights.scenario_matrix(self.market, mandate, account),
            client=cid, profile=mandate.profile, initial=mandate.initial_cash, nav=nav,
            cash=account.cash, nav_history=self.result.nav_history[cid],
            holdings=holdings, limits=limits,
            trades=[f.__dict__ for f in self.result.journal if f.client_id == cid],
            decisions=[d for d in self.result.decisions if d["client"] == cid],
            events=[e for e in self.events if e["id"] in ever],
            forecast=insights.forecast(self.market, account),
            next=insights.next_trades(self.market, mandate, self.result),
            sectors=sorted({h["sector"] for h in holdings if h["sector"] != "SOVEREIGN"}),
            live_news=self.live_news)


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, body, ctype="application/json", headers=()):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            for key, value in (("Content-Type", ctype + "; charset=utf-8"),
                               ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                               ("X-Content-Type-Options", "nosniff"),
                               ("Content-Security-Policy", "default-src 'self'"), *headers):
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def token(self):
            jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
            return jar["session"].value if "session" in jar else ""

        def do_GET(self):
            url = urlparse(self.path)
            if url.path in STATIC:
                name, ctype = STATIC[url.path]
                return self.send(200, (WEB / name).read_bytes(), ctype)
            user = app.user_for(self.token())
            if not user:
                return self.send(401, {"error": "login required"})
            args = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path == "/api/me":
                return self.send(200, {"user": user, "admin": user == ADMIN})
            if url.path == "/api/system":
                if user != ADMIN:
                    return self.send(403, {"error": "admin only"})
                return self.send(200, app.system())
            if url.path == "/api/outlook":
                iid = args.get("instrument", "")
                if iid not in app.market.instruments:
                    return self.send(404, {"error": "unknown instrument"})
                return self.send(200, {"bands": performance.instrument_outlook(app.market, iid)})
            if url.path == "/api/market":
                return self.send(200, {"instruments": app.market_cache})
            if url.path == "/api/live":
                if user == ADMIN and not args.get("id"):
                    return self.send(200, app.live.snapshot())
                cid = args.get("id", "") if user == ADMIN else user
                if user != ADMIN and args.get("id", user) != user:
                    return self.send(403, {"error": "not your account"})
                if cid not in app.book:
                    return self.send(404, {"error": "unknown client"})
                return self.send(200, app.live.snapshot(cid))
            if url.path == "/api/overview":
                if user != ADMIN:
                    return self.send(403, {"error": "admin only"})
                return self.send(200, {"clients": app.overview(),
                                       "violations": len(app.violations)})
            # A client's identity comes from the session, never from the request.
            cid = args.get("id", "") if user == ADMIN else user
            if user != ADMIN and args.get("id", user) != user:
                return self.send(403, {"error": "not your account"})
            if cid not in app.book:
                return self.send(404, {"error": "unknown client"})
            if url.path == "/api/sandbox":
                return self.send(200, app.sandbox.state(cid))
            if url.path == "/api/preview":
                try:
                    return self.send(200, app.sandbox.preview(
                        cid, args.get("instrument", ""), args.get("side", ""),
                        int(args.get("qty", ""))))
                except ValueError as exc:
                    return self.send(400, {"error": str(exc)})
            if url.path == "/api/client":
                app.store.log(user, "view", cid)
                return self.send(200, app.client(cid))
            if url.path == "/api/instrument":
                iid = args.get("instrument", "")
                if iid not in app.market.instruments:
                    return self.send(404, {"error": "unknown instrument"})
                return self.send(200, app.instrument(cid, iid))
            if url.path in ("/api/stress", "/api/event"):
                try:
                    shock = (args.get("target", ""), float(args.get("price", 0)),
                             int(args.get("downgrade", 0)))
                    if url.path == "/api/stress":
                        out = insights.stress(app.market, app.book[cid],
                                              app.result.accounts[cid], *shock)
                    else:
                        out = insights.simulate_event(app.market, app.book[cid],
                                                      app.result, *shock)
                    app.store.log(user, url.path[5:], f"{cid} {shock}")
                    return self.send(200, out)
                except ValueError as exc:
                    return self.send(400, {"error": str(exc)})
            if url.path == "/api/news":
                sector = args.get("sector", "")
                if not app.live_news or sector not in {
                        i.sector for i in app.market.instruments.values()}:
                    return self.send(404, {"error": "news not available"})
                try:
                    return self.send(200, {"items": news.sector_headlines(sector)})
                except Exception:  # network and parse failures must not break the page
                    return self.send(502, {"error": "could not fetch headlines"})
            return self.send(404, {"error": "not found"})

        def trade(self, body):
            """Paper-trading writes. A client can only ever act on its own account."""
            user = app.user_for(self.token())
            if not user:
                return self.send(401, {"error": "login required"})
            cid = str(body.get("id", "")) if user == ADMIN else user
            if user != ADMIN and body.get("id", user) != user:
                return self.send(403, {"error": "not your account"})
            if cid not in app.book:
                return self.send(404, {"error": "unknown client"})
            try:
                if self.path == "/api/reset":
                    app.sandbox.reset(cid)
                    out = {"message": "Paper trades cleared."}
                else:
                    out = app.sandbox.place(cid, str(body["instrument"]), str(body["side"]),
                                            body["qty"])
            except (ValueError, KeyError) as exc:
                return self.send(400, {"error": str(exc)})
            app.save_sandbox()
            app.store.log(user, self.path[5:], f"{cid} {body} filled={out.get('filled')}")
            return self.send(200, out)

        def ask(self, body):
            user = app.user_for(self.token())
            if not user:
                return self.send(401, {"error": "login required"})
            cid = str(body.get("id", "")) if user == ADMIN else user
            if user != ADMIN and body.get("id", user) != user:
                return self.send(403, {"error": "not your account"})
            if cid not in app.book:
                return self.send(404, {"error": "unknown client"})
            if not app.assistant:
                return self.send(404, {"error": "Gemini is off: set GEMINI_API_KEY and restart"})
            try:
                answer = app.assistant.ask(user, str(body.get("question", "")), app.facts(cid))
            except ValueError as exc:
                return self.send(400, {"error": str(exc)})
            except LLMError as exc:
                app.store.log(user, "ask_failed", cid)
                return self.send(502, {"error": f"Gemini request failed: {exc}"[:400]})
            app.store.log(user, "ask", f"{cid} {body.get('question', '')}")
            return self.send(200, {"answer": answer})

        def do_POST(self):
            # A JSON content type forces a CORS preflight, which blocks cross-site forms.
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self.send(415, {"error": "JSON required"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 <= length <= 2048:
                    raise ValueError
                body = json.loads(self.rfile.read(length) or b"{}")
                if self.path == "/api/logout":
                    user, _ = app.sessions.pop(self.token(), ("", 0))
                    if user:
                        app.store.log(user, "logout")
                    return self.send(200, {}, headers=[("Set-Cookie", "session=; Max-Age=0")])
                if self.path == "/api/ask":
                    return self.ask(body)
                if self.path == "/api/live":
                    user = app.user_for(self.token())
                    if user != ADMIN:
                        return self.send(403 if user else 401, {"error": "admin only"})
                    app.live.control(str(body.get("action", "")), body.get("interval"))
                    app.store.log(user, "live", str(body)[:100])
                    return self.send(200, {})
                if self.path in ("/api/order", "/api/reset"):
                    return self.trade(body)
                if self.path != "/api/login":
                    return self.send(404, {"error": "not found"})
                token = app.login(str(body["user"]), str(body["password"]))
            except (ValueError, KeyError, TypeError):
                return self.send(400, {"error": "bad request"})
            if not token:
                return self.send(401, {"error": "wrong credentials, or temporarily locked"})
            cookie = f"session={token}; HttpOnly; SameSite=Strict; Path=/"
            return self.send(200, {}, headers=[("Set-Cookie", cookie)])

    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pms.webapp")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--news", action="store_true", help="fetch live sector headlines")
    ap.add_argument("--out", default="out")
    ap.add_argument("--reset-passwords", action="store_true")
    ap.add_argument("--llm", action="store_true", help="add the Gemini strategy agent")
    ap.add_argument("--llm-cache", default="llm_cache.json")
    args = ap.parse_args(argv)
    print("simulating two years for 50 accounts...", flush=True)
    out = Path(args.out)
    advisor = StrategyAgent.from_env(args.llm_cache) if args.llm else None
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    # Short timeouts: these calls happen while somebody is watching.
    gemini = GeminiClient(key, min_interval=2.0, retries=1, timeout=45) if key else None
    print(f"Gemini agents: {'ON (' + gemini.model + ')' if gemini else 'off, no GEMINI_API_KEY'}")
    app = App(generate_market(args.seed), generate_clients(args.seed), args.news, out / "db",
              advisor, args.seed, gemini)
    if advisor:
        print("strategy agent", advisor.stats)
    if args.reset_passwords:
        app.users = {}
    plain = app.create_users()
    creds = out / "credentials.txt"
    if plain:
        app.store.write_private(creds, "".join(f"{u}  {p}\n" for u, p in plain.items()))
        if ADMIN in plain:
            print(f"admin password: {plain[ADMIN]}")
        print(f"new logins written to {creds}")
    else:
        print(f"using saved users; passwords are in {creds} (--reset-passwords for new ones)")
    app.cache.warm(sorted(app.book))  # prepare every client in the background
    print(f"open http://localhost:{args.port}   (Ctrl+C to stop)", flush=True)
    try:
        ThreadingHTTPServer((args.host, args.port), make_handler(app)).serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
