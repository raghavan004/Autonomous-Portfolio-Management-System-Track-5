"""News timing, persistence, cache and queue."""
import threading
import time

import pytest

from pms import insights
from pms.cache import WarmCache
from pms.market import generate_clients, generate_market
from pms.newsfeed import NewsAgent
from pms.orchestrator import simulate
from pms.store import JsonStore
from pms.webapp import App


def item(day, sentiment):
    return dict(day=day, id="X", sentiment=sentiment, headline="h")


def test_news_is_invisible_until_the_next_day_and_decays():
    agent = NewsAgent()
    agent.publish([item(5, -0.8)])
    assert agent.sentiment(5) == {}
    assert agent.sentiment(6)["X"][0] == -0.8
    assert agent.sentiment(16)["X"][0] == pytest.approx(-0.4)
    assert agent.sentiment(40) == {}
    agent.publish([item(40, -0.8), item(40, -0.8)])
    assert agent.sentiment(41)["X"][0] == -1.0  # clamped


def test_news_changes_decisions_and_is_labelled():
    market, clients = generate_market(7, 300), generate_clients(7, 20)
    on, off = simulate(market, clients), simulate(market, clients, use_news=False)
    assert on.journal != off.journal
    assert on.news and all(s["headline"].startswith("[SIMULATED]") for s in on.news)
    assert any(d.get("headlines") for d in on.decisions)
    assert not [d for d in on.decisions
                if d["side"] == "BUY" and d.get("news", 0) < -0.51]
    for d in on.decisions:
        assert all(int(h.split()[1].rstrip(":")) < d["day"] for h in d.get("headlines", []))


def test_event_simulator_is_read_only_and_stops_buying_on_bad_news():
    market, clients = generate_market(7, 200), generate_clients(7, 6)
    result = simulate(market, clients)
    before = (len(result.journal), len(result.news), dict(result.accounts["C002"].holdings))
    out = insights.simulate_event(market, clients[2], result, "EQUITY", -20, 4)
    assert (len(result.journal), len(result.news),
            result.accounts["C002"].holdings) == before
    assert out["headlines"]
    assert not [o for o in out["after"] if o["side"] == "BUY" and o["id"].startswith("EQ")]


def test_users_persist_and_passwords_are_not_stored(tmp_path):
    market, clients = generate_market(1, 30), generate_clients(1, 3)
    first = App(market, clients, data_dir=tmp_path)
    plain = first.create_users()
    second = App(market, clients, data_dir=tmp_path)
    assert second.create_users() == {}
    assert second.login("C001", plain["C001"])
    raw = (tmp_path / "users.json").read_text() + (tmp_path / "activity.jsonl").read_text()
    assert not any(p in raw for p in plain.values())
    assert second.store.recent()[0]["action"] == "login"


def test_log_survives_a_corrupt_line(tmp_path):
    store = JsonStore(tmp_path)
    store.log("a", "one")
    with open(store.log_path, "a") as fh:
        fh.write("{broken\n")
    store.log("a", "two")
    assert [r["action"] for r in store.recent()] == ["two", "one"]


def test_cache_computes_once_under_concurrency_and_evicts():
    calls = []

    def slow(key):
        calls.append(key)
        time.sleep(0.05)
        return key * 2

    cache = WarmCache(slow, capacity=2)
    threads = [threading.Thread(target=cache.get, args=(1,)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert calls == [1] and cache.stats()["hits"] == 7
    cache.warm([2, 3])
    cache.jobs.join()
    assert cache.stats()["cached"] == 2 and cache.get(1) == 2 and calls == [1, 2, 3, 1]


def test_cache_does_not_keep_failures():
    attempts = []

    def flaky(key):
        attempts.append(key)
        if len(attempts) == 1:
            raise RuntimeError("once")
        return key

    cache = WarmCache(flaky)
    with pytest.raises(RuntimeError):
        cache.get("k")
    assert cache.get("k") == "k"
