"""Pictures of the products on the selected lists, for the card.

A list item carries no picture and neither does the price read. A server
with ticket 311 gives the pictures of a list's products in one read
(docs/plan.md, v0.7). Without it only the catalog search has them: the
picture a search gave is kept when its product is added, and a product that
came another way is searched for once by its barcode (v0.5).
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import AdifliError
from .const import CONF_LIST_ID, CONF_LISTS, DOMAIN

if TYPE_CHECKING:
    from .coordinator import AdifliCoordinator

_LOGGER = logging.getLogger(__name__)

_BARCODE = re.compile(r"gtin:(\d{6,14}):")
# A product the catalog shows without a picture is asked about again then.
NONE_WAITS = timedelta(days=30)
FAILURE_WAITS = timedelta(days=1)
JUST_KEPT = timedelta(seconds=90)
# Between two barcode searches of one round.
APART = 2.0


def images_store_of(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.images")


def picture(product: dict[str, Any]) -> str | None:
    """The product's picture link, when it is one a page may load."""
    url = product.get("imageUrl")
    return url if isinstance(url, str) and url.startswith("https://") else None


class Images:
    """Product id to picture link, for the products on the lists."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, coordinator: AdifliCoordinator
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._coordinator = coordinator
        self._store = images_store_of(hass, entry)
        # By product id: {"url": link or None, "at": when it was looked up}.
        self._known: dict[str, dict[str, Any]] = {}
        # In memory only: a restart may try a failed search again.
        self._failed_at: dict[str, datetime] = {}
        self._round: asyncio.Task | None = None

    async def async_load(self) -> None:
        self._known = (await self._store.async_load()) or {}

    def of(self, product_id: str | None) -> str | None:
        known = self._known.get(product_id) if product_id else None
        return known["url"] if known else None

    async def keep(self, product_id: str, url: str | None) -> None:
        """Remember the picture a search gave for a product now on a list."""
        if url is None:
            return
        self._known[product_id] = {"url": url, "at": dt_util.utcnow().isoformat()}
        await self._save()

    @callback
    def after_poll(self) -> None:
        """Forget products off the lists; look for the pictures still missing."""
        coordinator = self._coordinator
        if not coordinator.last_update_success:
            return
        data = coordinator.data or {}
        # The pictures the catalog read gave. One it has none for keeps the
        # picture a search gave.
        changed = False
        on_lists = self._on_lists()
        for product_id, product in coordinator.catalog().items():
            url = picture(product)
            # Only of a product on a list now: one the last catalog read
            # still names would be taken and forgotten, round after round.
            if url and product_id in on_lists and self.of(product_id) != url:
                self._known[product_id] = {
                    "url": url,
                    "at": dt_util.utcnow().isoformat(),
                }
                changed = True
        selected = {chosen[CONF_LIST_ID] for chosen in self._entry.data[CONF_LISTS]}
        # A list that cannot be read keeps its pictures for when it can.
        if all(data.get(list_id) is not None for list_id in selected):
            now = dt_util.utcnow()
            gone = [
                product_id
                for product_id, known in self._known.items()
                if product_id not in on_lists
                # A poll that read the list just before an add must not
                # take the new product's picture away.
                and now - dt_util.parse_datetime(known["at"]) >= JUST_KEPT
            ]
            for product_id in gone:
                del self._known[product_id]
            changed = changed or bool(gone)
        if changed:
            self._entry.async_create_task(self._hass, self._save(), "adifli pictures")
        # One barcode search at a time only while the server keeps the
        # catalog read closed.
        if (
            not coordinator.allows("pictures")
            and (self._round is None or self._round.done())
            and self._missing()
        ):
            self._round = self._entry.async_create_background_task(
                self._hass, self._look(), "adifli pictures"
            )

    def _on_lists(self) -> set[str]:
        return {
            item["exactProductId"]
            for state in (self._coordinator.data or {}).values()
            if state is not None
            for item in state.list["items"]
            if item["exactProductId"]
        }

    def _missing(self) -> list[str]:
        """Products on the lists whose picture is due to be looked up."""
        now = dt_util.utcnow()
        missing = []
        for product_id in sorted(self._on_lists()):
            if not _BARCODE.match(product_id):
                continue
            known = self._known.get(product_id)
            if known and (
                known["url"] or now - dt_util.parse_datetime(known["at"]) < NONE_WAITS
            ):
                continue
            failed = self._failed_at.get(product_id)
            if failed and now - failed < FAILURE_WAITS:
                continue
            missing.append(product_id)
        return missing

    async def _look(self) -> None:
        """One round: each missing product, one search after another."""
        found = False
        try:
            for index, product_id in enumerate(self._missing()):
                if index:
                    await asyncio.sleep(APART)
                if product_id not in self._on_lists():
                    continue
                barcode = _BARCODE.match(product_id).group(1)
                try:
                    # All the catalog: the product may not be at My Branch.
                    products = await self._coordinator.client.resolve(barcode, None)
                except AdifliError as error:
                    _LOGGER.debug("Picture of %s not found: %s", product_id, error)
                    self._failed_at[product_id] = dt_util.utcnow()
                    break
                url = next(
                    (
                        picture(product)
                        for product in products
                        if product["id"] == product_id
                    ),
                    None,
                )
                self._known[product_id] = {
                    "url": url,
                    "at": dt_util.utcnow().isoformat(),
                }
                found = found or url is not None
                await self._save()
        finally:
            if found:
                # A new picture is a new view for the cards.
                self._coordinator.async_update_listeners()

    async def _save(self) -> None:
        await self._store.async_save(self._known)
