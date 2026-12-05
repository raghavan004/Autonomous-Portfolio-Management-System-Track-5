"""SIMULATED news about the fictional issuers, and the agent that reads it.

A story is written from what happened in the market on day d, is published after
that day's close, and may influence decisions from day d+1 onwards only.
"""
import random

HALF_LIFE, WINDOW, NEWS_WEIGHT, AVOID_BELOW = 10, 30, 0.25, -0.5

TEMPLATES = {
    "downgrade": (-0.8, ("Rating agency cuts {issuer} on weaker cash flows",
                         "{issuer} downgraded as debt concerns grow")),
    "halt": (-0.6, ("Exchange halts {issuer} paper pending clarification",
                    "Trading in {issuer} suspended; disclosure awaited")),
    "resume": (0.1, ("Trading resumes in {issuer}",)),
    "crash": (-0.7, ("{issuer} sinks as investors react to {sector} worries",
                     "Heavy selling hits {issuer}")),
    "rally": (0.6, ("{issuer} jumps on upbeat {sector} outlook",
                    "Strong order talk lifts {issuer}")),
}


def story(day, iid, ins, kind, rng):
    sentiment, texts = TEMPLATES[kind]
    return dict(day=day, id=iid, issuer=ins.issuer, sector=ins.sector, kind=kind,
                sentiment=sentiment, simulated=True,
                headline="[SIMULATED] " + rng.choice(texts).format(issuer=ins.issuer,
                                                                    sector=ins.sector))


def day_news(day, before, after, instruments):
    """Stories for one day, depending only on that day's and the previous day's quotes."""
    rng, out = random.Random(day * 7919 + 17), []
    for iid, q in after.items():
        old, ins = before[iid], instruments[iid]
        move = q.price / old.price - 1
        kinds = []
        if q.rating > old.rating:
            kinds.append("downgrade")
        if q.tradable != old.tradable:
            kinds.append("resume" if q.tradable else "halt")
        if abs(move) >= 0.06:
            kinds.append("crash" if move < 0 else "rally")
        out += [story(day, iid, ins, k, rng) for k in kinds]
    return out


class NewsAgent:
    def __init__(self):
        self.stories = []

    def publish(self, stories):
        self.stories += stories

    def sentiment(self, day):
        """iid -> (decayed sentiment in [-1, 1], headlines), from stories before `day`."""
        out = {}
        for s in reversed(self.stories):
            age = day - s["day"]
            if age > WINDOW:
                break
            if age < 1:
                continue
            value, heads = out.get(s["id"], (0.0, []))
            value += s["sentiment"] * 0.5 ** ((age - 1) / HALF_LIFE)
            out[s["id"]] = (value, (heads + [f"day {s['day']}: {s['headline']}"])[:2])
        return {i: (max(-1.0, min(1.0, v)), h) for i, (v, h) in out.items()}
