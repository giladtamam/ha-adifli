"""A to-do list per Adifli list: read, add, tick, edit, move and remove."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AdifliConfigEntry
from .api import AdifliError, AuthExpired, NotFound, RateLimited, Unavailable
from .const import CONF_HOUSEHOLD_ID, CONF_LIST_ID, CONF_LISTS, DOMAIN
from .entity import AdifliListEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AdifliConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    households = {
        selected[CONF_LIST_ID]: selected[CONF_HOUSEHOLD_ID]
        for selected in entry.data[CONF_LISTS]
    }
    async_add_entities(
        AdifliTodoList(coordinator, list_id, households[list_id])
        for list_id, state in coordinator.data.items()
        if state is not None
    )


class AdifliTodoList(AdifliListEntity, TodoListEntity):
    """The list's items, in the list's order."""

    # The list is the device, so the entity takes the device's name.
    _attr_name = None
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
        | TodoListEntityFeature.MOVE_TODO_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    def __init__(self, coordinator, list_id: str, household_id: str) -> None:
        super().__init__(coordinator, list_id, "todo")
        self._household_id = household_id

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

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Add what was typed or said as a free-text item."""

        async def write() -> None:
            await self._add(item.summary, item.description, item.status)

        await self._change(write)

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Tick, untick or change the notes; a new name replaces the item."""
        current = self._item(item.uid)
        state = self.state_of_list
        name = state.item_name(current, self.coordinator.names(self._list_id))
        done = item.status == TodoItemStatus.COMPLETED

        async def write() -> None:
            if item.summary and item.summary != name:
                # Adifli has no rename: a new item takes the old one's place.
                order = [each["id"] for each in state.list["items"]]
                created = await self._add(item.summary, item.description, item.status)
                await self.coordinator.client.delete_item(
                    self._household_id, self._list_id, current["id"]
                )
                order[order.index(current["id"])] = created["id"]
                await self.coordinator.client.reorder_items(
                    self._household_id, self._list_id, order
                )
                return
            changes: dict[str, Any] = {}
            if done != current["done"]:
                changes["done"] = done
            if (item.description or None) != current["notes"]:
                changes["notes"] = item.description or None
            if changes:
                await self.coordinator.client.update_item(
                    self._household_id, self._list_id, current["id"], changes
                )

        await self._change(write)

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        async def write() -> None:
            for uid in uids:
                try:
                    await self.coordinator.client.delete_item(
                        self._household_id, self._list_id, uid
                    )
                except NotFound:
                    # Already removed in the app.
                    continue

        await self._change(write)

    async def async_move_todo_item(
        self, uid: str, previous_uid: str | None = None
    ) -> None:
        """Put the item after `previous_uid`, or first."""
        self._item(uid)
        order = [
            item["id"] for item in self.state_of_list.list["items"] if item["id"] != uid
        ]
        position = 0
        if previous_uid is not None:
            self._item(previous_uid)
            position = order.index(previous_uid) + 1
        order.insert(position, uid)

        async def write() -> None:
            await self.coordinator.client.reorder_items(
                self._household_id, self._list_id, order
            )

        await self._change(write)

    def _item(self, uid: str | None) -> dict[str, Any]:
        state = self.state_of_list
        for item in state.list["items"] if state else []:
            if item["id"] == uid:
                return item
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="item_gone")

    async def _add(
        self, name: str | None, notes: str | None, status: TodoItemStatus | None
    ) -> dict[str, Any]:
        """Add a free-text item: the household's product of that name, or a new one."""
        client = self.coordinator.client
        name = (name or "").strip()
        product = next(
            (
                product
                for product in await client.products(self._household_id)
                if product["name"] == name
            ),
            None,
        ) or await client.create_product(self._household_id, name)
        created = await client.add_item(
            self._household_id,
            self._list_id,
            {
                "householdProductId": product["id"],
                **({"notes": notes} if notes else {}),
            },
        )
        if status == TodoItemStatus.COMPLETED:
            await client.update_item(
                self._household_id, self._list_id, created["id"], {"done": True}
            )
        return created

    async def _change(self, write: Callable[[], Awaitable[None]]) -> None:
        """Write to Adifli, say why when it fails, then read the list again."""
        try:
            await write()
        except AuthExpired as error:
            self.coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="connection_ended"
            ) from error
        except NotFound as error:
            await self.coordinator.async_refresh()
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="item_gone"
            ) from error
        except (Unavailable, RateLimited) as error:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            ) from error
        except AdifliError as error:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="refused"
            ) from error
        await self.coordinator.async_refresh()
