"""What every Adifli entity shares: one device per list."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import AdifliCoordinator, ListState


class AdifliListEntity(CoordinatorEntity[AdifliCoordinator]):
    """An entity of one Adifli list."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: AdifliCoordinator, list_id: str, key: str) -> None:
        super().__init__(coordinator)
        self._list_id = list_id
        self._attr_unique_id = f"{list_id}_{key}"
        state = coordinator.data[list_id]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, list_id)},
            name=state.list["name"] if state else None,
            manufacturer="Adifli",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def state_of_list(self) -> ListState | None:
        return self.coordinator.data.get(self._list_id)

    @property
    def available(self) -> bool:
        """Unavailable while Adifli is unreachable or the list is gone."""
        return super().available and self.state_of_list is not None
