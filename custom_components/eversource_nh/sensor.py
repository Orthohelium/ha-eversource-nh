"""Rate sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import COMPONENTS, DELIVERY_URL, DOMAIN, SOURCES
from .coordinator import EversourceConfigEntry, EversourceCoordinator
from .rates import CurrentRates

PARALLEL_UPDATES = 0
USD_PER_KWH = "USD/kWh"


def _usd(cents: float | None) -> float | None:
    return None if cents is None else round(cents / 100, 6)


@dataclass(frozen=True, kw_only=True)
class RateDescription(SensorEntityDescription):
    """Describe a rate sensor."""

    value: Callable[[EversourceCoordinator], float | str | datetime | None]
    attributes: Callable[[CurrentRates], dict[str, Any]] | None = None


def _rate(
    key: str, cents: Callable[[CurrentRates], float | None], **kwargs: Any
) -> RateDescription:
    return RateDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=USD_PER_KWH,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=5,
        value=lambda c: _usd(cents(c.data)),
        **kwargs,
    )


SENSORS: tuple[RateDescription, ...] = (
    _rate(
        "total_rate",
        lambda r: r.total,
        attributes=lambda r: {"out_of_date": list(r.stale)},
    ),
    _rate(
        "supply_rate",
        lambda r: r.supply,
        attributes=lambda r: {"source": r.supply_source, "valid_through": r.supply_end},
    ),
    _rate(
        "delivery_rate",
        lambda r: r.delivery,
        attributes=lambda r: {"source": r.delivery_source},
    ),
    RateDescription(
        key="customer_charge",
        translation_key="customer_charge",
        native_unit_of_measurement="USD/month",
        suggested_display_precision=2,
        value=lambda c: c.data.customer_charge,
    ),
    RateDescription(
        key="delivery_source",
        translation_key="delivery_source",
        device_class=SensorDeviceClass.ENUM,
        options=SOURCES,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda c: c.data.delivery_source,
    ),
    RateDescription(
        key="supply_source",
        translation_key="supply_source",
        device_class=SensorDeviceClass.ENUM,
        options=SOURCES,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda c: c.data.supply_source,
    ),
    RateDescription(
        key="last_website_update",
        translation_key="last_website_update",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda c: c.last_success,
    ),
    *(
        _rate(
            component,
            lambda r, component=component: r.components.get(component),
            entity_registry_enabled_default=False,
        )
        for component in COMPONENTS
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EversourceConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add sensors."""
    async_add_entities(RateSensor(entry.runtime_data, d) for d in SENSORS)


class RateSensor(CoordinatorEntity[EversourceCoordinator], SensorEntity):
    """A rate sensor."""

    _attr_has_entity_name = True
    _attr_attribution = "Rates published by Eversource"
    entity_description: RateDescription

    def __init__(
        self, coordinator: EversourceCoordinator, description: RateDescription
    ) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self.entity_description = description
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Eversource NH",
            model="Residential Rate R",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=DELIVERY_URL,
        )

    @property
    def native_value(self) -> float | str | datetime | None:
        """Return the value."""
        return self.entity_description.value(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes."""
        if self.entity_description.attributes is None:
            return None
        return self.entity_description.attributes(self.coordinator.data)
