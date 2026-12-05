"""The strategy agent with a fake model: no network and no key needed."""
import io
import json
import urllib.error

import pytest

from pms import llm
from pms.audit import audit
from pms.market import generate_clients, generate_market
from pms.orchestrator import simulate


@pytest.fixture(scope="module")
def world():
    return generate_market(7, 130), generate_clients(7, 12)


def reply(view, ids):
    return json.dumps({"views": [{"id": i, "view": view, "reason": "r"} for i in ids]})


def test_reckless_model_cannot_cause_a_violation(world, tmp_path):
    market, clients = world
    greedy = llm.StrategyAgent(lambda s, u: reply(999, market.instruments), tmp_path / "c.json")
    result = simulate(market, clients, advisor=greedy)
    assert greedy.stats["api_calls"] == 6
    assert audit(market, clients, result.journal, result.accounts) == []
    assert any(d.get("llm_view") == 1.0 for d in result.decisions)  # clamped


def test_negative_views_stop_buying(world, tmp_path):
    market, clients = world
    bearish = llm.StrategyAgent(lambda s, u: reply(-1, market.instruments), tmp_path / "c.json")
    result = simulate(market, clients, advisor=bearish)
    assert not [f for f in result.journal if f.side == "BUY" and f.day >= 21]


def test_cached_replay_is_identical_without_any_model(world, tmp_path):
    market, clients = world
    path = tmp_path / "c.json"
    live = llm.StrategyAgent(lambda s, u: reply(0.5, list(market.instruments)[:9]), path)
    first = simulate(market, clients, advisor=live)
    replay = llm.StrategyAgent(None, path)
    assert simulate(market, clients, advisor=replay).journal == first.journal
    assert replay.stats["cache_hits"] == 6 and replay.stats["fallbacks"] == 0


@pytest.mark.parametrize("text", ["", "no", "[]", '{"views": 3}', "null"])
def test_garbage_falls_back_to_rules_and_stops_calling(world, tmp_path, text):
    market, clients = world
    broken = llm.StrategyAgent(lambda s, u: text, tmp_path / "c.json")
    result = simulate(market, clients, advisor=broken)
    assert result.journal == simulate(market, clients).journal
    assert broken.stats["api_calls"] == llm.MAX_FAILURES and broken.stats["fallbacks"] == 6
    assert not (tmp_path / "c.json").exists()


def test_bad_entries_are_dropped():
    text = ('{"views":[{"id":"A","view":NaN},{"id":"Z","view":1},{"id":"A","view":true},'
            '{"id":["A"],"view":1},{"id":"B","view":-7},5]}')
    assert llm.parse_views(text, {"A", "B"}) == {"B": (-1.0, "")}


def test_prompt_has_no_future_data(world, tmp_path):
    market, clients = world
    prompts = []

    def record(system, user):
        prompts.append(user)
        return reply(0, [])

    simulate(market, clients, advisor=llm.StrategyAgent(record, tmp_path / "a.json"))
    full, prompts[:] = list(prompts), []
    short = type(market)(market.instruments, market.days[:43])
    simulate(short, clients, advisor=llm.StrategyAgent(record, tmp_path / "b.json"))
    assert prompts == full[:2]


def test_client_sends_key_in_header_only(monkeypatch):
    seen = {}

    class Response(io.BytesIO):
        def __exit__(self, *a):
            return False

    def fake(request, timeout):
        seen.update(url=request.full_url, key=request.get_header("X-goog-api-key"),
                    body=json.loads(request.data))
        return Response(json.dumps({"candidates": [{"content": {"parts": [
            {"text": "thinking", "thought": True}, {"text": "ok"}]}}]}).encode())

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake)
    assert llm.GeminiClient("SECRET", "m", min_interval=0)("sys", "usr") == "ok"
    assert seen["key"] == "SECRET" and "SECRET" not in seen["url"]
    assert "temperature" not in seen["body"]["generationConfig"]


def test_client_reports_bad_key(monkeypatch):
    def fake(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 400, "bad", {}, io.BytesIO(b"bad key"))

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake)
    with pytest.raises(llm.LLMError, match="HTTP 400: bad key"):
        llm.GeminiClient("x", min_interval=0)("s", "u")
