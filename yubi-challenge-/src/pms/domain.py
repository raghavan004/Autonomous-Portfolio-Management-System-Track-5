"""Core types. All money is integer paise; all limits are integer basis points."""
from dataclasses import dataclass, field

BPS = 10_000
ASSET_CLASSES = ("EQUITY", "CORP_DEBT", "GOVT")
SIDES = ("BUY", "SELL")


@dataclass(frozen=True)
class Instrument:
    id: str
    asset_class: str
    sector: str
    issuer: str
    lot: int
    adv: int  # average daily volume, units


@dataclass(frozen=True)
class Quote:
    price: int       # paise per unit
    rating: int      # risk rating, 1 (safest) to 5
    tradable: bool = True


@dataclass(frozen=True)
class Mandate:
    client_id: str
    profile: str
    initial_cash: int
    max_rating: int                 # suitability: highest rating that may be bought
    max_avg_risk_x100: int          # NAV-weighted rating (cash = 0), times 100
    min_cash_bps: int
    issuer_cap_bps: int             # per non-government issuer
    sector_cap_bps: int             # per non-government sector
    class_cap_bps: dict = field(default_factory=dict)
    restricted_sectors: frozenset = frozenset()
    restricted_issuers: frozenset = frozenset()
    max_turnover_bps: int = 5_000   # discretionary traded value per 21 days / NAV


@dataclass(frozen=True)
class Order:
    client_id: str
    instrument_id: str
    side: str
    qty: int
    reason: str  # "REBALANCE" or "REMEDIATE"


@dataclass(frozen=True)
class Fill:
    day: int
    client_id: str
    instrument_id: str
    side: str
    qty: int
    price: int
    fee: int
    reason: str
