"""What this household does again and again, kept on this disk only.

The product last picked for an item's words ("חלב" was matched to this
milk), so the next item of the same words offers it with one tap. And what
is ticked again and again, so the card offers the regulars that are not on
the list. And which price alerts were set from here: only those are removed
from here. See docs/plan.md, v0.6 and v0.7.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_LIST_ID, CONF_LISTS, DOMAIN

PICKS_KEPT = 300
BOUGHT_KEPT = 300
REGULARS_SHOWN = 8
_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
# What a catalog search gives of a product: enough to add it and draw it.
_PRODUCT = ("id", "nameHe", "brand", "size", "imageUrl", "pricingUnit")


def habits_store_of(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.habits")


def plain(text: str) -> str:
    """Words as they are compared: lower case and final letters folded (the
    phone app's `_plain`), and one space between words."""
    return " ".join(text.lower().translate(_FINALS).split())


def bought_key(item: dict[str, Any]) -> str:
    """What an item is counted as: its product, or its words."""
    product_id = item["exactProductId"]
    if product_id is not None:
        return product_id
    return f"text:{plain(item['householdProductName'] or '')}"


class Habits:
    """The picks and the purchases remembered for an entry."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, coordinator: Any = None
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._coordinator = coordinator
        self._store = habits_store_of(hass, entry)
        # By plain words: the product, as a search gave it, and when.
        self._picks: dict[str, dict[str, Any]] = {}
        # By key, the least recently bought first: {count, day, at} and the
        # `product` in search shape, or the `name` as it was last written.
        self._bought: dict[str, dict[str, Any]] = {}
        # Per list, whether each item was ticked at the last good poll. A
        # list is not in it before its first one: that poll is a baseline.
        self._before: dict[str, dict[str, bool]] = {}
        # The ids of the price alerts this entry set.
        self._alerts: list[str] = []

    async def async_load(self) -> None:
        stored = (await self._store.async_load()) or {}
        self._picks = stored.get("picks", {})
        self._bought = stored.get("bought", {})
        self._alerts = stored.get("alerts", [])

    def ours(self, alert_id: str) -> bool:
        """Whether a price alert was set from this Home Assistant."""
        return alert_id in self._alerts

    async def alert_set(self, alert_id: str) -> None:
        self._alerts = [*self._alerts, alert_id]
        await self._save()

    async def alerts_are(self, alert_ids: set[str]) -> None:
        """The account's alerts as just read: one that is gone is forgotten."""
        kept = [alert_id for alert_id in self._alerts if alert_id in alert_ids]
        if kept != self._alerts:
            self._alerts = kept
            await self._save()

    def after_poll(self) -> None:
        """Count what was unticked at the last good poll and is ticked now."""
        coordinator = self._coordinator
        if not coordinator.last_update_success:
            # What happened meanwhile is not known: start again.
            self._before = {}
            return
        data = coordinator.data or {}
        day = dt_util.now().date().isoformat()
        counted = False
        for chosen in self._entry.data[CONF_LISTS]:
            list_id = chosen[CONF_LIST_ID]
            state = data.get(list_id)
            if state is None:
                self._before.pop(list_id, None)
                continue
            before = self._before.get(list_id)
            if before is not None:
                names = coordinator.names(list_id)
                for item in state.list["items"]:
                    if item["done"] and before.get(item["id"]) is False:
                        counted = self._count(item, names, day) or counted
            self._before[list_id] = {
                item["id"]: item["done"] for item in state.list["items"]
            }
        if counted:
            self._entry.async_create_task(self._hass, self._save(), "adifli habits")

    def _count(self, item: dict[str, Any], names: dict[str, str], day: str) -> bool:
        key = bought_key(item)
        known = self._bought.get(key)
        # A mis-tap ticked again, or the product on two lists, is one.
        if known and known["day"] == day:
            return False
        product_id = item["exactProductId"]
        if product_id is None:
            if key == "text:":
                return False
            what = {"name": item["householdProductName"]}
        else:
            # Named by the price read, never by the id standing in for one.
            name = names.get(item["id"]) or (known and known["product"]["nameHe"])
            if not name:
                return False
            picture = self._coordinator.images.of(product_id)
            what = {
                "product": {
                    "id": product_id,
                    "nameHe": name,
                    "brand": None,
                    "size": None,
                    # Kept here: the pictures store forgets a product that
                    # is off the lists.
                    "imageUrl": picture or (known and known["product"]["imageUrl"]),
                    "pricingUnit": "kg"
                    if product_id.endswith(":kg")
                    or item["estimatedWeightKg"] is not None
                    else "each",
                }
            }
        self._bought.pop(key, None)
        self._bought[key] = {
            "count": (known["count"] if known else 0) + 1,
            "day": day,
            "at": dt_util.utcnow().isoformat(),
            **what,
        }
        while len(self._bought) > BOUGHT_KEPT:
            del self._bought[next(iter(self._bought))]
        return True

    def regulars(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What is bought most often and is not on this list.

        Not a ticked one either: what was just bought is not offered again
        before the bought items are cleared.
        """
        on_list = {bought_key(item) for item in items}

        def listed(key: str) -> bool:
            if key in on_list:
                return True
            # Words whose picked product is on the list: "חלב" was ticked
            # for weeks, and now the milk picked for it stands there.
            pick = self._picks.get(key.removeprefix("text:"))
            return (
                key.startswith("text:")
                and pick is not None
                and pick["product"]["id"] in on_list
            )

        often = sorted(
            ((key, known) for key, known in self._bought.items() if not listed(key)),
            key=lambda pair: (pair[1]["count"], pair[1]["at"]),
            reverse=True,
        )
        return [
            {
                "id": known["product"]["id"] if "product" in known else None,
                "name": known["product"]["nameHe"]
                if "product" in known
                else known["name"],
            }
            for _, known in often[:REGULARS_SHOWN]
        ]

    async def remember_pick(self, words: str, product: dict[str, Any]) -> None:
        """The product picked for an item written as `words`."""
        key = plain(words)
        if not key:
            return
        self._picks.pop(key, None)
        self._picks[key] = {
            "product": {field: product.get(field) for field in _PRODUCT},
            "at": dt_util.utcnow().isoformat(),
        }
        while len(self._picks) > PICKS_KEPT:
            del self._picks[next(iter(self._picks))]
        await self._save()

    def pick_for(self, words: str | None) -> dict[str, Any] | None:
        """The product remembered for these words, in search shape."""
        pick = self._picks.get(plain(words)) if words else None
        return pick["product"] if pick else None

    def product(self, product_id: str) -> dict[str, Any] | None:
        """A remembered product by its id: one bought, or one picked."""
        known = self._bought.get(product_id)
        if known and "product" in known:
            return known["product"]
        for pick in self._picks.values():
            if pick["product"]["id"] == product_id:
                return pick["product"]
        return None

    async def _save(self) -> None:
        await self._store.async_save(
            {
                "picks": dict(self._picks),
                "bought": dict(self._bought),
                "alerts": list(self._alerts),
            }
        )
