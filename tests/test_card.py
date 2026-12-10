"""The card's side of Home Assistant: its file, its commands, its pictures."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, UrlManager
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMockResponse,
)

from custom_components.adifli import images
from custom_components.adifli.aisles import AISLES
from custom_components.adifli.card import (
    CARD_FILE,
    CARD_FILES,
    CARD_URL,
    VERSION,
    view,
)
from custom_components.adifli.const import DOMAIN, SEARCHES_A_MINUTE
from custom_components.adifli.coordinator import ListState

from .conftest import LIST_ID, LIST_URL, PRICES_URL, fixture

TODO = "todo.qnyvt_lshbv"
ITEMS_URL = f"{LIST_URL}/items"
RESOLVE_URL = "https://api.adifli.co.il/v1/catalog/resolve"

MILK = "a1000000-0000-4000-8000-000000000001"
TOMATOES = "a1000000-0000-4000-8000-000000000002"
CANDLES = "a1000000-0000-4000-8000-000000000003"
COFFEE = "a1000000-0000-4000-8000-000000000004"
NEW_ITEM = "c3000000-0000-4000-8000-000000000009"
MILK_PRODUCT = "gtin:7290000000008:each"
TOMATOES_PRODUCT = "gtin:2000000000015:kg"
COFFEE_PRODUCT = "gtin:7290000000053:each"
COTTAGE = "gtin:7290000000091:each"
CUCUMBERS = "gtin:2000000000022:kg"
PICTURE = "https://api.adifli.co.il/pictures/cottage-thumb.jpg"


def suggestion(product_id: str, name: str, **fields) -> dict:
    return {
        "id": product_id,
        "nameHe": name,
        "brand": None,
        "size": None,
        "imageUrl": None,
        "pricingUnit": "kg" if product_id.endswith(":kg") else "each",
        **fields,
    }


def found(*products: dict) -> dict:
    if not products:
        return {"status": "no_match", "via": None, "products": []}
    return {"status": "matched", "via": "catalog", "products": list(products)}


def items() -> list[dict]:
    return fixture("list")["items"]


def adifli_has(api, list_items: list[dict]) -> None:
    api.clear_requests()
    api.get(LIST_URL, json={**fixture("list"), "items": list_items})
    api.get(PRICES_URL, json=fixture("prices"))


def writes(api) -> list[tuple]:
    return [
        (call[0], str(call[1]), call[2])
        for call in api.mock_calls
        if call[0] != "GET" and str(call[1]) != RESOLVE_URL
    ]


def searches(api) -> list[dict]:
    return [call[2] for call in api.mock_calls if str(call[1]) == RESOLVE_URL]


async def setup(hass: HomeAssistant, entry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory, **by) -> None:
    freezer.tick(timedelta(**(by or {"minutes": 1})))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def ask(client, command: str, **data) -> dict:
    await client.send_json_auto_id({"type": command, "entity_id": TODO, **data})
    return await client.receive_json()


async def subscribed(client, entity_id: str = TODO) -> dict:
    """Subscribe, and give the first view."""
    await client.send_json_auto_id(
        {"type": "adifli/list/subscribe", "entity_id": entity_id}
    )
    assert (await client.receive_json())["success"]
    return (await client.receive_json())["event"]["view"]


async def nothing_more(client) -> bool:
    """Whether the next message is the answer to a ping, not a view."""
    await client.send_json_auto_id({"type": "ping"})
    return (await client.receive_json())["type"] == "pong"


def by_id(shown: dict) -> dict[str, dict]:
    return {item["id"]: item for item in shown["items"]}


# ---- the file ----


async def test_home_assistant_serves_the_card_named_by_its_version(
    hass: HomeAssistant, api, entry, hass_client
) -> None:
    await setup(hass, entry)

    response = await (await hass_client()).get(CARD_URL)

    assert response.status == 200
    manifest = json.loads(CARD_FILE.parent.parent.joinpath("manifest.json").read_text())
    assert manifest["version"] == VERSION
    # A browser fetches the file again only when the version in its link
    # changes: the two move together.
    lines = (await response.text()).splitlines()
    assert lines[0] == f"// adifli-list-card {VERSION}"
    # The modules it imports are served next to it, and their links carry
    # the same version: a new card never runs with an older module.
    imported = re.findall(
        r'^import .* from "\./([^"?]+)\?v=([^"]+)";$', "\n".join(lines), re.M
    )
    assert imported == [
        (file.name, VERSION) for file in CARD_FILES if file != CARD_FILE
    ]
    for name, version in imported:
        module = await (await hass_client()).get(f"/{DOMAIN}/{name}?v={version}")
        assert module.status == 200
        assert (await module.text()).startswith(f"// adifli-list-card {VERSION}")


async def test_every_dashboard_loads_the_card_when_there_is_a_frontend(
    hass: HomeAssistant, api, entry
) -> None:
    # The frontend package is not installed for the tests: this is what its
    # setup leaves behind.
    hass.config.components.add("frontend")
    hass.data[DATA_EXTRA_MODULE_URL] = UrlManager(lambda change, url: None, [])

    await setup(hass, entry)

    assert hass.data[DATA_EXTRA_MODULE_URL].urls == {f"{CARD_URL}?v={VERSION}"}


async def test_the_three_text_files_and_the_card_name_the_same_errors() -> None:
    folder = Path(images.__file__).parent
    keys = [
        set(json.loads((folder / name).read_text("utf-8"))["exceptions"])
        for name in ("strings.json", "translations/en.json", "translations/he.json")
    ]
    assert keys[0] == keys[1] == keys[2]
    assert {"slow_down", "search_length", "not_a_list"} <= keys[0]


# ---- the view ----


async def test_the_view_has_the_rows_with_prices_and_the_totals(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)

    shown = await subscribed(await hass_ws_client(hass))

    assert {key: shown[key] for key in shown if key != "items"} == {
        "name": "קניות לשבוע",
        "branch": "אושר עד",
        "total": "24.85",
        "priced": 2,
        "of": 3,
        "cheaper": {"chain": "רמי לוי", "saving": "1.75"},
        "aisles": list(AISLES),
        "regulars": [],
        # A server without ticket 311: no bells.
        "alerts": False,
        # The same two items at both: the second row is the chip's branch,
        # 24.85 less 1.75.
        "branches": [
            {
                "chain": "אושר עד",
                "branch": "פתח תקווה — סגולה",
                "total": "24.85",
                "priced": 2,
                "of": 2,
                "mine": True,
            },
            {
                "chain": "רמי לוי",
                "branch": "בני ברק",
                "total": "23.10",
                "priced": 2,
                "of": 2,
                "mine": False,
            },
        ],
    }
    assert [item["id"] for item in shown["items"]] == [MILK, TOMATOES, CANDLES, COFFEE]
    rows = by_id(shown)
    assert rows[MILK] == {
        "id": MILK,
        "name": "חלב 3% 1 ליטר",
        "done": False,
        "amount": 2,
        "by_weight": False,
        "aisle": "dairy",
        "product": True,
        "image": None,
        "total": "13.00",
        "promotion": "2 ב-10 ₪",
        "cheaper": {"chain": "רמי לוי", "difference": "1.20", "price": "11.80"},
        "remembered": None,
        "alert": None,
    }
    assert rows[TOMATOES]["amount"] == 1.5
    assert rows[TOMATOES]["by_weight"] is True
    assert rows[TOMATOES]["total"] == "11.85"
    assert rows[TOMATOES]["promotion"] is None
    # Free text, and ticked: no product, no price.
    assert rows[CANDLES]["name"] == "נרות שבת"
    assert rows[CANDLES]["product"] is False
    assert rows[CANDLES]["done"] is True
    assert rows[CANDLES]["total"] is None
    # A product My Branch does not sell has no price there.
    assert rows[COFFEE]["total"] is None
    # It says where it is sold, and for how much: there is no difference.
    assert rows[COFFEE]["cheaper"] == {
        "chain": "רמי לוי",
        "difference": None,
        "price": "24.90",
    }
    assert rows[TOMATOES]["cheaper"] is None
    assert rows[CANDLES]["cheaper"] is None
    # Each by its name: the product's, or the words of a free-text item.
    assert [rows[item]["aisle"] for item in (TOMATOES, CANDLES, COFFEE)] == [
        "produce",
        "household",
        "pantry",
    ]
    assert shown["aisles"][0] == "produce" and shown["aisles"][-1] == "other"


def test_a_ticked_item_shows_no_price_even_when_adifli_prices_it() -> None:
    listed = fixture("list")
    listed["items"][0]["done"] = True

    shown = view(ListState(listed, fixture("prices")), {}, images_of({}))

    assert by_id(shown)[MILK]["total"] is None
    assert by_id(shown)[MILK]["promotion"] is None
    # Nor where it is cheaper: it is bought.
    assert by_id(shown)[MILK]["cheaper"] is None


def images_of(known: dict[str, str]):
    class Known:
        def of(self, product_id):
            return known.get(product_id)

    return Known()


@pytest.mark.parametrize(
    "pricing",
    [
        None,
        {**fixture("prices"), "myBranch": None},
        {
            **fixture("prices"),
            "myBranch": {**fixture("prices")["myBranch"], "status": "stale"},
        },
    ],
    ids=["no prices yet", "no My Branch", "My Branch not current"],
)
def test_without_current_prices_the_view_has_the_rows_and_no_money(pricing) -> None:
    shown = view(ListState(fixture("list"), pricing), {MILK: "חלב"}, images_of({}))

    assert shown["branch"] is None
    assert shown["total"] is None
    assert shown["cheaper"] is None
    assert [item["total"] for item in shown["items"]] == [None] * 4
    assert by_id(shown)[MILK]["name"] == "חלב"
    # A product nobody named yet goes by its id.
    assert by_id(shown)[COFFEE]["name"] == COFFEE_PRODUCT


def test_my_branch_being_the_cheapest_shows_no_cheaper_chip() -> None:
    pricing = fixture("prices")
    pricing["basket"]["cheapest"] = None
    assert (
        view(ListState(fixture("list"), pricing), {}, images_of({}))["cheaper"] is None
    )

    pricing["basket"]["cheapest"] = {
        **fixture("prices")["basket"]["cheapest"],
        "saving": "0.00",
    }
    assert (
        view(ListState(fixture("list"), pricing), {}, images_of({}))["cheaper"] is None
    )


def test_a_list_gone_from_adifli_has_no_view() -> None:
    assert view(None, {}, images_of({})) is None


def test_the_view_carries_the_pictures_of_its_products() -> None:
    shown = view(
        ListState(fixture("list"), fixture("prices")),
        {},
        images_of({MILK_PRODUCT: PICTURE}),
    )

    assert by_id(shown)[MILK]["image"] == PICTURE
    assert by_id(shown)[CANDLES]["image"] is None


# ---- subscribing ----


async def test_a_view_follows_a_poll_that_changed_the_list_and_only_that(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await subscribed(client)

    await tick(hass, freezer)
    assert await nothing_more(client)

    changed = items()
    changed[0]["quantity"] = 3
    adifli_has(api, changed)
    await tick(hass, freezer)

    assert by_id((await client.receive_json())["event"]["view"])[MILK]["amount"] == 3


async def test_nothing_arrives_after_unsubscribing(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "adifli/list/subscribe", "entity_id": TODO})
    subscription = (await client.receive_json())["id"]
    assert (await client.receive_json())["event"]["view"]
    await client.send_json_auto_id(
        {"type": "unsubscribe_events", "subscription": subscription}
    )
    assert (await client.receive_json())["success"]

    adifli_has(api, items()[:1])
    await tick(hass, freezer)

    assert await nothing_more(client)
    assert not entry.runtime_data.card_ended


async def test_a_reload_ends_the_subscription_and_a_new_one_works(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await subscribed(client)

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert (await client.receive_json())["event"] == {"ended": True}
    assert (await subscribed(client))["name"] == "קניות לשבוע"


async def test_only_a_loaded_adifli_list_can_be_subscribed_to(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)

    for entity_id in ("sensor.qnyvt_lshbv_basket_at_my_branch", "todo.unknown"):
        await client.send_json_auto_id(
            {"type": "adifli/list/subscribe", "entity_id": entity_id}
        )
        answer = await client.receive_json()
        assert not answer["success"]
        assert answer["error"]["translation_key"] == "not_a_list"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    answer = await ask(client, "adifli/list/subscribe")
    assert answer["error"]["translation_key"] == "cannot_connect"


async def test_a_user_who_may_only_look_sees_the_list_and_changes_nothing(
    hass: HomeAssistant, api, entry, hass_ws_client, hass_read_only_access_token
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass, hass_read_only_access_token)

    assert (await subscribed(client))["name"] == "קניות לשבוע"
    for command, data in (
        ("adifli/search", {"text": "קוטג"}),
        ("adifli/add", {"product_id": COTTAGE}),
        ("adifli/amount", {"item_id": MILK, "amount": 3}),
        ("adifli/alert", {"item_id": MILK, "on": True}),
    ):
        answer = await ask(client, command, **data)
        assert answer["error"]["code"] == "unauthorized", command
    assert not writes(api)
    assert not searches(api)


# ---- searching ----


async def test_a_search_gives_what_my_branch_sells_and_marks_what_is_on_the_list(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    api.post(
        RESOLVE_URL,
        json=found(
            suggestion(
                COTTAGE, "קוטג' 5%", brand="תנובה", size="250 גרם", imageUrl=PICTURE
            ),
            suggestion(MILK_PRODUCT, "חלב 3% 1 ליטר", imageUrl="http://not.safe/x.jpg"),
            suggestion(CUCUMBERS, "מלפפונים"),
        ),
    )

    answer = await ask(client, "adifli/search", text="  קוטג  ")

    assert searches(api) == [{"text": "קוטג", "branchId": "osher-ad-segula"}]
    assert answer["result"]["products"] == [
        {
            "id": COTTAGE,
            "name": "קוטג' 5%",
            "brand": "תנובה",
            "size": "250 גרם",
            "image": PICTURE,
            "by_weight": False,
            "on_list": False,
        },
        {
            "id": MILK_PRODUCT,
            "name": "חלב 3% 1 ליטר",
            "brand": None,
            "size": None,
            # Only an https link is a picture.
            "image": None,
            "by_weight": False,
            "on_list": True,
        },
        {
            "id": CUCUMBERS,
            "name": "מלפפונים",
            "brand": None,
            "size": None,
            "image": None,
            "by_weight": True,
            "on_list": False,
        },
    ]


@pytest.mark.parametrize("text", ["קו", " א ", "x" * 121])
async def test_words_too_short_or_too_long_are_not_searched(
    hass: HomeAssistant, api, entry, hass_ws_client, text
) -> None:
    await setup(hass, entry)

    answer = await ask(await hass_ws_client(hass), "adifli/search", text=text)

    assert answer["error"]["translation_key"] == "search_length"
    assert not searches(api)


async def test_the_searches_of_a_minute_have_a_limit(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    api.post(RESOLVE_URL, json=found())

    for _ in range(SEARCHES_A_MINUTE):
        assert (await ask(client, "adifli/search", text="קוטג"))["success"]
    answer = await ask(client, "adifli/search", text="קוטג")

    assert answer["error"]["translation_key"] == "slow_down"
    assert len(searches(api)) == SEARCHES_A_MINUTE

    freezer.tick(timedelta(seconds=61))
    assert (await ask(client, "adifli/search", text="קוטג"))["success"]


@pytest.mark.parametrize(
    ("status", "key"), [(503, "cannot_connect"), (429, "cannot_connect")]
)
async def test_a_search_adifli_does_not_answer_says_why(
    hass: HomeAssistant, api, entry, hass_ws_client, status, key
) -> None:
    await setup(hass, entry)
    api.post(RESOLVE_URL, status=status)

    answer = await ask(await hass_ws_client(hass), "adifli/search", text="קוטג")

    assert answer["error"]["translation_key"] == key
    assert answer["error"]["translation_domain"] == DOMAIN


async def test_a_search_on_an_ended_connection_asks_to_reconnect(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    api.post(RESOLVE_URL, status=401)

    answer = await ask(await hass_ws_client(hass), "adifli/search", text="קוטג")

    assert answer["error"]["translation_key"] == "connection_ended"
    assert [
        flow["context"]["source"]
        for flow in entry.async_get_active_flows(hass, {SOURCE_REAUTH})
    ] == [SOURCE_REAUTH]


# ---- adding ----


async def searched(client, api, *products: dict) -> None:
    api.post(RESOLVE_URL, json=found(*products))
    assert (await ask(client, "adifli/search", text="קוטג"))["success"]


async def test_a_tapped_product_is_added_once_named_and_pictured_at_once(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await subscribed(client)
    await searched(client, api, suggestion(COTTAGE, "קוטג' 5%", imageUrl=PICTURE))
    new = {**items()[0], "id": NEW_ITEM, "exactProductId": COTTAGE, "quantity": 1}
    api.post(ITEMS_URL, json=new)
    # Read once before the add, then with the new item.
    api.clear_requests()
    api.post(ITEMS_URL, json=new)
    reads = iter([items(), [*items(), new], [*items(), new]])

    async def the_list(method, url, data):
        return AiohttpClientMockResponse(
            method, url, json={**fixture("list"), "items": next(reads)}
        )

    api.get(LIST_URL, side_effect=the_list)
    # Adifli prices every item of the list; this one it cannot name yet.
    pricing = fixture("prices")
    pricing["items"].append(
        {
            "itemId": NEW_ITEM,
            "nameHe": None,
            "myBranch": None,
            "unpricedReason": "not_at_my_branch",
            "cheaperNearby": None,
        }
    )
    api.get(PRICES_URL, json=pricing)

    await client.send_json_auto_id(
        {"type": "adifli/add", "entity_id": TODO, "product_id": COTTAGE}
    )
    # The view of the list read again, and the answer.
    messages = [await client.receive_json() for _ in range(2)]

    assert [m["success"] for m in messages if m["type"] == "result"] == [True]
    assert writes(api) == [
        ("POST", ITEMS_URL, {"exactProductId": COTTAGE, "quantity": 1})
    ]
    shown = next(m["event"]["view"] for m in messages if m["type"] == "event")
    # The search's name and picture, at once.
    assert by_id(shown)[NEW_ITEM]["name"] == "קוטג' 5%"
    assert by_id(shown)[NEW_ITEM]["image"] == PICTURE


async def test_a_product_by_weight_is_added_as_one_kilo(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await searched(client, api, suggestion(CUCUMBERS, "מלפפונים"))
    api.post(
        ITEMS_URL,
        json={**items()[1], "id": NEW_ITEM, "exactProductId": CUCUMBERS},
    )

    assert (await ask(client, "adifli/add", product_id=CUCUMBERS))["success"]

    assert writes(api) == [
        ("POST", ITEMS_URL, {"exactProductId": CUCUMBERS, "estimatedWeightKg": "1"})
    ]


async def test_a_product_already_to_buy_is_not_added_again(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await searched(client, api, suggestion(MILK_PRODUCT, "חלב 3% 1 ליטר"))

    assert (await ask(client, "adifli/add", product_id=MILK_PRODUCT))["success"]

    assert not writes(api)


async def test_a_product_bought_before_is_unticked_not_added(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await searched(client, api, suggestion(COFFEE_PRODUCT, "קפה נמס 200 גרם"))
    bought = items()
    bought[3]["done"] = True
    api.clear_requests()
    api.get(LIST_URL, json={**fixture("list"), "items": bought})
    api.get(PRICES_URL, json=fixture("prices"))
    api.patch(f"{ITEMS_URL}/{COFFEE}", json=items()[3])

    assert (await ask(client, "adifli/add", product_id=COFFEE_PRODUCT))["success"]

    assert writes(api) == [("PATCH", f"{ITEMS_URL}/{COFFEE}", {"done": False})]


async def test_a_product_no_search_found_is_refused_without_a_request(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)

    answer = await ask(await hass_ws_client(hass), "adifli/add", product_id=COTTAGE)

    assert answer["error"]["translation_key"] == "refused"
    assert not writes(api)


async def test_an_add_adifli_refuses_says_so_and_reads_the_list_again(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await searched(client, api, suggestion(COTTAGE, "קוטג' 5%", imageUrl=PICTURE))
    api.post(ITEMS_URL, status=409)
    reads = len([call for call in api.mock_calls if str(call[1]) == LIST_URL])

    answer = await ask(client, "adifli/add", product_id=COTTAGE)

    assert answer["error"]["translation_key"] == "refused"
    # Once before the add, once after it failed.
    assert len([c for c in api.mock_calls if str(c[1]) == LIST_URL]) == reads + 2
    assert entry.runtime_data.images.of(COTTAGE) is None


# ---- amounts ----


async def test_an_amount_is_a_quantity_or_a_weight_by_the_item(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    api.patch(f"{ITEMS_URL}/{MILK}", json=items()[0])
    api.patch(f"{ITEMS_URL}/{TOMATOES}", json=items()[1])
    api.patch(f"{ITEMS_URL}/{CANDLES}", json=items()[2])

    assert (await ask(client, "adifli/amount", item_id=MILK, amount=3))["success"]
    assert (await ask(client, "adifli/amount", item_id=TOMATOES, amount=0.5))["success"]
    assert (await ask(client, "adifli/amount", item_id=TOMATOES, amount=2))["success"]
    assert (await ask(client, "adifli/amount", item_id=CANDLES, amount=4))["success"]

    assert writes(api) == [
        ("PATCH", f"{ITEMS_URL}/{MILK}", {"quantity": 3}),
        ("PATCH", f"{ITEMS_URL}/{TOMATOES}", {"estimatedWeightKg": "0.5"}),
        ("PATCH", f"{ITEMS_URL}/{TOMATOES}", {"estimatedWeightKg": "2"}),
        ("PATCH", f"{ITEMS_URL}/{CANDLES}", {"quantity": 4}),
    ]


@pytest.mark.parametrize(
    ("item_id", "amount"),
    [
        (MILK, 0),
        (MILK, 100),
        (MILK, 1.5),
        (MILK, "nan"),
        (MILK, "inf"),
        (TOMATOES, 0),
        (TOMATOES, 100),
        (TOMATOES, -1),
        (TOMATOES, "nan"),
        (TOMATOES, "-inf"),
    ],
)
async def test_an_amount_out_of_range_is_refused_without_a_request(
    hass: HomeAssistant, api, entry, hass_ws_client, item_id, amount
) -> None:
    await setup(hass, entry)

    answer = await ask(
        await hass_ws_client(hass), "adifli/amount", item_id=item_id, amount=amount
    )

    assert answer["error"]["translation_key"] == "refused"
    assert not writes(api)


async def test_an_amount_for_an_item_that_is_gone_says_so(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)

    answer = await ask(client, "adifli/amount", item_id=NEW_ITEM, amount=2)
    assert answer["error"]["translation_key"] == "item_gone"
    assert not writes(api)

    # Removed in the app since the last poll.
    api.patch(f"{ITEMS_URL}/{MILK}", status=404)
    answer = await ask(client, "adifli/amount", item_id=MILK, amount=2)
    assert answer["error"]["translation_key"] == "item_gone"


# ---- pictures ----


def barcode_search(api, answers: dict[str, dict | int]) -> None:
    """Answer a search for a barcode with its product, or with a status."""

    async def answer(method, url, data):
        result = answers.get(data["text"], found())
        if isinstance(result, int):
            return AiohttpClientMockResponse(method, url, status=result)
        return AiohttpClientMockResponse(method, url, json=result)

    api.post(RESOLVE_URL, side_effect=answer)


async def looked(hass: HomeAssistant) -> None:
    """Let a round of picture searches run to its end."""
    with patch.object(images, "APART", 0):
        await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.pictures
async def test_products_on_the_list_get_their_pictures_by_barcode_once(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer
) -> None:
    barcode_search(
        api,
        {
            "7290000000008": found(
                suggestion(
                    "gtin:7290000000009:each", "אחר", imageUrl=PICTURE + "?other"
                ),
                suggestion(MILK_PRODUCT, "חלב 3% 1 ליטר", imageUrl=PICTURE),
            ),
            "2000000000015": found(suggestion(TOMATOES_PRODUCT, "עגבניות")),
            "7290000000053": found(
                suggestion(COFFEE_PRODUCT, "קפה", imageUrl="http://not.safe/x.jpg")
            ),
        },
    )
    with patch.object(images, "APART", 0):
        await setup(hass, entry)
        await looked(hass)

    # All the catalog, not My Branch: the coffee is not sold there.
    assert sorted(searches(api), key=lambda body: body["text"]) == [
        {"text": "2000000000015"},
        {"text": "7290000000008"},
        {"text": "7290000000053"},
    ]
    shown = by_id(await subscribed(await hass_ws_client(hass)))
    assert shown[MILK]["image"] == PICTURE
    assert shown[TOMATOES]["image"] is None
    assert shown[COFFEE]["image"] is None

    # Found or not, none is asked about again with the next polls.
    with patch.object(images, "APART", 0):
        await tick(hass, freezer)
        await looked(hass)
        await tick(hass, freezer, days=29)
        await looked(hass)
    assert len(searches(api)) == 3

    # After 30 days the ones without a picture are.
    with patch.object(images, "APART", 0):
        await tick(hass, freezer, days=2)
        await looked(hass)
    assert sorted(body["text"] for body in searches(api)[3:]) == [
        "2000000000015",
        "7290000000053",
    ]


@pytest.mark.pictures
async def test_a_new_picture_reaches_a_card_that_is_open(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    release = asyncio.Event()

    async def slow(method, url, data):
        await release.wait()
        return AiohttpClientMockResponse(
            method,
            url,
            json=found(suggestion(MILK_PRODUCT, "חלב", imageUrl=PICTURE))
            if data["text"] == "7290000000008"
            else found(),
        )

    api.post(RESOLVE_URL, side_effect=slow)
    with patch.object(images, "APART", 0):
        # The poll does not wait for the search: setup ends while it hangs.
        await setup(hass, entry)
        client = await hass_ws_client(hass)
        assert by_id(await subscribed(client))[MILK]["image"] is None

        release.set()
        await looked(hass)

    assert (
        by_id((await client.receive_json())["event"]["view"])[MILK]["image"] == PICTURE
    )


@pytest.mark.pictures
async def test_a_search_that_fails_ends_the_round_and_waits_a_day(
    hass: HomeAssistant, api, entry, freezer
) -> None:
    barcode_search(api, {"2000000000015": 503})
    with patch.object(images, "APART", 0):
        await setup(hass, entry)
        await looked(hass)

        # Sorted by id, the tomatoes are first: the round stopped there.
        assert [body["text"] for body in searches(api)] == ["2000000000015"]
        assert entry.runtime_data.last_update_success

        # The next poll goes on with the others, not with the one that failed.
        await tick(hass, freezer)
        await looked(hass)
        assert [body["text"] for body in searches(api)[1:]] == [
            "7290000000008",
            "7290000000053",
        ]

        await tick(hass, freezer, hours=25)
        await looked(hass)
    assert [body["text"] for body in searches(api)[3:]] == ["2000000000015"]


@pytest.mark.pictures
async def test_pictures_survive_a_restart_and_a_news_save_and_leave_with_the_product(
    hass: HomeAssistant, api, entry, hass_storage, freezer
) -> None:
    barcode_search(
        api, {"7290000000008": found(suggestion(MILK_PRODUCT, "חלב", imageUrl=PICTURE))}
    )
    with patch.object(images, "APART", 0):
        await setup(hass, entry)
        await looked(hass)
        await entry.runtime_data.news._save()
        asked = len(searches(api))

        assert await hass.config_entries.async_reload(entry.entry_id)
        await looked(hass)

        assert entry.runtime_data.images.of(MILK_PRODUCT) == PICTURE
        assert len(searches(api)) == asked

        # A list that answers 404 keeps its pictures.
        api.clear_requests()
        api.get(LIST_URL, status=404)
        await tick(hass, freezer)
        await looked(hass)
        assert entry.runtime_data.images.of(MILK_PRODUCT) == PICTURE

        # The milk is off the list: its picture goes.
        adifli_has(api, items()[1:])
        barcode_search(api, {})
        await tick(hass, freezer)
        await looked(hass)
    assert entry.runtime_data.images.of(MILK_PRODUCT) is None
    assert MILK_PRODUCT not in hass_storage[f"{DOMAIN}.{entry.entry_id}.images"]["data"]

    api.post("https://api.adifli.co.il/v1/auth/logout", status=204)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert f"{DOMAIN}.{entry.entry_id}.images" not in hass_storage


@pytest.mark.pictures
async def test_a_product_without_a_barcode_is_never_searched(
    hass: HomeAssistant, api, entry
) -> None:
    listed = items()[:1]
    listed[0]["exactProductId"] = "chain:osher-ad:4411:each"
    adifli_has(api, listed)
    barcode_search(api, {})

    with patch.object(images, "APART", 0):
        await setup(hass, entry)
        await looked(hass)

    assert not searches(api)


async def test_setup_without_the_card_in_use_still_loads(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})


async def test_after_ended_the_old_subscription_says_nothing_more(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await subscribed(client)
    old = entry.runtime_data

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await client.receive_json())["event"] == {"ended": True}

    # The old coordinator has no card listening, and Home Assistant holds no
    # subscription to end twice.
    assert not old.card_ended
    old.async_update_listeners()
    assert await nothing_more(client)
    await client.send_json_auto_id({"type": "unsubscribe_events", "subscription": 1})
    assert not (await client.receive_json())["success"]


async def test_a_product_that_was_bought_is_not_marked_as_on_the_list(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    bought = items()
    bought[0]["done"] = True
    adifli_has(api, bought)
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    api.post(RESOLVE_URL, json=found(suggestion(MILK_PRODUCT, "חלב 3% 1 ליטר")))

    answer = await ask(client, "adifli/search", text="חלב")

    # A tap on it unticks it.
    assert answer["result"]["products"][0]["on_list"] is False


async def test_only_the_last_200_products_found_are_remembered(
    hass: HomeAssistant, api, entry
) -> None:
    await setup(hass, entry)
    coordinator = entry.runtime_data

    for page in range(21):
        api.clear_requests()
        api.post(
            RESOLVE_URL,
            json=found(
                *(
                    suggestion(f"gtin:{page:03d}{number:03d}:each", "מוצר")
                    for number in range(10)
                )
            ),
        )
        await coordinator.search(LIST_ID, "מוצר")

    assert len(coordinator.found) == 200
    assert "gtin:000000:each" not in coordinator.found
    assert "gtin:020009:each" in coordinator.found


@pytest.mark.pictures
async def test_one_round_of_picture_searches_at_a_time(
    hass: HomeAssistant, api, entry, freezer
) -> None:
    release = asyncio.Event()

    async def slow(method, url, data):
        await release.wait()
        return AiohttpClientMockResponse(method, url, json=found())

    api.post(RESOLVE_URL, side_effect=slow)
    with patch.object(images, "APART", 0):
        await setup(hass, entry)
        # Two polls while the first search still hangs.
        await tick(hass, freezer)
        await tick(hass, freezer)
        assert len(searches(api)) == 1

        release.set()
        await looked(hass)
    assert len(searches(api)) == 3


@pytest.mark.pictures
async def test_a_poll_just_after_an_add_does_not_take_the_new_picture(
    hass: HomeAssistant, api, entry, freezer
) -> None:
    barcode_search(api, {})
    with patch.object(images, "APART", 0):
        await setup(hass, entry)
        await looked(hass)
        pictures = entry.runtime_data.images

        # Kept by an add; a poll that read the list before it ends now.
        await pictures.keep(COTTAGE, PICTURE)
        await tick(hass, freezer)
        assert pictures.of(COTTAGE) == PICTURE

        # Still not on the list a while later: it goes.
        await tick(hass, freezer)
        assert pictures.of(COTTAGE) is None


async def test_a_product_picked_for_a_free_text_item_takes_its_place(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    free = {
        **items()[2],
        "id": NEW_ITEM,
        "householdProductName": "קוטג",
        "quantity": 3,
        "notes": "של תנובה",
        "done": False,
    }
    adifli_has(api, [items()[0], free, items()[1]])
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await searched(client, api, suggestion(COTTAGE, "קוטג' 5%", imageUrl=PICTURE))
    created = "c3000000-0000-4000-8000-00000000000a"
    api.post(ITEMS_URL, json={**free, "id": created, "exactProductId": COTTAGE})
    api.delete(f"{ITEMS_URL}/{NEW_ITEM}", status=204)
    api.put(f"{ITEMS_URL}/order", json=fixture("list"))

    answer = await ask(client, "adifli/add", product_id=COTTAGE, replaces=NEW_ITEM)

    assert answer["success"]
    assert writes(api) == [
        (
            "POST",
            ITEMS_URL,
            {"exactProductId": COTTAGE, "quantity": 3, "notes": "של תנובה"},
        ),
        ("DELETE", f"{ITEMS_URL}/{NEW_ITEM}", None),
        ("PUT", f"{ITEMS_URL}/order", {"itemIds": [MILK, created, TOMATOES]}),
    ]
    assert entry.runtime_data.images.of(COTTAGE) == PICTURE


async def test_a_pick_for_an_item_bought_or_gone_meanwhile_changes_nothing(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await searched(client, api, suggestion(COTTAGE, "קוטג' 5%", imageUrl=PICTURE))

    # The candles are ticked; the other id is on no list.
    for item_id in (CANDLES, NEW_ITEM):
        answer = await ask(client, "adifli/add", product_id=COTTAGE, replaces=item_id)
        assert answer["error"]["translation_key"] == "item_gone"

    assert not writes(api)
    assert entry.runtime_data.images.of(COTTAGE) is None


async def test_only_a_free_text_item_can_be_replaced_by_a_pick(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await searched(client, api, suggestion(COTTAGE, "קוטג' 5%", imageUrl=PICTURE))

    # The milk already has its product.
    answer = await ask(client, "adifli/add", product_id=COTTAGE, replaces=MILK)

    assert answer["error"]["translation_key"] == "refused"
    assert not writes(api)


async def test_a_picked_product_is_named_at_once(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    free = {**items()[2], "id": NEW_ITEM, "householdProductName": "קוטג", "done": False}
    adifli_has(api, [free])
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await searched(client, api, suggestion(COTTAGE, "קוטג' 5%"))
    created = "c3000000-0000-4000-8000-00000000000a"
    replaced = {
        **free,
        "id": created,
        "exactProductId": COTTAGE,
        "householdProductId": None,
        "householdProductName": None,
    }
    api.clear_requests()
    reads = iter([[free], [replaced], [replaced]])

    async def the_list(method, url, data):
        return AiohttpClientMockResponse(
            method, url, json={**fixture("list"), "items": next(reads)}
        )

    api.get(LIST_URL, side_effect=the_list)
    api.get(PRICES_URL, status=503)
    api.post(ITEMS_URL, json=replaced)
    api.delete(f"{ITEMS_URL}/{NEW_ITEM}", status=204)
    api.put(f"{ITEMS_URL}/order", json=fixture("list"))

    assert (await ask(client, "adifli/add", product_id=COTTAGE, replaces=NEW_ITEM))[
        "success"
    ]

    # No price read named it: the search's name stands in.
    assert by_id(await subscribed(client))[created]["name"] == "קוטג' 5%"


# ---- branches ----


def other_branch(name: str, prices: list[str | None]) -> dict:
    there = fixture("prices")["branches"][1]
    return {
        **there,
        "branch": {**there["branch"], "id": name, "branchName": name},
        "prices": prices,
    }


def branches_of(pricing: dict) -> list[tuple]:
    shown = view(ListState(fixture("list"), pricing), {}, images_of({}))
    return [
        (row["branch"], row["total"], row["priced"], row["of"])
        for row in shown["branches"]
    ]


def test_branches_are_my_branch_then_the_complete_cheapest_first_then_the_partial() -> (
    None
):
    pricing = fixture("prices")
    mine, rami = pricing["branches"]
    pricing["branches"] = [
        mine,
        other_branch("only milk", ["9.00", None, None, None]),
        other_branch("dear", ["14.00", "12.00", None, None]),
        rami,
        other_branch("neither", [None, None, None, "20.00"]),
    ]

    assert branches_of(pricing) == [
        ("פתח תקווה — סגולה", "24.85", 2, 2),
        ("בני ברק", "23.10", 2, 2),
        ("dear", "26.00", 2, 2),
        # Cheaper on paper, but it lacks the tomatoes.
        ("only milk", "9.00", 1, 2),
    ]


def test_at_most_8_branches_and_none_without_a_basket_at_my_branch() -> None:
    pricing = fixture("prices")
    mine = pricing["branches"][0]
    pricing["branches"] = [
        *(
            other_branch(f"b{n:02d}", [f"{20 - n}.00", "1.00", None, None])
            for n in range(12)
        ),
        mine,
    ]

    shown = branches_of(pricing)

    assert len(shown) == 8
    assert shown[0][0] == "פתח תקווה — סגולה"
    # The cheapest of the others is next.
    assert shown[1][:2] == ("b11", "10.00")

    pricing["basket"]["myBranch"] = None
    assert branches_of(pricing) == []


def test_branches_of_one_total_are_the_nearer_first_then_by_id() -> None:
    def at(name: str, meters: int, prices: list[str | None]) -> dict:
        there = other_branch(name, prices)
        return {**there, "branch": {**there["branch"], "distanceMeters": meters}}

    pricing = fixture("prices")
    mine = pricing["branches"][0]
    pricing["branches"] = [
        mine,
        at("far", 900, ["9.00", "1.00", None, None]),
        at("b", 300, ["9.00", "1.00", None, None]),
        at("a", 300, ["5.00", "5.00", None, None]),
        at("near", 100, ["9.50", "0.50", None, None]),
        at("nine", 5000, ["8.00", "1.00", None, None]),
    ]

    # As the server settles `cheapest`, so the chip and the second row agree.
    # And 9.00 is less than 10.00: totals are compared as money, not text.
    assert [row[:2] for row in branches_of(pricing)[1:]] == [
        ("nine", "9.00"),
        ("near", "10.00"),
        ("a", "10.00"),
        ("b", "10.00"),
        ("far", "10.00"),
    ]


# ---- remembered picks ----


def free_text(item_id: str, name: str, **fields) -> dict:
    return {
        **items()[2],
        "id": item_id,
        "householdProductName": name,
        "done": False,
        **fields,
    }


async def pick(hass, api, client, item: dict, product: dict) -> None:
    """Pick `product` for the free-text `item`, through the card's command."""
    await searched(client, api, product)
    api.post(ITEMS_URL, json={**item, "id": "c3000000-0000-4000-8000-0000000000aa"})
    api.delete(f"{ITEMS_URL}/{item['id']}", status=204)
    api.put(f"{ITEMS_URL}/order", json=fixture("list"))
    answer = await ask(
        client, "adifli/add", product_id=product["id"], replaces=item["id"]
    )
    assert answer["success"]


