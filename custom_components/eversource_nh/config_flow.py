"""Config flow for Eversource NH Electric Rates."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
)

from .const import (
    CONF_CUSTOM_DELIVERY,
    CONF_CUSTOM_SUPPLY,
    CONF_SUPPLIER,
    DOMAIN,
    SUPPLIER_EVERSOURCE,
    SUPPLIER_OTHER,
)

_CENTS = NumberSelector(
    NumberSelectorConfig(
        min=0,
        max=100,
        step="any",
        mode=NumberSelectorMode.BOX,
        unit_of_measurement="¢/kWh",
    )
)
SCHEMA = vol.Schema(
    {
        vol.Required(CONF_SUPPLIER, default=SUPPLIER_EVERSOURCE): SelectSelector(
            SelectSelectorConfig(
                options=[SUPPLIER_EVERSOURCE, SUPPLIER_OTHER],
                translation_key=CONF_SUPPLIER,
            )
        ),
        vol.Optional(CONF_CUSTOM_SUPPLY): _CENTS,
        vol.Optional(CONF_CUSTOM_DELIVERY): _CENTS,
    }
)


def _errors(user_input: dict[str, Any]) -> dict[str, str]:
    if (
        user_input[CONF_SUPPLIER] == SUPPLIER_OTHER
        and user_input.get(CONF_CUSTOM_SUPPLY) is None
    ):
        return {CONF_CUSTOM_SUPPLY: "supply_rate_required"}
    return {}


class EversourceConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle setup."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask who supplies the electricity."""
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _errors(user_input)):
            return self.async_create_entry(
                title="Eversource NH", data={}, options=user_input
            )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> EversourceOptionsFlow:
        """Return the options flow."""
        return EversourceOptionsFlow()


class EversourceOptionsFlow(OptionsFlowWithReload):
    """Change the supplier or manual rates."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit options."""
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _errors(user_input)):
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                SCHEMA, user_input or self.config_entry.options
            ),
            errors=errors,
        )
