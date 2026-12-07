"""A to-do list per Adifli list. Read-only in v0.1."""

from __future__ import annotations

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AdifliConfigEntry
from .entity import AdifliListEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AdifliConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        AdifliTodoList(coordinator, list_id, "todo")
        for list_id, state in coordinator.data.items()
        if state is not None
    )


class AdifliTodoList(AdifliListEntity, TodoListEntity):
    """The list's items, in the list's order."""

    # The list is the device, so the entity takes the device's name.
    _attr_name = None

    @property
    def todo_items(self) -> list[TodoItem] | None:
        state = self.state_of_list
        if state is None:
            return None
        names = self.coordinator.names(self._list_id)
        return [
            TodoItem(
                uid=item["id"],
                summary=state.item_name(item, names),
                status=TodoItemStatus.COMPLETED
                if item["done"]
                else TodoItemStatus.NEEDS_ACTION,
                description=item["notes"],
            )
            for item in state.list["items"]
        ]
