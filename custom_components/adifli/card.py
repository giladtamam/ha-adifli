"""The Adifli list card: its file, and the websocket commands it talks to.

The card (www/adifli-list-card.js) shows one list with pictures and prices,
searches the catalog and adds what is tapped. Ticks and removals go through
the to-do services; what those cannot do is here. See docs/plan.md, v0.5.
"""

from __future__ import annotations

import json
import math
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .api import AdifliError, AuthExpired
from .const import CONF_HOUSEHOLD_ID, CONF_LIST_ID, CONF_LISTS, DOMAIN
from .coordinator import AdifliCoordinator, ListState, failure, matched_item
from .images import picture

CARD_URL = f"/{DOMAIN}/adifli-list-card.js"
CARD_FILE = Path(__file__).parent / "www" / "adifli-list-card.js"
VERSION = json.loads((Path(__file__).parent / "manifest.json").read_text("utf-8"))[
    "version"
]

SEARCH_MIN = 3
SEARCH_MAX = 120


async def async_setup_card(hass: HomeAssistant) -> None:
    """Serve the card and make every dashboard load it."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(CARD_FILE), cache_headers=False)]
    )
    for command in (subscribe, search, add, amount):
        websocket_api.async_register_command(hass, command)
    if "frontend" in hass.config.components:
        from homeassistant.components import frontend  # noqa: PLC0415

        # The version makes a browser fetch the file again after an update.
        frontend.add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")


def view(
    state: ListState | None, names: dict[str, str], images
) -> dict[str, Any] | None:
    """What the card shows of a list; None for a list gone from Adifli."""
    if state is None:
        return None
    pricing = state.pricing
    my_branch = pricing["myBranch"] if pricing else None
    current = bool(my_branch) and my_branch["status"] == "current"
    basket = pricing["basket"] if current else None
    mine = basket["myBranch"] if basket else None
    cheapest = basket["cheapest"] if basket and mine else None
    priced = (
        {item["itemId"]: item["myBranch"] for item in pricing["items"]}
        if current
        else {}
    )
    items = []
    for item in state.list["items"]:
        price = None if item["done"] else priced.get(item["id"])
        product_id = item["exactProductId"]
        by_weight = item["estimatedWeightKg"] is not None
        promotion = price["promotion"] if price else None
        items.append(
            {
                "id": item["id"],
                "name": state.item_name(item, names),
                "done": item["done"],
                "amount": float(item["estimatedWeightKg"])
                if by_weight
                else item["quantity"] or 1,
                "by_weight": by_weight,
                "product": product_id is not None,
                "image": images.of(product_id),
                "total": price["estimatedTotal"] if price else None,
                "promotion": promotion["description"] if promotion else None,
            }
        )
    return {
        "name": state.list["name"],
        "branch": my_branch["branch"]["chainName"] if current else None,
        "total": mine["amount"] if mine else None,
        "priced": mine["matchedItemCount"] if mine else 0,
        "of": mine["totalItemCount"] if mine else 0,
        "cheaper": {
            "chain": cheapest["branch"]["chainName"],
            "saving": cheapest["saving"],
        }
        if cheapest and Decimal(cheapest["saving"]) > 0
        else None,
        "items": items,
    }


def _the_list(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    entity_id: str,
    policy: str,
) -> tuple[AdifliCoordinator, str, str]:
    """The coordinator, household and list behind an Adifli to-do entity."""
    if not connection.user.permissions.check_entity(entity_id, policy):
        raise Unauthorized(entity_id=entity_id)
    entity = er.async_get(hass).async_get(entity_id)
    if entity is None or entity.platform != DOMAIN or entity.domain != "todo":
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="not_a_list"
        )
    entry = hass.config_entries.async_get_entry(entity.config_entry_id)
    if entry is None or entry.state is not ConfigEntryState.LOADED:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="cannot_connect"
        )
    list_id = entity.unique_id.removesuffix("_todo")
    for chosen in entry.data[CONF_LISTS]:
        if chosen[CONF_LIST_ID] == list_id:
            return entry.runtime_data, chosen[CONF_HOUSEHOLD_ID], list_id
    raise HomeAssistantError(translation_domain=DOMAIN, translation_key="item_gone")


@websocket_api.websocket_command(
    {
        vol.Required("type"): "adifli/list/subscribe",
        vol.Required("entity_id"): cv.entity_id,
    }
)
@callback
def subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The list's view now, and again whenever it changed."""
    coordinator, _, list_id = _the_list(hass, connection, msg["entity_id"], POLICY_READ)
    sent: list[Any] = []

    @callback
    def send() -> None:
        current = view(
            (coordinator.data or {}).get(list_id),
            coordinator.names(list_id),
            coordinator.images,
        )
        if sent and sent[0] == current:
            return
        sent[:] = [current]
        connection.send_message(
            websocket_api.event_message(msg["id"], {"view": current})
        )

    stop_listening = coordinator.async_add_listener(send)

    @callback
    def ended() -> None:
        """The entry unloads: this coordinator will not say anything more."""
        stop_listening()
        connection.subscriptions.pop(msg["id"], None)
        connection.send_message(websocket_api.event_message(msg["id"], {"ended": True}))

    @callback
    def unsubscribe() -> None:
        stop_listening()
        coordinator.card_ended.discard(ended)

    coordinator.card_ended.add(ended)
    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command(
    {
        vol.Required("type"): "adifli/search",
        vol.Required("entity_id"): cv.entity_id,
        vol.Required("text"): str,
    }
)
@websocket_api.async_response
async def search(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Catalog products for the typed words."""
    coordinator, _, list_id = _the_list(
        hass, connection, msg["entity_id"], POLICY_CONTROL
    )
    text = msg["text"].strip()
    if not SEARCH_MIN <= len(text) <= SEARCH_MAX:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="search_length"
        )
    if not coordinator.may_search():
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="slow_down")
    try:
        products = await coordinator.search(list_id, text)
    except AuthExpired as error:
        coordinator.config_entry.async_start_reauth(hass)
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="connection_ended"
        ) from error
    except AdifliError as error:
        raise failure(error) from error
    state = (coordinator.data or {}).get(list_id)
    to_buy = {
        item["exactProductId"]
        for item in (state.list["items"] if state else [])
        if not item["done"]
    }
    connection.send_result(
        msg["id"],
        {
            "products": [
                {
                    "id": product["id"],
                    "name": product["nameHe"],
                    "brand": product["brand"],
                    "size": product["size"],
                    "image": picture(product),
                    "by_weight": product["pricingUnit"] == "kg",
                    "on_list": product["id"] in to_buy,
                }
                for product in products
            ]
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "adifli/add",
        vol.Required("entity_id"): cv.entity_id,
        vol.Required("product_id"): str,
        # The free-text item this product is picked for: it takes its place.
        vol.Optional("replaces"): str,
    }
)
@websocket_api.async_response
async def add(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Put a product a search found on the list."""
    coordinator, household_id, list_id = _the_list(
        hass, connection, msg["entity_id"], POLICY_CONTROL
    )
    product = coordinator.found.get(msg["product_id"])
    if product is None:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="refused")
    client = coordinator.client

    async def replace() -> None:
        async def matched(old: dict[str, Any]) -> dict[str, Any]:
            if old["exactProductId"]:
                # Only a free-text item is waiting for its product.
                raise AdifliError(msg["replaces"])
            return matched_item(product, old)

        # As Configure does it: amount, notes and place kept, and only an
        # item still to buy.
        await coordinator.replace_item(
            household_id,
            list_id,
            msg["replaces"],
            matched,
            name=product["nameHe"],
            only_open=True,
        )
        await coordinator.images.keep(product["id"], picture(product))

    async def change() -> None:
        # The list as it is now: the product may be on it since the search.
        current = await client.list(household_id, list_id)
        same = [
            item for item in current["items"] if item["exactProductId"] == product["id"]
        ]
        if any(not item["done"] for item in same):
            return
        if same:
            # Bought before: it is wanted again.
            await client.update_item(
                household_id, list_id, same[0]["id"], {"done": False}
            )
            return
        created = await client.add_item(
            household_id,
            list_id,
            {
                "exactProductId": product["id"],
                **(
                    {"estimatedWeightKg": "1"}
                    if product["pricingUnit"] == "kg"
                    else {"quantity": 1}
                ),
            },
        )
        # Shown at once, before the price read names the product.
        coordinator.name_item(list_id, created["id"], product["nameHe"])
        await coordinator.images.keep(product["id"], picture(product))

    await coordinator.write(replace if "replaces" in msg else change)
    connection.send_result(msg["id"])


