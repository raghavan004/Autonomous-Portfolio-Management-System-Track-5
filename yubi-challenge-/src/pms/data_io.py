"""CSV/JSON loading with strict validation, so unseen data fails loudly, not silently."""
import csv
import json
from pathlib import Path

from .domain import ASSET_CLASSES, BPS, Instrument, Mandate, Quote
from .market import Market


class DataError(ValueError):
    pass


def _int(value, name, lo, hi=10**18):
    if isinstance(value, bool) or isinstance(value, float):
        raise DataError(f"{name}: expected an integer, got {value!r}")
    try:
        out = int(value)
    except (TypeError, ValueError):
        raise DataError(f"{name}: expected an integer, got {value!r}") from None
    if not lo <= out <= hi:
        raise DataError(f"{name}: {out} outside [{lo}, {hi}]")
    return out


def save(directory, market, clients):
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "instruments.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "asset_class", "sector", "issuer", "lot", "adv"])
        for i in market.instruments.values():
            w.writerow([i.id, i.asset_class, i.sector, i.issuer, i.lot, i.adv])
    with open(d / "quotes.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["day", "id", "price_paise", "rating", "tradable"])
        for day, quotes in enumerate(market.days):
            for iid, q in quotes.items():
                w.writerow([day, iid, q.price, q.rating, int(q.tradable)])
    rows = [{**c.__dict__, "restricted_sectors": sorted(c.restricted_sectors),
             "restricted_issuers": sorted(c.restricted_issuers)} for c in clients]
    (d / "clients.json").write_text(json.dumps(rows, indent=1))


def load(directory):
    d = Path(directory)
    instruments = {}
    with open(d / "instruments.csv", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["id"] in instruments or r["asset_class"] not in ASSET_CLASSES:
                raise DataError(f"bad or duplicate instrument {r['id']}")
            instruments[r["id"]] = Instrument(
                r["id"], r["asset_class"], r["sector"], r["issuer"],
                _int(r["lot"], "lot", 1), _int(r["adv"], "adv", 0))
    by_day = {}
    with open(d / "quotes.csv", newline="") as fh:
        for r in csv.DictReader(fh):
            day, iid = _int(r["day"], "day", 0), r["id"]
            quotes = by_day.setdefault(day, {})
            if iid not in instruments or iid in quotes:
                raise DataError(f"unknown or duplicate quote {iid} on day {day}")
            quotes[iid] = Quote(_int(r["price_paise"], "price", 1),
                                _int(r["rating"], "rating", 1, 5),
                                bool(_int(r["tradable"], "tradable", 0, 1)))
    if sorted(by_day) != list(range(len(by_day))) or not by_day:
        raise DataError("days must be contiguous and start at 0")
    for day, quotes in by_day.items():
        if len(quotes) != len(instruments):
            raise DataError(f"day {day}: every instrument needs a quote")
    clients = []
    for r in json.loads((d / "clients.json").read_text()):
        try:
            clients.append(Mandate(
                client_id=str(r["client_id"]), profile=str(r["profile"]),
                initial_cash=_int(r["initial_cash"], "initial_cash", 1),
                max_rating=_int(r["max_rating"], "max_rating", 0, 5),
                max_avg_risk_x100=_int(r["max_avg_risk_x100"], "avg_risk", 0, 500),
                min_cash_bps=_int(r["min_cash_bps"], "min_cash", 0, BPS),
                issuer_cap_bps=_int(r["issuer_cap_bps"], "issuer_cap", 0, BPS),
                sector_cap_bps=_int(r["sector_cap_bps"], "sector_cap", 0, BPS),
                class_cap_bps=_class_caps(r["class_cap_bps"]),
                restricted_sectors=frozenset(r["restricted_sectors"]),
                restricted_issuers=frozenset(r["restricted_issuers"]),
                max_turnover_bps=_int(r["max_turnover_bps"], "turnover", 0, 100 * BPS)))
        except KeyError as exc:
            raise DataError(f"client is missing field {exc}") from None
    if not clients or len({c.client_id for c in clients}) != len(clients):
        raise DataError("clients must be non-empty with unique ids")
    return Market(instruments, [by_day[k] for k in range(len(by_day))]), clients


def _class_caps(raw):
    # A missing class must not silently mean "unlimited".
    if not isinstance(raw, dict) or set(raw) != set(ASSET_CLASSES):
        raise DataError(f"class_cap_bps must list exactly {ASSET_CLASSES}")
    return {k: _int(v, "class_cap", 0, BPS) for k, v in raw.items()}
