"""Eversource NH Electric Rates."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration

from .const import DOMAIN, ISSUE_STALE
from .coordinator import EversourceConfigEntry, EversourceCoordinator, rate_file_url

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: EversourceConfigEntry) -> bool:
    """Set up from a config entry."""
    integration = await async_get_integration(hass, DOMAIN)
    coordinator = EversourceCoordinator(
        hass, entry, rate_file_url(integration.documentation)
    )
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(
        async_track_time_change(
            hass, coordinator.async_midnight, hour=0, minute=0, second=1
        )
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EversourceConfigEntry) -> bool:
    """Unload."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: EversourceConfigEntry) -> None:
    """Clean up saved data."""
    ir.async_delete_issue(hass, DOMAIN, ISSUE_STALE)
    await Store(hass, 1, DOMAIN).async_remove()
