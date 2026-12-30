"""Diagnostics: shows which sources worked and what was read."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import EversourceConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: EversourceConfigEntry
) -> dict[str, Any]:
    """Return diagnostics."""
    coordinator = entry.runtime_data
    return {
        "options": dict(entry.options),
        "rates": asdict(coordinator.data),
        "errors": coordinator.errors,
        "last_attempt": coordinator.last_attempt,
        "last_success": coordinator.last_success,
    }
