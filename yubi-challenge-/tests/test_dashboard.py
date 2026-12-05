import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from pms import insights, news
from pms.market import generate_clients, generate_market
from pms.webapp import App, make_handler


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    app = App(generate_market(7, 300), generate_clients(7, 6),
              data_dir=tmp_path_factory.mktemp("db"))
    for user in ("admin", "C000", "C001"):
        app.set_password(user, "pw-" + user)
    return app


@pytest.fixture(scope="module")
def url(app):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def call(url, cookie="", body=None, ctype="application/json"):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Cookie": cookie, "Content-Type": ctype})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def login(url, user):
    status, _, headers = call(url + "/api/login", body={"user": user, "password": "pw-" + user})
    assert status == 200 and "HttpOnly" in headers["Set-Cookie"]
    return headers["Set-Cookie"].split(";")[0]


@pytest.mark.parametrize("path", ["/api/me", "/api/client?id=C000", "/api/overview",
                                  "/api/stress?target=ALL"])
def test_data_requires_login(url, path):
    assert call(url + path)[0] == 401
    assert call(url + path, "session=forged")[0] == 401


def test_clients_are_isolated(url):
    cookie = login(url, "C000")
    own = json.loads(call(url + "/api/client", cookie)[1])
    assert own["client"] == "C000" and {t["client_id"] for t in own["trades"]} == {"C000"}
    assert {d["client"] for d in own["decisions"]} == {"C000"}
    for path in ("/api/client?id=C001", "/api/stress?id=C001&target=ALL", "/api/overview"):
        assert call(url + path, cookie)[0] == 403


def test_admin_logout_and_static(url):
    cookie = login(url, "admin")
    assert len(json.loads(call(url + "/api/overview", cookie)[1])["clients"]) == 6
    assert call(url + "/api/client?id=C001", cookie)[0] == 200
    assert call(url + "/api/client?id=NOPE", cookie)[0] == 404
    assert call(url + "/api/logout", cookie, body={})[0] == 200
    assert call(url + "/api/me", cookie)[0] == 401
    assert call(url + "/")[0] == 200
    assert call(url + "/../webapp.py", cookie)[0] == 401  # logged out: nothing served


def test_bad_logins_lock_and_forms_are_refused(url, app):
    assert call(url + "/api/login", body={"user": "C001"})[0] == 400
    assert call(url + "/api/login", body={}, ctype="text/plain")[0] == 415
    for _ in range(5):
        assert call(url + "/api/login", body={"user": "C001", "password": "no"})[0] == 401
    assert app.login("C001", "pw-C001") is None
    app.failures.clear()


def test_views_are_read_only_and_consistent(app):
    market, mandate = app.market, app.book["C002"]
    account = app.result.accounts["C002"]
    before = (account.cash, dict(account.holdings), len(app.result.journal))
    data = app.client("C002")
    insights.stress(market, mandate, account, "ALL", -50, 4)
    assert (account.cash, account.holdings, len(app.result.journal)) == before
    f = data["forecast"]
    assert all(a <= b <= c for a, b, c in zip(f["p5"], f["p50"], f["p95"]))
    assert 0 <= f["backtest_hits"] <= f["backtest_trials"]
    assert insights.forecast(market, account) == f
    filled = sum(d["filled"] for d in app.result.decisions)
    assert filled == sum(x.qty for x in app.result.journal)


def test_stress_effects_and_validation(app):
    market, mandate = app.market, app.book["C002"]
    account = app.result.accounts["C002"]
    same = insights.stress(market, mandate, account, "ALL")
    assert same["nav_before"] == same["nav_after"]
    worse = insights.stress(market, mandate, account, "ALL", -30, 4)
    assert worse["nav_after"] < worse["nav_before"] and worse["breaches"] and worse["sells"]
    for bad in (("NOPE", 0, 0), ("ALL", float("nan"), 0), ("ALL", -99, 0), ("ALL", 0, 9)):
        with pytest.raises(ValueError):
            insights.stress(market, mandate, account, *bad)


def test_news_parsing_is_defensive():
    feed = (b"<rss><channel><item><title>A</title><link>https://x.test/a</link></item>"
            b"<item><title>B</title><link>javascript:alert(1)</link></item></channel></rss>")
    assert [i["title"] for i in news.parse(feed)] == ["A"]
    with pytest.raises(ValueError):
        news.parse(b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>')


def test_market_endpoints_need_login_and_serve_all_instruments(url):
    for path in ("/api/market", "/api/outlook?instrument=EQ00"):
        assert call(url + path)[0] == 401
    cookie = login(url, "C000")
    data = json.loads(call(url + "/api/market", cookie)[1])["instruments"]
    assert len(data) == 60
    assert json.loads(call(url + "/api/outlook?instrument=EQ00", cookie)[1])["bands"]["p50"]
    assert call(url + "/api/outlook?instrument=NOPE", cookie)[0] == 404
    own = json.loads(call(url + "/api/client", cookie)[1])["report"]
    assert own["profit"] == own["realised"] + own["unrealised"]


def test_trading_needs_login_and_own_account(url):
    order = {"instrument": "EQ00", "side": "BUY", "qty": 1}
    assert call(url + "/api/order", body=order)[0] == 401
    assert call(url + "/api/preview?instrument=EQ00&side=BUY&qty=1")[0] == 401
    cookie = login(url, "C000")
    assert call(url + "/api/order", cookie, body={**order, "id": "C001"})[0] == 403
    assert call(url + "/api/reset", cookie, body={"id": "C001"})[0] == 403
    assert call(url + "/api/order", cookie, body={**order, "qty": "1"})[0] == 400
    assert call(url + "/api/order", cookie, body=order, ctype="text/plain")[0] == 415
    assert call(url + "/api/preview?instrument=EQ00&side=BUY&qty=x", cookie)[0] == 400
    assert call(url + "/api/sandbox", cookie)[0] == 200


def test_live_access_control(url):
    assert call(url + "/api/live")[0] == 401
    assert call(url + "/api/live", body={"action": "pause"})[0] == 401
    cookie = login(url, "C000")
    assert call(url + "/api/live?id=C001", cookie)[0] == 403
    assert call(url + "/api/live", cookie)[0] == 200
    assert call(url + "/api/live", cookie, body={"action": "pause"})[0] == 403
    admin = login(url, "admin")
    assert call(url + "/api/live", admin, body={"action": "pause"})[0] == 200
    assert call(url + "/api/live", admin, body={"action": "nope"})[0] == 400


def test_ask_gemini_access_and_own_data_only(url, app):
    from pms.committee import Assistant

    question = {"question": "why?"}
    assert call(url + "/api/ask", body=question)[0] == 401
    cookie = login(url, "C000")
    assert call(url + "/api/ask", cookie, body=question)[0] == 404  # Gemini off
    seen = []
    app.assistant = Assistant(lambda s, u: seen.append(u) or '{"answer":"fine"}', gap=0)
    try:
        assert call(url + "/api/ask", cookie, body={**question, "id": "C001"})[0] == 403
        status, body, _ = call(url + "/api/ask", cookie, body=question)
        assert status == 200 and json.loads(body)["answer"] == "fine"
        assert '"client": "C000"' in seen[0] and "C001" not in seen[0]
    finally:
        app.assistant = None