async def test_a_pick_is_remembered_for_the_next_item_of_the_same_words(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    adifli_has(api, [free_text(NEW_ITEM, "מלפפון ")])
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    await pick(
        hass,
        api,
        client,
        free_text(NEW_ITEM, "מלפפון "),
        suggestion(CUCUMBERS, "מלפפונים", imageUrl=PICTURE),
    )

    # Weeks later: the same words, with a final letter as it is written, a
    # ticked one, and other words.
    later, bought, other = (f"d4{number:011d}" for number in (1, 2, 3))
    adifli_has(
        api,
        [
            free_text(later, "מלפפון"),
            free_text(bought, "מלפפון", done=True),
            free_text(other, "מלפפון חמוץ"),
        ],
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    rows = by_id(await subscribed(client))

    assert rows[later]["remembered"] == {"id": CUCUMBERS, "name": "מלפפונים"}
    assert rows[bought]["remembered"] is None
    assert rows[other]["remembered"] is None

    # One tap: the remembered product, by weight, with no search.
    api.post(ITEMS_URL, json={**free_text(later, "מלפפון"), "id": NEW_ITEM})
    api.delete(f"{ITEMS_URL}/{later}", status=204)
    api.put(f"{ITEMS_URL}/order", json=fixture("list"))
    assert (await ask(client, "adifli/add", product_id=CUCUMBERS, replaces=later))[
        "success"
    ]
    assert writes(api)[0] == (
        "POST",
        ITEMS_URL,
        {"exactProductId": CUCUMBERS, "estimatedWeightKg": "1"},
    )
    assert not searches(api)


async def test_a_remembered_product_already_to_buy_is_not_offered(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    await entry.runtime_data.habits.remember_pick(
        "חלב", suggestion(MILK_PRODUCT, "חלב 3% 1 ליטר")
    )
    adifli_has(api, [*items(), free_text(NEW_ITEM, "חלב")])
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    rows = by_id(await subscribed(await hass_ws_client(hass)))

    # The milk is on the list: a second one is not what "חלב" asks for.
    assert rows[NEW_ITEM]["remembered"] is None


@pytest.mark.parametrize(
    ("written", "asked"),
    [
        ("מלפפון", "מלפפונ"),
        ("שום", "שומ"),
        ("Tahini  Achva", " tahini achva"),
        ("לחם\tאחיד", "לחם אחיד"),
    ],
    ids=["final nun", "final mem", "case and spaces", "a tab"],
)
async def test_words_are_the_same_whatever_their_final_letters_case_and_spaces(
    hass: HomeAssistant, api, entry, written: str, asked: str
) -> None:
    await setup(hass, entry)
    habits = entry.runtime_data.habits

    await habits.remember_pick(written, suggestion(CUCUMBERS, "מלפפונים"))

    assert habits.pick_for(asked)["id"] == CUCUMBERS
    assert habits.pick_for(asked + " חמוץ") is None


async def test_a_pick_keeps_the_picture_and_no_words_keep_nothing(
    hass: HomeAssistant, api, entry, hass_storage
) -> None:
    await setup(hass, entry)
    habits = entry.runtime_data.habits

    await habits.remember_pick("  ", suggestion(COTTAGE, "קוטג' 5%"))
    await habits.remember_pick(
        "קוטג'", suggestion(COTTAGE, "קוטג' 5%", imageUrl=PICTURE)
    )

    picks = hass_storage[f"{DOMAIN}.{entry.entry_id}.habits"]["data"]["picks"]
    assert list(picks) == ["קוטג'"]
    assert habits.pick_for("קוטג'")["imageUrl"] == PICTURE
    assert habits.product(COTTAGE)["nameHe"] == "קוטג' 5%"
    assert habits.pick_for("") is None
    assert habits.pick_for(None) is None
    assert habits.product("gtin:0:each") is None


async def test_words_picked_again_are_the_newest_so_they_are_kept_longest(
    hass: HomeAssistant, api, entry
) -> None:
    await setup(hass, entry)
    habits = entry.runtime_data.habits
    await habits.remember_pick("חלב", suggestion(MILK_PRODUCT, "חלב 3%"))
    for number in range(299):
        await habits.remember_pick(
            f"מוצר {number}", suggestion(f"gtin:{number:08d}:each", "מוצר")
        )

    # Picked again, for another product: the newest, with the new product.
    await habits.remember_pick("חלב", suggestion(COTTAGE, "קוטג' 5%"))
    await habits.remember_pick("עוד", suggestion("gtin:99999999:each", "עוד"))

    assert habits.pick_for("חלב")["id"] == COTTAGE
    assert habits.pick_for("מוצר 0") is None
    assert habits.pick_for("מוצר 1") is not None


async def test_only_the_last_300_picks_are_kept_and_they_leave_with_the_entry(
    hass: HomeAssistant, api, entry, hass_storage
) -> None:
    await setup(hass, entry)
    habits = entry.runtime_data.habits
    for number in range(301):
        await habits.remember_pick(
            f"מוצר {number}", suggestion(f"gtin:{number:08d}:each", "מוצר")
        )

    key = f"{DOMAIN}.{entry.entry_id}.habits"
    assert hass_storage[key]["version"] == 1
    assert len(hass_storage[key]["data"]["picks"]) == 300
    assert habits.pick_for("מוצר 0") is None
    assert habits.pick_for("מוצר 300")["id"] == "gtin:00000300:each"
    # The other stores' saves leave it alone.
    await entry.runtime_data.news._save()
    assert len(hass_storage[key]["data"]["picks"]) == 300

    api.post("https://api.adifli.co.il/v1/auth/logout", status=204)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert key not in hass_storage


# ---- regulars ----


def bought(hass_storage, entry) -> dict:
    return hass_storage[f"{DOMAIN}.{entry.entry_id}.habits"]["data"]["bought"]


def with_done(*done: str, without: tuple[str, ...] = ()) -> list[dict]:
    """The fixture's items, these ticked and those not on the list."""
    return [
        {**item, "done": item["done"] or item["id"] in done}
        for item in items()
        if item["id"] not in without
    ]


async def test_an_item_ticked_between_two_polls_is_a_regular_once_it_is_off_the_list(
    hass: HomeAssistant, api, entry, hass_ws_client, hass_storage, freezer
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    assert (await subscribed(client))["regulars"] == []

    adifli_has(api, with_done(MILK))
    await tick(hass, freezer)

    counted = bought(hass_storage, entry)
    assert list(counted) == [MILK_PRODUCT]
    assert counted[MILK_PRODUCT]["count"] == 1
    assert counted[MILK_PRODUCT]["product"] == {
        "id": MILK_PRODUCT,
        "nameHe": "חלב 3% 1 ליטר",
        "brand": None,
        "size": None,
        "imageUrl": None,
        "pricingUnit": "each",
    }
    # Just bought and still on the list: not offered.
    assert (await client.receive_json())["event"]["view"]["regulars"] == []

    # The bought items are cleared: now it is.
    adifli_has(api, with_done(without=(MILK, CANDLES)))
    await tick(hass, freezer)
    # (A new connection: the test's clock jumps past the old one's heartbeat.)
    assert (await subscribed(await hass_ws_client(hass)))["regulars"] == [
        {"id": MILK_PRODUCT, "name": "חלב 3% 1 ליטר"}
    ]
    # The candles were ticked when first seen: nobody saw them bought.
    assert list(bought(hass_storage, entry)) == [MILK_PRODUCT]


async def test_a_key_counts_once_a_day_and_again_the_next_day(
    hass: HomeAssistant, api, entry, hass_storage, freezer
) -> None:
    await setup(hass, entry)
    for done in ((MILK,), (), (MILK,)):
        # Ticked, a mis-tap undone, ticked again.
        adifli_has(api, with_done(*done))
        await tick(hass, freezer)
    assert bought(hass_storage, entry)[MILK_PRODUCT]["count"] == 1

    adifli_has(api, with_done())
    await tick(hass, freezer)
    adifli_has(api, with_done(MILK))
    await tick(hass, freezer, days=1)

    assert bought(hass_storage, entry)[MILK_PRODUCT]["count"] == 2


async def test_words_are_counted_by_their_plain_form_and_offered_as_last_written(
    hass: HomeAssistant, api, entry, hass_ws_client, hass_storage, freezer
) -> None:
    adifli_has(api, [free_text(NEW_ITEM, "מלפפון")])
    await setup(hass, entry)
    adifli_has(api, [free_text(NEW_ITEM, "מלפפון", done=True)])
    await tick(hass, freezer)
    later = "d4000000-0000-4000-8000-000000000001"
    adifli_has(api, [free_text(later, "Tahini")])
    await tick(hass, freezer)
    adifli_has(api, [free_text(later, "Tahini", done=True)])
    await tick(hass, freezer)

    assert list(bought(hass_storage, entry)) == ["text:מלפפונ", "text:tahini"]
    adifli_has(api, [])
    await tick(hass, freezer)
    shown = await subscribed(await hass_ws_client(hass))
    # The same count: the later one first.
    assert shown["regulars"] == [
        {"id": None, "name": "Tahini"},
        {"id": None, "name": "מלפפון"},
    ]


async def test_the_first_poll_after_a_failed_one_only_sets_the_baseline(
    hass: HomeAssistant, api, entry, hass_storage, freezer
) -> None:
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, status=500)
    api.get(PRICES_URL, json=fixture("prices"))
    await tick(hass, freezer)
    # Ticked while Adifli could not be read: when, and by which poll, is
    # not known.
    adifli_has(api, with_done(MILK))
    await tick(hass, freezer)
    assert f"{DOMAIN}.{entry.entry_id}.habits" not in hass_storage

    adifli_has(api, with_done(MILK, TOMATOES))
    await tick(hass, freezer)
    assert list(bought(hass_storage, entry)) == [TOMATOES_PRODUCT]
    assert (
        bought(hass_storage, entry)[TOMATOES_PRODUCT]["product"]["pricingUnit"] == "kg"
    )


async def test_a_product_no_price_read_named_is_not_counted_and_a_picture_is_kept(
    hass: HomeAssistant, api, entry, hass_storage, freezer
) -> None:
    api.clear_requests()
    api.get(LIST_URL, json=fixture("list"))
    api.get(PRICES_URL, status=503)
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, json={**fixture("list"), "items": with_done(MILK)})
    api.get(PRICES_URL, status=503)
    await tick(hass, freezer)
    # Its id would stand in for the name on a chip.
    assert f"{DOMAIN}.{entry.entry_id}.habits" not in hass_storage

    adifli_has(api, with_done(MILK))
    await tick(hass, freezer, minutes=20)
    with patch.object(entry.runtime_data.images, "of", return_value=PICTURE):
        adifli_has(api, with_done(MILK, TOMATOES))
        await tick(hass, freezer)
    assert (
        bought(hass_storage, entry)[TOMATOES_PRODUCT]["product"]["imageUrl"] == PICTURE
    )


async def test_a_list_back_from_404_and_an_item_that_arrives_ticked_do_not_count(
    hass: HomeAssistant, api, entry, hass_storage, freezer
) -> None:
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, status=404)
    api.get(PRICES_URL, status=404)
    await tick(hass, freezer)
    # Back, with the milk ticked meanwhile: only a baseline.
    adifli_has(api, with_done(MILK))
    await tick(hass, freezer)
    assert f"{DOMAIN}.{entry.entry_id}.habits" not in hass_storage

    # Added and ticked on the phone between two polls, and an item of no
    # words: nobody saw the first unticked, and the second has no key.
    arrived = free_text("d4000000-0000-4000-8000-000000000001", "סבון", done=True)
    blank = free_text("d4000000-0000-4000-8000-000000000002", "  ")
    adifli_has(api, [*with_done(MILK), arrived, blank])
    await tick(hass, freezer)
    adifli_has(api, [*with_done(MILK, TOMATOES), arrived, {**blank, "done": True}])
    await tick(hass, freezer)

    assert list(bought(hass_storage, entry)) == [TOMATOES_PRODUCT]


async def test_the_day_is_home_assistants_local_day(
    hass: HomeAssistant, api, entry, hass_storage, freezer
) -> None:
    await hass.config.async_set_time_zone("Asia/Jerusalem")
    # 23:28 in Israel.
    freezer.move_to("2026-12-09 21:28:00+00:00")
    await setup(hass, entry)
    adifli_has(api, with_done(MILK))
    await tick(hass, freezer)
    adifli_has(api, with_done())
    await tick(hass, freezer)
    # 00:10 the next day there; the same day in UTC.
    adifli_has(api, with_done(MILK))
    await tick(hass, freezer, minutes=40)

    counted = bought(hass_storage, entry)[MILK_PRODUCT]
    assert (counted["count"], counted["day"]) == (2, "2026-12-10")


async def test_a_product_counted_before_keeps_its_name_and_picture(
    hass: HomeAssistant, api, entry, hass_storage, freezer
) -> None:
    hass_storage[f"{DOMAIN}.{entry.entry_id}.habits"] = {
        "version": 1,
        "data": {
            "picks": {},
            "bought": {
                MILK_PRODUCT: {
                    "count": 2,
                    "day": "2026-12-01",
                    "at": "2026-12-01T10:00:00+00:00",
                    "product": suggestion(MILK_PRODUCT, "חלב ישן", imageUrl=PICTURE),
                }
            },
        },
    }
    # No price read names it this time, and its picture is not known.
    api.clear_requests()
    api.get(LIST_URL, json=fixture("list"))
    api.get(PRICES_URL, status=503)
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, json={**fixture("list"), "items": with_done(MILK)})
    api.get(PRICES_URL, status=503)
    await tick(hass, freezer)

    counted = bought(hass_storage, entry)[MILK_PRODUCT]
    assert counted["count"] == 3
    assert counted["product"]["nameHe"] == "חלב ישן"
    assert counted["product"]["imageUrl"] == PICTURE


