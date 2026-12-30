"""Parsing and rate selection."""

import json
from datetime import date
from pathlib import Path

import pytest

from custom_components.eversource_nh.rates import (
    LiveRates,
    RateParseError,
    parse_delivery,
    parse_rate_file,
    parse_supply,
    resolve,
)

# Wording and values follow Eversource's page; the markup itself is a stand-in.
ROWS = [
    ("Customer Charge (per month)", "$19.81<br>(per month)"),
    ("Distribution Charge (per kWh)", "6.727<br>(¢/kWh)"),
    ("Regulatory Reconciliation Adjustment (per kWh)", "0.296(&cent;/kWh)"),
    ("Pole Plant Adjustment Mechanism (per kWh)", "-0.005(¢/kWh)"),
    ("Transmission Charge", "<strong>4.265</strong>(¢/kWh)"),
    ("Stranded Cost Recovery Charge (per kWh)", "\u22120.148(¢/kWh)"),
    ("System Benefits Charge (per kWh)", "0.618(¢/kWh)"),
]


def delivery_html(rows=ROWS):
    body = "".join(f"<tr><td><p>{a}</p></td><td>{b}</td></tr>" for a, b in rows)
    return (
        "<script>var x='<table>';</script><h2>Current Rate R Delivery Rates</h2>"
        "<table><tr><th>Delivery Component</th><th>Current Rate</th></tr>"
        f"{body}</table>"
    )


SUPPLY = (
    "<p>The supply rate for Rate&nbsp;R will be <strong>$0.14009 per kWh</strong> "
    "August 1, 2026 through January 31, 2027.</p>"
)
FILE = parse_rate_file(
    json.loads(
        (
            Path(__file__).parents[1] / "custom_components/eversource_nh/rates.json"
        ).read_text()
    )
)
TODAY = date(2026, 12, 30)


def test_delivery():
    rates = parse_delivery(delivery_html())
    assert rates.total == pytest.approx(11.753)
    assert rates.customer_charge == 19.81
    assert rates == FILE.delivery[-1][1]


def test_dollar_values_and_unknown_charge():
    rows = [*ROWS[:4], ("Transmission Charge", "$0.04265 per kWh"), *ROWS[5:]]
    rows.append(("Storm Charge (per kWh)", "0.5(¢/kWh)"))
    rates = parse_delivery(delivery_html(rows))
    assert rates.components["transmission"] == pytest.approx(4.265)
    assert rates.components["other"] == 0.5
    assert rates.total == pytest.approx(12.253)


@pytest.mark.parametrize(
    "html",
    [
        "",
        "<h1>Access Denied</h1>",
        delivery_html([r for r in ROWS if "Stranded" not in r[0]]),
        delivery_html([r for r in ROWS if "Customer" not in r[0]]),
        delivery_html([*ROWS[:1], ("Distribution Charge", "6.727"), *ROWS[2:]]),
        delivery_html([*ROWS[:1], ("Distribution Charge", "672.7(¢/kWh)"), *ROWS[2:]]),
    ],
)
def test_untrusted_delivery_page_is_rejected(html):
    with pytest.raises(RateParseError):
        parse_delivery(html)


def test_supply_with_upcoming_period():
    html = SUPPLY + (
        "<p>The supply rate for Rate R will be 12.275¢ per kWh from "
        "Feb. 1, 2027 through July 31, 2027.</p>"
    )
    now, later = parse_supply(html)
    assert (now.cents, now.end) == (pytest.approx(14.009), date(2027, 1, 31))
    assert (later.cents, later.start) == (12.275, date(2027, 2, 1))


def test_supply_ignores_other_rate_classes():
    html = (
        "<p>Rate R is residential. The supply rate for Rate G will be $0.20000 per kWh "
        "August 1, 2026 through January 31, 2027.</p>"
    )
    with pytest.raises(RateParseError):
        parse_supply(html)


def test_file_only_today():
    rates = resolve(TODAY, LiveRates(), FILE)
    assert rates.total == pytest.approx(25.762)
    assert rates.stale == ()


def test_goes_stale_after_change_dates():
    assert resolve(date(2027, 1, 1), LiveRates(), FILE).stale == ("delivery",)
    assert resolve(date(2027, 2, 1), LiveRates(), FILE).stale == ("supply", "delivery")


def test_live_keeps_rates_fresh_and_switches_period():
    live = LiveRates(
        supply=parse_supply(
            SUPPLY
            + SUPPLY.replace("0.14009", "0.12275")
            .replace("August 1, 2026", "February 1, 2027")
            .replace("January 31, 2027", "July 31, 2027")
        )
    )
    live.record_delivery(parse_delivery(delivery_html()), TODAY)
    live.record_delivery(parse_delivery(delivery_html()), date(2027, 2, 1))
    assert live.delivery_since == TODAY
    assert resolve(date(2027, 1, 31), live, FILE).supply == pytest.approx(14.009)
    after = resolve(date(2027, 2, 1), live, FILE)
    assert after.supply == pytest.approx(12.275)
    assert after.stale == ()
    assert LiveRates.from_dict(json.loads(json.dumps(live.as_dict()))) == live


def test_newer_file_beats_lagging_page_until_page_changes():
    data = json.loads(
        (
            Path(__file__).parents[1] / "custom_components/eversource_nh/rates.json"
        ).read_text()
    )
    new = json.loads(json.dumps(data["delivery"][0]))
    new["effective"] = "2027-01-01"
    new["cents_per_kwh"]["transmission"] = 5.0
    data["delivery"].append(new)
    file = parse_rate_file(data)
    live = LiveRates()
    live.record_delivery(parse_delivery(delivery_html()), TODAY)
    jan2 = date(2027, 1, 2)
    live.record_delivery(parse_delivery(delivery_html()), jan2)
    assert resolve(jan2, live, file).components["transmission"] == 5.0
    changed = [*ROWS[:4], ("Transmission Charge", "5.1(¢/kWh)"), *ROWS[5:]]
    live.record_delivery(parse_delivery(delivery_html(changed)), jan2)
    assert resolve(jan2, live, file).components["transmission"] == 5.1


def test_manual_rates_never_stale():
    rates = resolve(date(2028, 1, 1), LiveRates(), FILE, 10.5, 12.0)
    assert (rates.total, rates.stale) == (22.5, ())