def _weight(value: float) -> str | None:
    """The amount as Adifli takes a weight: up to 99.999 kg, 3 decimals."""
    try:
        weight = Decimal(str(value)).quantize(Decimal("0.001"))
    except InvalidOperation:
        return None
    if not 0 < weight < 100:
        return None
    return format(weight.normalize(), "f")


@websocket_api.websocket_command(
    {
        vol.Required("type"): "adifli/amount",
        vol.Required("entity_id"): cv.entity_id,
        vol.Required("item_id"): str,
        vol.Required("amount"): vol.Coerce(float),
    }
)
@websocket_api.async_response
async def amount(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """How many of an item, or how many kilograms."""
    coordinator, household_id, list_id = _the_list(
        hass, connection, msg["entity_id"], POLICY_CONTROL
    )
    state = (coordinator.data or {}).get(list_id)
    item = next(
        (
            item
            for item in (state.list["items"] if state else [])
            if item["id"] == msg["item_id"]
        ),
        None,
    )
    if item is None:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="item_gone")
    wanted = msg["amount"]
    if not math.isfinite(wanted):
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="refused")
    if item["estimatedWeightKg"] is not None:
        weight = _weight(wanted)
        changes: dict[str, Any] | None = (
            {"estimatedWeightKg": weight} if weight else None
        )
    else:
        changes = (
            {"quantity": int(wanted)}
            if wanted == int(wanted) and 1 <= wanted <= 99
            else None
        )
    if changes is None:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="refused")

    async def change() -> None:
        await coordinator.client.update_item(household_id, list_id, item["id"], changes)

    await coordinator.write(change)
    connection.send_result(msg["id"])
