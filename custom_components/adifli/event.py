"""Events for automations: a promotion started, a price alert was met."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AdifliConfigEntry
from .const import DOMAIN
from .entity import AdifliListEntity
from .news import ALERTS, MET, STARTED


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AdifliConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            PriceAlertMet(entry),
            *(
                PromotionStarted(coordinator, list_id)
                for list_id, state in coordinator.data.items()
                if state is not None
            ),
        ]
    )


class _Told(EventEntity):
    """An event entity that fires what the coordinator's news hands it."""

    _attr_has_entity_name = True
    _news_key: str

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._news.listen(self._news_key, self._fire))

    @callback
    def _fire(self, event_type: str, attributes: dict[str, Any]) -> None:
        self._trigger_event(event_type, attributes)
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Always, while loaded: an event does not go stale, and coming back
        from unavailable would look like a new one."""
        return True


class PromotionStarted(_Told, AdifliListEntity):
    """An unticked item of the list started to carry a promotion."""

    _attr_translation_key = "promotion"
    _attr_event_types = [STARTED]

    def __init__(self, coordinator, list_id: str) -> None:
        super().__init__(coordinator, list_id, "promotion")
        self._news = coordinator.news
        self._news_key = list_id


class PriceAlertMet(_Told):
    """One of the account's price alerts was met."""

    _attr_translation_key = "price_alert"
    _attr_event_types = [MET]
    _attr_should_poll = False
    _news_key = ALERTS

    def __init__(self, entry: AdifliConfigEntry) -> None:
        self._news = entry.runtime_data.news
        self._attr_unique_id = f"{entry.entry_id}_price_alert"
        # Alerts are the account's, not a list's: a device for the connection.
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Adifli",
            manufacturer="Adifli",
            entry_type=DeviceEntryType.SERVICE,
        )