async def test_words_whose_picked_product_is_on_the_list_are_not_offered(
    hass: HomeAssistant, api, entry, hass_ws_client, hass_storage
) -> None:
    hass_storage[f"{DOMAIN}.{entry.entry_id}.habits"] = {
        "version": 1,
        "data": {
            "picks": {
                "חלב": {
                    "product": suggestion(MILK_PRODUCT, "חלב 3% 1 ליטר"),
                    "at": "2026-12-01T10:00:00+00:00",
                }
            },
            "bought": {"text:חלב": {**regular(0, 9), "name": "חלב"}},
        },
    }
    await setup(hass, entry)
    # The milk picked for "חלב" is on the list.
    assert (await subscribed(await hass_ws_client(hass)))["regulars"] == []

    adifli_has(api, with_done(without=(MILK,)))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await subscribed(await hass_ws_client(hass)))["regulars"] == [
        {"id": None, "name": "חלב"}
    ]


def regular(number: int, count: int) -> dict:
    return {
        "count": count,
        "day": "2026-12-01",
        "at": f"2026-12-01T10:{number:02d}:00+00:00",
        "name": f"מוצר {number}",
    }


async def test_the_regulars_are_the_8_bought_most_and_of_equals_the_latest(
    hass: HomeAssistant, api, entry, hass_ws_client, hass_storage
) -> None:
    counts = [1, 5, 1, 3, 1, 1, 9, 1, 1, 2]
    hass_storage[f"{DOMAIN}.{entry.entry_id}.habits"] = {
        "version": 1,
        "data": {
            "picks": {},
            "bought": {
                f"text:מוצר {number}": regular(number, count)
                for number, count in enumerate(counts)
            },
        },
    }
    adifli_has(api, [free_text(NEW_ITEM, "מוצר 1")])
    await setup(hass, entry)

    shown = await subscribed(await hass_ws_client(hass))

    # Not 1: it is on the list. Then by count, and the ones bought once from
    # the latest back.
    assert [chip["name"] for chip in shown["regulars"]] == [
        f"מוצר {number}" for number in (6, 3, 9, 8, 7, 5, 4, 2)
    ]


