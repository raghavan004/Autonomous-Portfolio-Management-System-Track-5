import csv
import json

import pytest

from pms.__main__ import main
from pms.audit import audit
from pms.compliance import breaches
from pms.data_io import DataError, load, save
from pms.domain import Fill, Quote
from pms.market import Market, generate_clients, generate_market
from pms.orchestrator import simulate


def run(market, clients):
    result = simulate(market, clients)
    assert audit(market, clients, result.journal, result.accounts) == []
    return result


@pytest.fixture(scope="module")
def base():
    market, clients = generate_market(7, 504), generate_clients(7, 50)
    return market, clients, run(market, clients)


def test_two_years_fifty_accounts_clean(base):
    market, clients, result = base
    assert len(result.accounts) == 50 and len(result.day_seconds) == 504
    assert result.journal
    assert all(a.cash >= 0 and all(q > 0 for q in a.holdings.values())
               for a in result.accounts.values())
    assert not [b for b in result.open_breaches if b[0] == 503]


@pytest.mark.parametrize("seed", [1, 2, 3, 101, 9999])
def test_unseen_seeds(seed):
    run(generate_market(seed, 150), generate_clients(seed, 20))


def test_deterministic(base):
    market, clients, result = base
    again = simulate(generate_market(7, 504), generate_clients(7, 50))
    assert again.journal == result.journal


def test_no_lookahead(base):
    market, clients, result = base
    short = simulate(Market(market.instruments, market.days[:100]), clients)
    assert short.journal == [f for f in result.journal if f.day < 100]


def shock(market, start, end, change):
    days = [{i: (change(i, q) if start <= d < end else q) for i, q in day.items()}
            for d, day in enumerate(market.days)]
    return Market(market.instruments, days)


def test_mass_downgrade_is_remediated():
    market, clients = generate_market(3, 120), generate_clients(3, 12)
    crashed = shock(market, 60, 120,
                    lambda i, q: q if i.startswith("GS") else Quote(q.price // 2, 5, True))
    result = run(crashed, clients)
    assert result.detected_breach_days > 0
    for c in clients:
        left = breaches(result.accounts[c.client_id], crashed.days[-1],
                        crashed.instruments, c)
        assert left == []


def test_halted_and_downgraded_persists_until_trading_resumes():
    market, clients = generate_market(3, 120), generate_clients(3, 12)
    frozen = shock(market, 60, 70, lambda i, q: Quote(q.price, 5, False))
    result = run(frozen, clients)
    assert not [f for f in result.journal if 60 <= f.day < 70]
    assert any(60 <= d < 70 for d, _, _ in result.open_breaches)  # reported, not hidden


def test_market_closed_throughout():
    market = shock(generate_market(1, 20), 0, 20, lambda i, q: Quote(q.price, q.rating, False))
    assert run(market, generate_clients(1, 5)).journal == []


def test_one_day_one_account():
    run(generate_market(1, 1), generate_clients(1, 1))


def test_auditor_catches_tampering(base):
    market, clients, result = base
    f = result.journal[0]
    forged = [Fill(f.day, f.client_id, f.instrument_id, f.side, f.qty * 10**6,
                   f.price, f.fee, f.reason)]
    assert audit(market, clients, forged, {})
    assert audit(market, clients, result.journal[1:], result.accounts)


def test_csv_round_trip_gives_identical_journal(tmp_path):
    market, clients = generate_market(5, 40), generate_clients(5, 8)
    save(tmp_path, market, clients)
    assert simulate(*load(tmp_path)).journal == simulate(market, clients).journal


@pytest.mark.parametrize("column,value", [
    ("price_paise", "0"), ("price_paise", "-1"), ("price_paise", "nan"),
    ("rating", "9"), ("tradable", "yes"), ("id", "GHOST")])
def test_bad_market_data_rejected(tmp_path, column, value):
    save(tmp_path, generate_market(1, 2), generate_clients(1, 2))
    path = tmp_path / "quotes.csv"
    rows = list(csv.DictReader(path.open()))
    rows[0][column] = value
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(DataError):
        load(tmp_path)


@pytest.mark.parametrize("patch", [
    {"class_cap_bps": {}}, {"min_cash_bps": 1.5}, {"issuer_cap_bps": 20000}])
def test_bad_client_data_rejected(tmp_path, patch):
    save(tmp_path, generate_market(1, 2), generate_clients(1, 2))
    path = tmp_path / "clients.json"
    rows = json.loads(path.read_text())
    rows[0].update(patch)
    path.write_text(json.dumps(rows))
    with pytest.raises(DataError):
        load(tmp_path)


def test_cli(tmp_path):
    assert main(["--days", "10", "--accounts", "3", "--out", str(tmp_path)]) == 0
    assert (tmp_path / "report.html").exists()
    assert main(["--data", str(tmp_path / "missing"), "--out", str(tmp_path)]) == 2


def test_profiles_actually_differ(base):
    """Regression: sovereign paper once crowded equity out of every portfolio."""
    market, clients, result = base

    def equity_share(profile):
        shares = []
        for c in (c for c in clients if c.profile == profile):
            a, quotes = result.accounts[c.client_id], market.days[-1]
            value = sum(q * quotes[i].price for i, q in a.holdings.items()
                        if market.instruments[i].asset_class == "EQUITY")
            shares.append(value / a.nav(quotes))
        return sum(shares) / len(shares)

    assert equity_share("CONSERVATIVE") == 0
    assert equity_share("AGGRESSIVE") > equity_share("MODERATE") > 0.15

    for c in clients:  # corporate debt must not be starved either
        if c.profile != "CONSERVATIVE":
            kinds = {market.instruments[i].asset_class
                     for i in result.accounts[c.client_id].holdings}
            assert kinds == {"EQUITY", "CORP_DEBT", "GOVT"}
