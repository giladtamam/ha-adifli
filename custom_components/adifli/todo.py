"""A to-do list per Adifli list: read, add, tick, edit, move and remove."""

from __future__ import annotations

import logging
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

_LOGGER = logging.getLogger(__name__)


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


def _same(name: str) -> str:
    """A product name as Adifli compares it."""
    return name.strip().casefold()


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
        client = self.coordinator.client

        async def write() -> None:
            # The card sends the name with every tick: only a different name
            # is a rename.
            # Adifli matches product names without case, so neither is that.
            if item.summary and _same(item.summary) != _same(name):
                await self._replace(current, item)
                return
            changes: dict[str, Any] = {}
            if done != current["done"]:
                changes["done"] = done
            notes = (item.description or "").strip() or None
            # A tick by voice carries no description: that is not "clear the
            # notes". The card sends the notes along with every tick.
            if notes != current["notes"] and not (
                item.description is None and "done" in changes
            ):
                changes["notes"] = notes
            if changes:
                await client.update_item(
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
        if uid == previous_uid:
            return

        async def write() -> None:
            # The order must name every item, so it starts from the list as
            # it is now, not as it was at the last poll.
            order = await self._order()
            if uid not in order or previous_uid not in (None, *order):
                raise NotFound(uid)
            order.remove(uid)
            order.insert(
                0 if previous_uid is None else order.index(previous_uid) + 1, uid
            )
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

    async def _order(self) -> list[str]:
        current = await self.coordinator.client.list(self._household_id, self._list_id)
        return [item["id"] for item in current["items"]]

    async def _add(
        self,
        name: str | None,
        notes: str | None,
        status: TodoItemStatus | None,
    ) -> dict[str, Any]:
        """Add a free-text item.

        Creating a Household Product whose name exists returns that product.
        """
        client = self.coordinator.client
        product = await client.create_product(self._household_id, (name or "").strip())
        created = await client.add_item(
            self._household_id,
            self._list_id,
            {
                "householdProductId": product["id"],
                **({"notes": notes.strip()} if notes and notes.strip() else {}),
            },
        )
        if status == TodoItemStatus.COMPLETED:
            await client.update_item(
                self._household_id, self._list_id, created["id"], {"done": True}
            )
        return created

    async def _replace(self, old: dict[str, Any], item: TodoItem) -> None:
        """Rename: a free-text item of the new name takes the old one's place.

        It keeps the amount, the notes and the tick.
        """
        client = self.coordinator.client

        async def renamed(current: dict[str, Any]) -> dict[str, Any]:
            product = await client.create_product(
                self._household_id, (item.summary or "").strip()
            )
            notes = (item.description or "").strip()
            return {
                "householdProductId": product["id"],
                **{
                    key: current[key]
                    for key in ("quantity", "estimatedWeightKg")
                    if current[key] is not None
                },
                **({"notes": notes} if notes else {}),
            }

        await self.coordinator.replace_item(
            self._household_id,
            self._list_id,
            old["id"],
            renamed,
            done=item.status == TodoItemStatus.COMPLETED,
        )

    async def _change(self, write: Callable[[], Awaitable[None]]) -> None:
        """Write to Adifli, say why when it fails, and read the list again."""
        try:
            await write()
        except AuthExpired as error:
            self.coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="connection_ended"
            ) from error
        except AdifliError as error:
            # Part of the change may have gone through: show what is there.
            await self.coordinator.async_refresh()
            key = (
                "item_gone"
                if isinstance(error, NotFound)
                else "cannot_connect"
                if isinstance(error, (Unavailable, RateLimited))
                else "refused"
            )
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key=key
            ) from error
        await self.coordinator.async_refresh()