async def test_a_regular_product_is_added_with_no_search_and_300_keys_are_kept(
    hass: HomeAssistant, api, entry, hass_ws_client, hass_storage, freezer
) -> None:
    kept = {
        # The least recently bought of all, until it is bought again.
        MILK_PRODUCT: {
            "count": 1,
            "day": "2026-11-01",
            "at": "2026-11-01T10:00:00+00:00",
            "product": suggestion(MILK_PRODUCT, "חלב 3% 1 ליטר"),
        },
        **{f"text:מוצר {number}": regular(number % 60, 1) for number in range(298)},
    }
    kept[CUCUMBERS] = {
        **regular(0, 4),
        "product": suggestion(CUCUMBERS, "מלפפונים", imageUrl=PICTURE),
    }
    del kept[CUCUMBERS]["name"]
    hass_storage[f"{DOMAIN}.{entry.entry_id}.habits"] = {
        "version": 1,
        "data": {"picks": {}, "bought": kept},
    }
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    assert (await subscribed(client))["regulars"][0] == {
        "id": CUCUMBERS,
        "name": "מלפפונים",
    }

    api.post(ITEMS_URL, json={**items()[1], "id": NEW_ITEM})
    assert (await ask(client, "adifli/add", product_id=CUCUMBERS))["success"]
    assert writes(api)[0] == (
        "POST",
        ITEMS_URL,
        {"exactProductId": CUCUMBERS, "estimatedWeightKg": "1"},
    )
    assert not searches(api)

    # The milk is bought again, then one more key: the least recently
    # bought leaves, and that is not the milk any more.
    adifli_has(api, with_done(MILK))
    await tick(hass, freezer)
    adifli_has(api, with_done(MILK, TOMATOES))
    await tick(hass, freezer)
    now = bought(hass_storage, entry)
    assert len(now) == 300
    assert "text:מוצר 0" not in now
    assert list(now)[-2:] == [MILK_PRODUCT, TOMATOES_PRODUCT]
    assert now[MILK_PRODUCT]["count"] == 2


def test_each_file_of_the_card_is_of_a_readable_length() -> None:
    # Above this, move work into Python or into another module
    # (docs/plan.md, v0.6.0); do not raise the number.
    assert len(CARD_FILES) == 2
    for file in CARD_FILES:
        assert len(file.read_text("utf-8").splitlines()) < 1600, file.name
