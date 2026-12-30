"""End to end in a real Home Assistant core."""

from datetime import timedelta

import pytest
from homeassistant.components.energy.data import async_get_manager
from homeassistant.components.energy.validate import async_validate
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.eversource_nh.const import DELIVERY_URL, DOMAIN, SUPPLY_URL
from custom_components.eversource_nh.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .test_rates import SUPPLY, delivery_html

FILE_URL = (
    "https://raw.githubusercontent.com/Chedda-Development/ha-eversource-nh/HEAD/"
    "custom_components/eversource_nh/rates.json"
)
TOTAL = "sensor.eversource_nh_total_rate"


@pytest.fixture(autouse=True)
async def _time(hass, freezer):
    await hass.config.async_set_time_zone("America/New_York")
    freezer.move_to("2026-12-30T20:00:00+00:00")


def mock_web(aioclient_mock, status=200):
    aioclient_mock.clear_requests()
    aioclient_mock.get(DELIVERY_URL, text=delivery_html(), status=status)
    aioclient_mock.get(SUPPLY_URL, text=SUPPLY, status=status)
    aioclient_mock.get(FILE_URL, status=404)


async def setup(hass, options=None):
    entry = MockConfigEntry(
        domain=DOMAIN, options=options or {"supplier": "eversource"}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_live(hass, aioclient_mock):
    mock_web(aioclient_mock)
    entry = await setup(hass)
    state = hass.states.get(TOTAL)
    assert float(state.state) == pytest.approx(0.25762)
    assert state.attributes["unit_of_measurement"] == "USD/kWh"
    assert hass.states.get("sensor.eversource_nh_customer_charge").state == "19.81"
    assert (
        hass.states.get("sensor.eversource_nh_delivery_rate_source").state
        == "eversource_website"
    )
    # A restart soon afterwards must not hit the website again.
    calls = aioclient_mock.call_count
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == calls
    assert float(hass.states.get(TOTAL).state) == pytest.approx(0.25762)


async def test_refused_then_stale_then_recovers(hass, aioclient_mock, freezer):
    mock_web(aioclient_mock, status=403)
    entry = await setup(hass)
    assert float(hass.states.get(TOTAL).state) == pytest.approx(0.25762)
    assert entry.runtime_data.update_interval == timedelta(hours=24)
    registry = ir.async_get(hass)
    assert not registry.async_get_issue(DOMAIN, "rates_stale")
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["errors"]["delivery"] == "HTTP 403"

    freezer.move_to("2027-01-01T05:00:02+00:00")  # just past midnight Eastern
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert registry.async_get_issue(DOMAIN, "rates_stale")
    assert hass.states.get(TOTAL).attributes["out_of_date"] == ["delivery"]

    mock_web(aioclient_mock)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert not registry.async_get_issue(DOMAIN, "rates_stale")


async def test_daily_fetch(hass, aioclient_mock, freezer):
    mock_web(aioclient_mock)
    await setup(hass)
    calls = aioclient_mock.call_count
    freezer.tick(timedelta(hours=24, minutes=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert aioclient_mock.call_count == calls + 3


async def test_config_and_options_flow(hass, aioclient_mock):
    mock_web(aioclient_mock)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"supplier": "other"}
    )
    assert result["errors"] == {"custom_supply_rate": "supply_rate_required"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"supplier": "other", "custom_supply_rate": 13.0}
    )
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    assert float(hass.states.get(TOTAL).state) == pytest.approx(0.24753)

    entry = result["result"]
    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"supplier": "eversource"}
    )
    await hass.async_block_till_done()
    assert float(hass.states.get(TOTAL).state) == pytest.approx(0.25762)


async def test_energy_dashboard_accepts_price(recorder_mock, hass, aioclient_mock):
    """The dashboard validates the sensor, and costs are computed from it."""
    mock_web(aioclient_mock)
    hass.config.currency = "USD"
    await setup(hass)
    assert await async_setup_component(hass, "energy", {})
    attrs = {
        "unit_of_measurement": "kWh",
        "device_class": "energy",
        "state_class": "total_increasing",
    }
    hass.states.async_set("sensor.grid", "100", attrs)
    await hass.async_block_till_done()
    manager = await async_get_manager(hass)
    await manager.async_update(
        {
            "energy_sources": [
                {
                    "type": "grid",
                    "stat_energy_from": "sensor.grid",
                    "stat_cost": None,
                    "entity_energy_price": TOTAL,
                    "number_energy_price": None,
                    "stat_energy_to": None,
                    "stat_compensation": None,
                    "entity_energy_price_export": None,
                    "number_energy_price_export": None,
                    "cost_adjustment_day": 0,
                }
            ]
        }
    )
    await hass.async_block_till_done()
    result = (await async_validate(hass)).as_dict()
    price_issues = [
        issue
        for source in result["energy_sources"]
        for issue in source
        if any(entity == TOTAL for entity, _ in issue["affected_entities"])
    ]
    assert price_issues == []
    hass.states.async_set("sensor.grid", "110", attrs)
    await hass.async_block_till_done()
    cost = hass.states.get("sensor.grid_cost")
    assert float(cost.state) == pytest.approx(2.5762, abs=0.01)
