"""Polls the selected lists: items every minute, prices every 15 minutes."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import AdifliClient, AdifliError, AuthExpired, NotFound
from .const import (
    CONF_HOUSEHOLD_ID,
    CONF_LIST_ID,
    CONF_LISTS,
    DOMAIN,
    ITEMS_INTERVAL,
    PRICE_MISSES_ALLOWED,
    PRICES_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class ListState:
    """One list as last read: the list with its items, and its prices."""

    list: dict[str, Any]
    # None while never read, or after too many failed price reads in a row.
    pricing: dict[str, Any] | None

    def item_name(self, item: dict[str, Any], names: dict[str, str]) -> str:
        """The name to show for an item.

        A Household Product carries its own name. A catalog product is named
        by the price read; until one arrives its product id stands in.
        """
        return (
            item["householdProductName"]
            or names.get(item["id"])
            or item["exactProductId"]
        )


@dataclass
class _Prices:
    """What the coordinator remembers about one list's price reads."""

    pricing: dict[str, Any] | None = None
    # The items the last read priced, so a changed list is priced at once.
    items_key: tuple | None = None
    attempted_at: datetime | None = None
    misses: int = 0
    names: dict[str, str] = field(default_factory=dict)


class AdifliCoordinator(DataUpdateCoordinator[dict[str, ListState | None]]):
    """Data by list id; None for a list that is gone from Adifli."""

    config_entry: ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: AdifliClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=ITEMS_INTERVAL,
        )
        self.client = client
        self._prices: dict[str, _Prices] = {}

    def names(self, list_id: str) -> dict[str, str]:
        """Catalog product names by item id, as the price reads gave them."""
        return self._prices[list_id].names if list_id in self._prices else {}

    async def _async_update_data(self) -> dict[str, ListState | None]:
        data: dict[str, ListState | None] = {}
        try:
            for selected in self.config_entry.data[CONF_LISTS]:
                household_id = selected[CONF_HOUSEHOLD_ID]
                list_id = selected[CONF_LIST_ID]
                try:
                    current = await self.client.list(household_id, list_id)
                except NotFound:
                    data[list_id] = None
                    continue
                data[list_id] = ListState(
                    current, await self._pricing(household_id, list_id, current)
                )
        except AuthExpired as error:
            raise ConfigEntryAuthFailed from error
        except AdifliError as error:
            raise UpdateFailed(str(error)) from error
        return data

    async def _pricing(
        self, household_id: str, list_id: str, current: dict[str, Any]
    ) -> dict[str, Any] | None:
        prices = self._prices.setdefault(list_id, _Prices())
        now = dt_util.utcnow()
        items_key = tuple(
            (item["id"], item["quantity"], item["estimatedWeightKg"])
            for item in current["items"]
        )
        due = (
            prices.attempted_at is None
            or now - prices.attempted_at >= PRICES_INTERVAL
            # A failed read waits for the next interval; a changed list only
            # jumps the queue while reads succeed.
            or (items_key != prices.items_key and prices.misses == 0)
            # The price read names the catalog products: until the first
            # one succeeds it is asked for again every minute.
            or (prices.items_key is None and prices.misses < PRICE_MISSES_ALLOWED)
        )
        if not due:
            return prices.pricing
        prices.attempted_at = now
        try:
            pricing = await self.client.prices(household_id, list_id)
        except AuthExpired:
            raise
        except AdifliError as error:
            prices.misses += 1
            _LOGGER.debug("Prices of list %s not read: %s", list_id, error)
            if prices.misses >= PRICE_MISSES_ALLOWED:
                prices.pricing = None
            return prices.pricing
        prices.misses = 0
        prices.items_key = items_key
        prices.pricing = pricing
        prices.names = {
            item["itemId"]: item["nameHe"]
            for item in pricing["items"]
            if item["nameHe"]
        }
        return pricing
