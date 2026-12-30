"""Parse Eversource NH rates and decide which ones apply. No Home Assistant imports.

All per-kWh values in this module are in cents.
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from html.parser import HTMLParser
from typing import Any

from .const import SOURCE_FILE, SOURCE_LIVE, SOURCE_MANUAL

# Eversource says NH delivery rates typically change on these (month, day) dates.
DELIVERY_CHANGE_DATES = ((1, 1), (2, 1), (8, 1), (10, 1))

_LABELS = (
    ("distribution", "distribution"),
    ("regulatory reconciliation", "regulatory_reconciliation"),
    ("pole plant", "pole_plant"),
    ("transmission", "transmission"),
    ("stranded cost", "stranded_cost"),
    ("system benefits", "system_benefits"),
)
# Stranded cost + system benefits also tell the NH page apart from CT and MA.
_REQUIRED = {"distribution", "transmission", "stranded_cost", "system_benefits"}


class RateParseError(ValueError):
    """The source did not contain rates in a form we trust."""


@dataclass(frozen=True)
class SupplyPeriod:
    """Default energy service price for a date range."""

    start: date
    end: date
    cents: float


@dataclass(frozen=True)
class DeliveryRates:
    """Rate R delivery charges."""

    components: dict[str, float]
    customer_charge: float

    @property
    def total(self) -> float:
        """Return the sum of the per-kWh charges."""
        return sum(self.components.values())


@dataclass(frozen=True)
class RateFile:
    """The dated rate file shipped with, and published by, the repository."""

    updated: date
    supply: list[SupplyPeriod]
    delivery: list[tuple[date, DeliveryRates]]


@dataclass
class LiveRates:
    """What Eversource's website last told us."""

    supply: list[SupplyPeriod] = field(default_factory=list)
    delivery: DeliveryRates | None = None
    # First day the current delivery values were seen, and last day confirmed.
    delivery_since: date | None = None
    delivery_checked: date | None = None

    def record_delivery(self, rates: DeliveryRates, today: date) -> None:
        """Store delivery rates, tracking when they last changed."""
        if rates != self.delivery:
            self.delivery = rates
            self.delivery_since = today
        self.delivery_checked = today

    def as_dict(self) -> dict[str, Any]:
        """Serialize for storage."""
        return {
            "supply": [
                {
                    "start": p.start.isoformat(),
                    "end": p.end.isoformat(),
                    "cents": p.cents,
                }
                for p in self.supply
            ],
            "delivery": asdict(self.delivery) if self.delivery else None,
            "delivery_since": _iso(self.delivery_since),
            "delivery_checked": _iso(self.delivery_checked),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LiveRates:
        """Restore from storage."""
        return cls(
            supply=[
                SupplyPeriod(_date(p["start"]), _date(p["end"]), p["cents"])
                for p in data["supply"]
            ],
            delivery=DeliveryRates(**data["delivery"]) if data["delivery"] else None,
            delivery_since=_opt_date(data["delivery_since"]),
            delivery_checked=_opt_date(data["delivery_checked"]),
        )


@dataclass(frozen=True)
class CurrentRates:
    """The rates that apply today."""

    supply: float
    supply_source: str
    supply_end: date | None
    delivery: float
    delivery_source: str
    components: dict[str, float]
    customer_charge: float
    stale: tuple[str, ...]

    @property
    def total(self) -> float:
        """Return the all-in marginal price."""
        return self.supply + self.delivery


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _date(value: str) -> date:
    return date.fromisoformat(value)


def _opt_date(value: str | None) -> date | None:
    return _date(value) if value else None


class _PageParser(HTMLParser):
    """Collect table rows and visible text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self.text: list[str] = []
        self._cell: list[str] | None = None
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "table":
            self._cell = None
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self._cell = None
            self.tables[-1].append([])
        elif tag in ("td", "th") and self.tables and self.tables[-1]:
            self._cell = []
            self.tables[-1][-1].append("")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in ("td", "th", "tr", "table"):
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        self.text.append(data)
        if self._cell is not None:
            self._cell.append(data)
            self.tables[-1][-1][-1] = _clean(" ".join(self._cell))


def _clean(text: str) -> str:
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_page(html: str) -> _PageParser:
    parser = _PageParser()
    parser.feed(html)
    parser.close()
    return parser


_VALUE = re.compile(
    r"(?P<sign>[-(]?)\s*(?P<usd>\$?)\s*(?P<neg>-?)\s*(?P<num>\d*\.\d+|\d+)"
)


def _money(cell: str, *, per_kwh: bool) -> float:
    """Return cents for a per-kWh cell, or dollars for a monthly one."""
    match = _VALUE.search(cell)
    if not match:
        raise RateParseError(f"No number in {cell!r}")
    value = float(match["num"])
    if match["sign"] or match["neg"]:
        value = -value
    dollars = bool(match["usd"])
    if not per_kwh:
        if not dollars:
            raise RateParseError(f"Expected dollars in {cell!r}")
        return value
    if dollars:
        return round(value * 100, 6)
    if "¢" in cell or "cent" in cell.lower():
        return value
    raise RateParseError(f"Unknown unit in {cell!r}")


def parse_delivery(html: str) -> DeliveryRates:
    """Read the Rate R delivery table."""
    for table in _parse_page(html).tables:
        components: dict[str, float] = {}
        customer: float | None = None
        labels = " ".join(row[0].lower() for row in table if row)
        if not all(text in labels for text, key in _LABELS if key in _REQUIRED):
            continue
        for row in table:
            if len(row) < 2 or not re.search(r"\d", row[-1]):
                continue
            label = row[0].lower()
            if "customer charge" in label:
                customer = _money(row[-1], per_kwh=False)
                continue
            # A charge we do not recognise still costs money, so keep it as "other".
            key = next((k for text, k in _LABELS if text in label), "other")
            components[key] = round(
                components.get(key, 0) + _money(row[-1], per_kwh=True), 6
            )
        if customer is None:
            raise RateParseError("Customer charge not found")
        return _checked_delivery(DeliveryRates(components, customer))
    raise RateParseError("New Hampshire Rate R delivery table not found")


def _checked_delivery(rates: DeliveryRates) -> DeliveryRates:
    values = [*rates.components.values(), rates.customer_charge]
    if (
        not rates.components.keys() >= _REQUIRED
        or not all(math.isfinite(v) for v in values)
        or not 3 <= rates.total <= 40
        or not 0 <= rates.customer_charge <= 100
    ):
        raise RateParseError(f"Implausible delivery rates: {rates}")
    return rates


_DAY = r"[A-Z][a-z]+\.? \d{1,2}, ?\d{4}"
_SUPPLY = re.compile(
    r"Rate R\b(?!-)(?:(?!Rate [A-Z]).){0,80}?"
    r"(?P<price>\$ ?\d*\.\d+|\d+\.\d+ ?(?:¢|cents))"
    r"(?:(?!Rate [A-Z]).){0,60}?"
    rf"(?P<start>{_DAY}) ?(?:through|to|until|-) ?(?P<end>{_DAY})"
)


def parse_supply(html: str) -> list[SupplyPeriod]:
    """Read every dated Rate R supply price on the page."""
    text = _clean(" ".join(_parse_page(html).text))
    periods = [
        _checked_supply(
            SupplyPeriod(
                _long_date(m["start"]),
                _long_date(m["end"]),
                _money(m["price"], per_kwh=True),
            )
        )
        for m in _SUPPLY.finditer(text)
    ]
    if not periods:
        raise RateParseError("Rate R supply price not found")
    return periods


def _long_date(text: str) -> date:
    text = re.sub(r", ?", ", ", text.replace(".", ""))
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise RateParseError(f"Unreadable date {text!r}")


def _checked_supply(period: SupplyPeriod) -> SupplyPeriod:
    if period.end < period.start or not 2 <= period.cents <= 60:
        raise RateParseError(f"Implausible supply rate: {period}")
    return period


def parse_rate_file(data: Any) -> RateFile:
    """Validate the JSON rate file."""
    try:
        parsed = RateFile(
            updated=_date(data["updated"]),
            supply=[
                _checked_supply(
                    SupplyPeriod(
                        _date(p["start"]), _date(p["end"]), float(p["cents_per_kwh"])
                    )
                )
                for p in data["supply"]
            ],
            delivery=[
                (
                    _date(d["effective"]),
                    _checked_delivery(
                        DeliveryRates(
                            {k: float(v) for k, v in d["cents_per_kwh"].items()},
                            float(d["customer_charge"]),
                        )
                    ),
                )
                for d in data["delivery"]
            ],
        )
    except RateParseError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as err:
        raise RateParseError(f"Malformed rate file: {err!r}") from err
    if not parsed.supply or not parsed.delivery:
        raise RateParseError("Rate file is empty")
    return parsed


def last_change_date(today: date) -> date:
    """Return the most recent scheduled delivery rate change."""
    return max(
        d
        for year in (today.year - 1, today.year)
        for month, day in DELIVERY_CHANGE_DATES
        if (d := date(year, month, day)) <= today
    )


def resolve(
    today: date,
    live: LiveRates,
    file: RateFile,
    custom_supply: float | None = None,
    custom_delivery: float | None = None,
) -> CurrentRates:
    """Pick the rates that apply today."""
    stale: list[str] = []

    supply_end: date | None = None
    if custom_supply is not None:
        supply, supply_source = custom_supply, SOURCE_MANUAL
    else:
        dated = [(p, SOURCE_LIVE) for p in live.supply]
        dated += [(p, SOURCE_FILE) for p in file.supply]
        covering = [x for x in dated if x[0].start <= today <= x[0].end]
        if covering:
            period, supply_source = covering[0]
        else:
            # Nothing covers today: keep the latest price that has begun, but say so.
            begun = [x for x in dated if x[0].start <= today] or dated
            period, supply_source = max(begun, key=lambda x: x[0].start)
            stale.append("supply")
        supply, supply_end = period.cents, period.end

    begun_files = [d for d in file.delivery if d[0] <= today]
    effective, delivery = max(begun_files or file.delivery, key=lambda d: d[0])
    delivery_source, confirmed = SOURCE_FILE, effective
    # The web page carries no date and can lag a rate change. A file entry therefore
    # wins if it took effect after the page's current values were first seen.
    if live.delivery and live.delivery_since and live.delivery_since >= effective:
        delivery, delivery_source = live.delivery, SOURCE_LIVE
        confirmed = live.delivery_checked or live.delivery_since

    components, delivery_total = delivery.components, delivery.total
    if custom_delivery is not None:
        components, delivery_total = {}, custom_delivery
        delivery_source = SOURCE_MANUAL
    elif confirmed < last_change_date(today):
        stale.append("delivery")

    return CurrentRates(
        supply=supply,
        supply_source=supply_source,
        supply_end=supply_end,
        delivery=delivery_total,
        delivery_source=delivery_source,
        components=components,
        customer_charge=delivery.customer_charge,
        stale=tuple(stale),
    )
