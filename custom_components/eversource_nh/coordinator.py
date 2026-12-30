"""Fetch Eversource NH rates once a day."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from aiohttp import ClientError, ClientTimeout
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CUSTOM_DELIVERY,
    CONF_CUSTOM_SUPPLY,
    CONF_SUPPLIER,
    DELIVERY_URL,
    DOMAIN,
    ISSUE_STALE,
    SUPPLIER_OTHER,
    SUPPLY_URL,
)
from .rates import (
    CurrentRates,
    LiveRates,
    RateFile,
    RateParseError,
    parse_delivery,
    parse_rate_file,
    parse_supply,
    resolve,
)

_LOGGER = logging.getLogger(__name__)

DAILY = timedelta(hours=24)
RETRY = timedelta(hours=1)
FRESH = timedelta(hours=20)
RATE_FILE = Path(__file__).parent / "rates.json"

type EversourceConfigEntry = ConfigEntry[EversourceCoordinator]


def rate_file_url(documentation: str | None) -> str | None:
    """Return the raw URL of rates.json in the GitHub repo named in the manifest."""
    prefix = "https://github.com/"
    if not documentation or not documentation.startswith(prefix):
        return None
    repo = documentation.removeprefix(prefix).strip("/")
    return (
        f"https://raw.githubusercontent.com/{repo}/HEAD/"
        f"custom_components/{DOMAIN}/rates.json"
    )


class EversourceCoordinator(DataUpdateCoordinator[CurrentRates]):
    """Hold the rates that apply today."""

    config_entry: EversourceConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: EversourceConfigEntry, file_url: str | None
    ) -> None:
        """Initialize."""
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=DAILY
        )
        self._store: Store[dict[str, Any]] = Store(hass, 1, DOMAIN)
        self._file_url = file_url
        self._file: RateFile
        self._live = LiveRates()
        self._skip_fetch = False
        self.last_attempt: datetime | None = None
        self.last_success: datetime | None = None
        self.errors: dict[str, str] = {}

    async def _async_setup(self) -> None:
        """Load the bundled rates and anything saved before a restart."""
        raw = await self.hass.async_add_executor_job(RATE_FILE.read_text, "utf-8")
        self._file = parse_rate_file(json.loads(raw))
        if not (saved := await self._store.async_load()):
            return
        try:
            self._live = LiveRates.from_dict(saved["live"])
            if saved["file"]:
                self._use_file(saved["file"])
            self.errors = saved["errors"]
            self.last_attempt = dt_util.parse_datetime(saved["last_attempt"] or "")
            self.last_success = dt_util.parse_datetime(saved["last_success"] or "")
        except (KeyError, TypeError, ValueError) as err:
            _LOGGER.warning("Ignoring unreadable saved rates: %r", err)
            self._live = LiveRates()
            return
        # Restarting Home Assistant should not mean extra requests to Eversource.
        self._skip_fetch = bool(
            self.last_attempt and dt_util.utcnow() - self.last_attempt < FRESH
        )

    def _use_file(self, data: Any) -> bool:
        """Adopt a rate file unless the one we have is newer."""
        candidate = parse_rate_file(data)
        if candidate.updated < self._file.updated:
            return False
        self._file = candidate
        return True

    async def _async_update_data(self) -> CurrentRates:
        """Fetch every source. Any failure falls back to what we already have."""
        if self._skip_fetch:
            self._skip_fetch = False
            return self._resolve()

        today = dt_util.now().date()
        errors: dict[str, str] = {}
        retry = False
        file_data: Any = None

        async def fetch(name: str, url: str) -> str | None:
            nonlocal retry
            try:
                async with async_get_clientsession(self.hass).get(
                    url, timeout=ClientTimeout(total=30)
                ) as response:
                    if response.status == 200:
                        return await response.text()
                    errors[name] = f"HTTP {response.status}"
                    # A 4xx is an answer, not a glitch: wait until tomorrow.
                    retry = retry or response.status >= 500
            except (ClientError, TimeoutError, UnicodeDecodeError) as err:
                errors[name] = repr(err)
                retry = True
            return None

        if (html := await fetch("delivery", DELIVERY_URL)) is not None:
            try:
                self._live.record_delivery(parse_delivery(html), today)
            except RateParseError as err:
                errors["delivery"] = str(err)
        if (html := await fetch("supply", SUPPLY_URL)) is not None:
            try:
                self._live.supply = parse_supply(html)
            except RateParseError as err:
                errors["supply"] = str(err)
        if self._file_url and (body := await fetch("rate_file", self._file_url)):
            try:
                data = json.loads(body)
                if self._use_file(data):
                    file_data = data
            except ValueError as err:  # includes RateParseError and JSON errors
                errors["rate_file"] = str(err)

        if errors and errors != self.errors:
            _LOGGER.warning("Some rate sources could not be read: %s", errors)
        self.errors = errors
        self.last_attempt = dt_util.utcnow()
        if "delivery" not in errors and "supply" not in errors:
            self.last_success = self.last_attempt
        self.update_interval = RETRY if retry else DAILY

        if file_data is None and (saved := await self._store.async_load()):
            file_data = saved.get("file")
        await self._store.async_save(
            {
                "live": self._live.as_dict(),
                "file": file_data,
                "errors": errors,
                "last_attempt": self.last_attempt.isoformat(),
                "last_success": self.last_success.isoformat()
                if self.last_success
                else None,
            }
        )
        return self._resolve()

    def _resolve(self) -> CurrentRates:
        options = self.config_entry.options
        rates = resolve(
            dt_util.now().date(),
            self._live,
            self._file,
            options.get(CONF_CUSTOM_SUPPLY)
            if options.get(CONF_SUPPLIER) == SUPPLIER_OTHER
            else None,
            options.get(CONF_CUSTOM_DELIVERY),
        )
        if rates.stale:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                ISSUE_STALE,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_STALE,
                translation_placeholders={
                    "parts": " and ".join(rates.stale),
                    "url": DELIVERY_URL,
                },
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_STALE)
        return rates

    @callback
    def async_midnight(self, _now: datetime) -> None:
        """Apply date-based changes as soon as the day starts, without fetching."""
        self.data = self._resolve()
        self.async_update_listeners()
