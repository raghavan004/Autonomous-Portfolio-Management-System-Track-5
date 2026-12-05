"""LLM committee and assistant with a fake model."""
import io
import json
import urllib.error

import pytest

from pms import llm
from pms.audit import audit
from pms.committee import ASSISTANT_PROMPT, CRITIC_PROMPT, Assistant, Committee, merge
from pms.live import MAX_FAILURES, LiveMarket
from pms.market import Market, generate_clients, generate_market
from pms.orchestrator import simulate


@pytest.fixture(scope="module")
def world():
    market, clients = generate_market(7, 120), generate_clients(7, 9)
    return market, clients, simulate(market, clients)


class Fake:
    def __init__(self, analyst=1.0, critic=-1.0, ids=("EQ00", "EQ01")):
        self.analyst, self.critic, self.ids, self.calls = analyst, critic, ids, []

    def __call__(self, system, user):
        self.calls.append((system, user))
        if system == ASSISTANT_PROMPT:
            return json.dumps({"answer": "ok"})
        view = self.critic if system == CRITIC_PROMPT else self.analyst
        return json.dumps({"views": [{"id": i, "view": view, "reason": "r"} for i in self.ids]})


def test_critic_can_only_make_views_more_cautious():
    analyst = {"A": (0.8, "x"), "B": (-0.9, "y")}
    out = merge(analyst, {"A": (-0.2, "risk"), "B": (1.0, "no"), "C": (-1.0, "new")})
    assert out == {"A": (-0.2, "Critic: risk"), "B": (-0.9, "y")}


def test_second_agent_reads_the_first(world):
    fake = Fake()
    Committee(fake).meet("TABLE", world[0].instruments)
    assert len(fake.calls) == 2 and "ANALYST PROPOSAL" in fake.calls[1][1]


def drive(world, committee, ticks):
    now = [0.0]
    live = LiveMarket(world[0], world[2], seed=7, clock=lambda: now[0], committee=committee)
    for _ in range(ticks):
        now[0] += 5
        live.snapshot()
        if live.meeting:
            live.meeting.join()
    return live


def test_committee_veto_stops_live_buying_and_audit_stays_clean(world):
    market, clients, result = world
    ids = tuple(market.instruments)
    live = drive(world, Committee(Fake(ids=ids)), 30)
    assert live.snapshot()["llm"]["minutes"]["critic"]
    new = live.engine.gate.journal[len(result.journal):]
    assert not [f for f in new if f.side == "BUY" and f.day > 121]
    full = Market(market.instruments, generate_market(7, 150).days)
    assert audit(full, clients, live.engine.gate.journal, live.engine.accounts) == []
    assert result.views == {}


def test_failing_model_never_stops_the_market(world):
    def broken(system, user):
        raise llm.LLMError("HTTP 429: quota")

    live = drive(world, Committee(broken), 90)
    snap = live.snapshot()
    assert snap["tick"] >= 90 and live.meetings == MAX_FAILURES
    assert "429" in snap["llm"]["error"] and snap["llm"]["minutes"] is None


def test_assistant_limits_and_validation():
    now = [0.0]
    bot = Assistant(Fake(), clock=lambda: now[0])
    assert bot.ask("u", " hi ", {"a": 1}) == "ok"
    with pytest.raises(ValueError):
        bot.ask("u", "again", {})
    assert bot.ask("other", "hi", {}) == "ok"
    for bad in ("", "   ", "x" * 501):
        with pytest.raises(ValueError):
            bot.ask("u", bad, {})
    now[0] = 10
    with pytest.raises(llm.LLMError):
        Assistant(lambda s, u: "not json").ask("u", "q", {})


def test_unknown_default_model_falls_back_once(monkeypatch):
    urls = []

    def fake(request, timeout):
        urls.append(request.full_url)
        if llm.DEFAULT_MODEL in request.full_url:
            raise urllib.error.HTTPError(request.full_url, 404, "no", {}, io.BytesIO(b"nf"))

        class Response(io.BytesIO):
            def __exit__(self, *a):
                return False

        return Response(b'{"candidates":[{"content":{"parts":[{"text":"ok"}]}}]}')

    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(llm.urllib.request, "urlopen", fake)
    client = llm.GeminiClient("k", min_interval=0)
    assert client("s", "u") == "ok" and client.model == llm.FALLBACK_MODEL and len(urls) == 2
