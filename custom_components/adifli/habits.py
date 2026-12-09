"""What this household does again and again, kept on this disk only.

For now: the product last picked for an item's words ("חלב" was matched to
this milk), so the next item of the same words offers it with one tap. See
docs/plan.md, v0.6.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

PICKS_KEPT = 300
_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
# What a catalog search gives of a product: enough to add it and draw it.
_PRODUCT = ("id", "nameHe", "brand", "size", "imageUrl", "pricingUnit")


def habits_store_of(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.habits")


def plain(text: str) -> str:
    """Words as they are compared: lower case and final letters folded (the
    phone app's `_plain`), and one space between words."""
    return " ".join(text.lower().translate(_FINALS).split())


class Habits:
    """The picks remembered for an entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self._store = habits_store_of(hass, entry)
        # By plain words: the product, as a search gave it, and when.
        self._picks: dict[str, dict[str, Any]] = {}

    async def async_load(self) -> None:
        stored = (await self._store.async_load()) or {}
        self._picks = stored.get("picks", {})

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
        """A remembered product by its id."""
        for pick in self._picks.values():
            if pick["product"]["id"] == product_id:
                return pick["product"]
        return None

    async def _save(self) -> None:
        await self._store.async_save({"picks": dict(self._picks)})
