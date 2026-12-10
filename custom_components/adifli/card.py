"""The Adifli list card: its file, and the websocket commands it talks to.

The card (www/adifli-list-card.js) shows one list with pictures and prices,
searches the catalog and adds what is tapped. Ticks and removals go through
the to-do services; what those cannot do is here. See docs/plan.md, v0.5.
"""

from __future__ import annotations

import contextlib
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

from .aisles import AISLES, aisle_for
from .api import AdifliError, AuthExpired, NotFound
from .const import CONF_HOUSEHOLD_ID, CONF_LIST_ID, CONF_LISTS, DOMAIN
from .coordinator import AdifliCoordinator, ListState, failure, matched_item
from .images import picture
from .news import shekels

WWW = Path(__file__).parent / "www"
CARD_URL = f"/{DOMAIN}/adifli-list-card.js"
CARD_FILE = WWW / "adifli-list-card.js"
# The card and the modules it imports by a link next to its own.
CARD_FILES = sorted(WWW.glob("*.js"))
VERSION = json.loads((Path(__file__).parent / "manifest.json").read_text("utf-8"))[
    "version"
]

SEARCH_MIN = 3
SEARCH_MAX = 120
# A search gives 10 products; two sets of results may be priced together.
PRICED_MAX = 20


async def async_setup_card(hass: HomeAssistant) -> None:
    """Serve the card and make every dashboard load it."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(f"/{DOMAIN}/{file.name}", str(file), cache_headers=False)
            for file in CARD_FILES
        ]
    )
    for command in (subscribe, search, priced, add, amount, alert):
        websocket_api.async_register_command(hass, command)
    if "frontend" in hass.config.components:
        from homeassistant.components import frontend  # noqa: PLC0415

        # The version makes a browser fetch the file again after an update.
        frontend.add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")


BRANCHES_SHOWN = 8


def _branches(pricing: dict[str, Any] | None, mine: str | None) -> list[dict[str, Any]]:
    """The same basket at the nearby branches: what the items My Branch
    prices cost at each. My Branch first, then those that have them all,
    cheapest first (the first of them is the basket's `cheapest`), then the
    others by how many they have."""
    if not pricing or mine is None or not pricing["basket"]["myBranch"]:
        return []
    like = [
        index
        for index, item in enumerate(pricing["items"])
        if item["myBranch"] is not None
    ]
    rows = []
    for total in pricing["branches"]:
        prices = [total["prices"][index] for index in like]
        have = [Decimal(price) for price in prices if price is not None]
        if not have:
            continue
        rows.append(
            (
                # My Branch, then the most of the basket, then the cheapest;
                # equal totals as the server settles `cheapest`: the nearer
                # branch, then by id.
                (
                    total["branch"]["id"] != mine,
                    -len(have),
                    sum(have, Decimal(0)),
                    total["branch"].get("distanceMeters") or 0,
                    total["branch"]["id"],
                ),
                {
                    "chain": total["branch"]["chainName"],
                    "branch": total["branch"]["branchName"],
                    "total": format(sum(have, Decimal(0)), ".2f"),
                    "priced": len(have),
                    "of": len(like),
                    "mine": total["branch"]["id"] == mine,
                },
            )
        )
    rows.sort(key=lambda row: row[0])
    return [row for _, row in rows[:BRANCHES_SHOWN]]


def view(
    state: ListState | None,
    names: dict[str, str],
    images,
    habits=None,
    concepts: dict[str, str] | None = None,
    bells: dict[str, dict[str, Any]] | None = None,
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
    priced = {item["itemId"]: item for item in pricing["items"]} if current else {}
    to_buy = {
        item["exactProductId"] for item in state.list["items"] if not item["done"]
    }
    items = []
    for item in state.list["items"]:
        read = {} if item["done"] else priced.get(item["id"], {})
        price = read.get("myBranch")
        nearby = read.get("cheaperNearby")
        product_id = item["exactProductId"]
        # A free-text item whose words were matched to a product before.
        pick = (
            habits.pick_for(item["householdProductName"])
            if habits and product_id is None and not item["done"]
            else None
        )
        # The price alert on the product, of an item still to buy.
        watched = None if item["done"] else (bells or {}).get(product_id)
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
                # By what the product is, where the catalog said; else by
                # its name.
                "aisle": aisle_for(
                    name=state.item_name(item, names),
                    concept=(concepts or {}).get(product_id),
                ),
                "product": product_id is not None,
                "image": images.of(product_id),
                "total": price["estimatedTotal"] if price else None,
                "promotion": promotion["description"] if promotion else None,
                "cheaper": {
                    "chain": nearby["branch"]["chainName"],
                    # None when My Branch does not sell it.
                    "difference": nearby["difference"],
                    "price": nearby["price"]["estimatedTotal"],
                }
                if nearby
                else None,
                "remembered": {"id": pick["id"], "name": pick["nameHe"]}
                if pick and pick["id"] not in to_buy
                else None,
                "alert": {
                    "id": watched["id"],
                    "target": shekels(watched["targetPriceAgorot"]),
                    # One set in the Adifli app is the app's to change.
                    "ours": bool(habits) and habits.ours(watched["id"]),
                }
                if watched
                else None,
            }
        )
    return {
        "name": state.list["name"],
        # The order a shopper walks the store.
        "aisles": list(AISLES),
        # Bought often, and not to buy now: one tap adds it.
        "regulars": habits.regulars(state.list["items"]) if habits else [],
        # Whether a product row has a bell: the server takes alerts from here.
        "alerts": bells is not None,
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
        "branches": _branches(pricing, my_branch["branch"]["id"]) if current else [],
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
            coordinator.habits,
            coordinator.concepts(list_id),
            coordinator.bells(),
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
        # Asked by the typing, not by Enter.
        vol.Optional("typing"): bool,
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
        products = (
            await coordinator.suggest(list_id, text) if msg.get("typing") else None
        )
        # The full search: for Enter, and for a server without suggestions.
        full = products is None
        if full:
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
            ],
            # False: Enter on the same words has more to find.
            "full": full,
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "adifli/priced",
        vol.Required("entity_id"): cv.entity_id,
        vol.Required("product_ids"): vol.All([str], vol.Length(max=PRICED_MAX)),
    }
)
@websocket_api.async_response
async def priced(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """What the products a search found cost at My Branch, by product id.

    Empty when there is nothing to tell: no My Branch, a server that does
    not price for Home Assistant, or too many reads.
    """
    coordinator, _, list_id = _the_list(
        hass, connection, msg["entity_id"], POLICY_CONTROL
    )
    try:
        prices = await coordinator.priced(
            list_id,
            [
                product_id
                for product_id in msg["product_ids"]
                # Only what a search found, and what the route can price.
                if product_id in coordinator.found
                and product_id.endswith((":each", ":kg"))
            ],
        )
    except AuthExpired as error:
        coordinator.config_entry.async_start_reauth(hass)
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="connection_ended"
        ) from error
    connection.send_result(msg["id"], prices)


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
    # From a search, or remembered from an earlier pick.
    product = coordinator.found.get(msg["product_id"]) or coordinator.habits.product(
        msg["product_id"]
    )
    if product is None:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="refused")
    client = coordinator.client

    async def replace() -> None:
        async def matched(old: dict[str, Any]) -> dict[str, Any]:
            if old["exactProductId"]:
                # Only a free-text item is waiting for its product.
                raise AdifliError(msg["replaces"])
            return matched_item(product, old)

        words: list[str] = []

        async def matched_and_noted(old: dict[str, Any]) -> dict[str, Any]:
            words.append(old["householdProductName"] or "")
            return await matched(old)

        # As Configure does it: amount, notes and place kept, and only an
        # item still to buy.
        await coordinator.replace_item(
            household_id,
            list_id,
            msg["replaces"],
            matched_and_noted,
            name=product["nameHe"],
            only_open=True,
        )
        await coordinator.images.keep(product["id"], picture(product))
        # The next item written with these words offers this product.
        await coordinator.habits.remember_pick(words[0], product)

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


@websocket_api.websocket_command(
    {
        vol.Required("type"): "adifli/alert",
        vol.Required("entity_id"): cv.entity_id,
        vol.Required("item_id"): str,
        vol.Required("on"): bool,
    }
)
@websocket_api.async_response
async def alert(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Set a price alert on an item's product, or remove the one set here."""
    coordinator, _, list_id = _the_list(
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
    product_id = item["exactProductId"]
    name = state.item_name(item, coordinator.names(list_id))
    bells = coordinator.bells()
    # Only a product, and one with a name to call the alert by.
    if bells is None or not product_id or name == product_id:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="refused")
    existing = bells.get(product_id)
    habits = coordinator.habits
    client = coordinator.client
    if msg["on"]:
        if existing:
            connection.send_result(msg["id"])
            return
        # The centre of the area the alert watches. A home never set is 0, 0.
        latitude, longitude = hass.config.latitude, hass.config.longitude
        if not latitude and not longitude:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="no_home"
            )
    elif not existing:
        connection.send_result(msg["id"])
        return
    elif not habits.ours(existing["id"]):
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="alert_exists"
        )

    created: set[str] = set()

    async def change() -> None:
        try:
            if msg["on"]:
                made = await client.create_price_alert(
                    product_id, name, latitude, longitude
                )
                created.add(made["id"])
                await habits.alert_set(made["id"])
            else:
                # Gone already when it was removed in the app in this moment.
                with contextlib.suppress(NotFound):
                    await client.delete_price_alert(existing["id"])
        except AdifliError as error:
            coordinator.closes("alerts", error)
            raise
        finally:
            # Read again with the poll that follows, also after a refusal:
            # an alert set in the app meanwhile shows. Only now: a poll that
            # ran while Adifli worked read the alerts as they were before.
            coordinator.alerts_changed()

    reads = coordinator.alert_reads
    try:
        await coordinator.write(change)
    finally:
        if coordinator.alert_reads > reads:
            # The one just set stays ours, whatever that read saw of it.
            await habits.alerts_are(
                {one["id"] for one in coordinator.alerts or []} | created
            )
    connection.send_result(msg["id"])
