"""The to-do list and the price sensors, as Home Assistant shows them."""

from __future__ import annotations

from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_TOKEN, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.adifli.const import (
    API_URL,
    CONF_ACCOUNT_ID,
    CONF_HOUSEHOLD_ID,
    CONF_LIST_ID,
    CONF_LISTS,
    DOMAIN,
)

from .conftest import (
    ACCOUNT_ID,
    HOUSEHOLD_ID,
    LIST_ID,
    LIST_URL,
    PRICES_URL,
    TOKEN,
    fixture,
)

TODO = "todo.qnyvt_lshbv"
MY_BRANCH = "sensor.qnyvt_lshbv_basket_at_my_branch"
CHEAPEST = "sensor.qnyvt_lshbv_cheapest_nearby"
SAVING = "sensor.qnyvt_lshbv_possible_saving"
PROMOTIONS = "sensor.qnyvt_lshbv_items_on_promotion"


async def setup(hass: HomeAssistant, entry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, minutes: int = 1
) -> None:
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def todo_items(hass: HomeAssistant) -> list[dict]:
    response = await hass.services.async_call(
        "todo",
        "get_items",
        {"entity_id": TODO},
        blocking=True,
        return_response=True,
    )
    return response[TODO]["items"]


async def test_the_list_is_a_todo_list_named_as_in_adifli(
    hass: HomeAssistant, api, entry
) -> None:
    await setup(hass, entry)

    state = hass.states.get(TODO)
    items = await todo_items(hass)

    assert state.attributes["friendly_name"] == "קניות לשבוע"
    # Three still to buy; the candles are ticked.
    assert state.state == "3"
    assert [(item["summary"], item["status"]) for item in items] == [
        ("חלב 3% 1 ליטר", "needs_action"),
        ("עגבניות", "needs_action"),
        ("נרות שבת", "completed"),
        ("קפה נמס 200 גרם", "needs_action"),
    ]
    assert items[1]["description"] == "בשלות"
    assert all(call[3]["Authorization"] == f"Bearer {TOKEN}" for call in api.mock_calls)


ITEMS_URL = f"{LIST_URL}/items"
PRODUCTS_URL = f"{API_URL}/v1/households/{HOUSEHOLD_ID}/products"
MILK, TOMATOES, CANDLES, COFFEE = (
    f"a1000000-0000-4000-8000-00000000000{n}" for n in (1, 2, 3, 4)
)
CANDLES_PRODUCT = "b2000000-0000-4000-8000-000000000001"
NEW_PRODUCT = "b2000000-0000-4000-8000-000000000009"
NEW_ITEM = "a1000000-0000-4000-8000-000000000009"


def new_item(product_id: str, name: str, notes: str | None = None) -> dict:
    return {
        **fixture("list")["items"][2],
        "id": NEW_ITEM,
        "householdProductId": product_id,
        "householdProductName": name,
        "notes": notes,
        "done": False,
    }


def writes(api) -> list[tuple]:
    """The calls that change Adifli, as (method, url, body)."""
    return [
        (call[0], str(call[1]), call[2]) for call in api.mock_calls if call[0] != "GET"
    ]


async def test_an_item_added_in_home_assistant_becomes_a_free_text_item_in_adifli(
    hass: HomeAssistant, api, entry
) -> None:
    api.get(PRODUCTS_URL, json={"products": []})
    api.post(
        PRODUCTS_URL,
        status=201,
        json={**fixture("list")["items"][2], "id": NEW_PRODUCT, "name": "חלב"},
    )
    api.post(ITEMS_URL, status=201, json=new_item(NEW_PRODUCT, "חלב"))
    await setup(hass, entry)
    reads = api.call_count

    await hass.services.async_call(
        "todo", "add_item", {"entity_id": TODO, "item": " חלב "}, blocking=True
    )

    assert writes(api) == [
        ("POST", PRODUCTS_URL, {"name": "חלב"}),
        ("POST", ITEMS_URL, {"householdProductId": NEW_PRODUCT}),
    ]
    # The list is read again at once, not a minute later.
    assert ("GET", LIST_URL) in [
        (call[0], str(call[1])) for call in api.mock_calls[reads:]
    ]


async def test_an_added_item_reuses_the_households_product_of_that_name(
    hass: HomeAssistant, api, entry
) -> None:
    api.get(
        PRODUCTS_URL,
        json={
            "products": [
                {
                    "id": CANDLES_PRODUCT,
                    "name": "נרות שבת",
                    "createdAt": "2026-12-01T08:00:00.000Z",
                    "updatedAt": "2026-12-01T08:00:00.000Z",
                }
            ]
        },
    )
    api.post(ITEMS_URL, status=201, json=new_item(CANDLES_PRODUCT, "נרות שבת", "2"))
    await setup(hass, entry)

    await hass.services.async_call(
        "todo",
        "add_item",
        {"entity_id": TODO, "item": "נרות שבת", "description": "2"},
        blocking=True,
    )

    assert writes(api) == [
        ("POST", ITEMS_URL, {"householdProductId": CANDLES_PRODUCT, "notes": "2"})
    ]


async def test_ticking_and_unticking_an_item_ticks_it_in_adifli(
    hass: HomeAssistant, api, entry
) -> None:
    api.patch(f"{ITEMS_URL}/{MILK}", json=fixture("list")["items"][0])
    api.patch(f"{ITEMS_URL}/{CANDLES}", json=fixture("list")["items"][2])
    await setup(hass, entry)

    await hass.services.async_call(
        "todo",
        "update_item",
        {"entity_id": TODO, "item": MILK, "status": "completed"},
        blocking=True,
    )
    await hass.services.async_call(
        "todo",
        "update_item",
        {"entity_id": TODO, "item": "נרות שבת", "status": "needs_action"},
        blocking=True,
    )

    assert writes(api) == [
        ("PATCH", f"{ITEMS_URL}/{MILK}", {"done": True}),
        ("PATCH", f"{ITEMS_URL}/{CANDLES}", {"done": False}),
    ]


async def test_a_changed_description_changes_the_notes_and_an_emptied_one_clears_them(
    hass: HomeAssistant, api, entry
) -> None:
    api.patch(f"{ITEMS_URL}/{MILK}", json=fixture("list")["items"][0])
    api.patch(f"{ITEMS_URL}/{TOMATOES}", json=fixture("list")["items"][1])
    await setup(hass, entry)

    await hass.services.async_call(
        "todo",
        "update_item",
        {"entity_id": TODO, "item": MILK, "description": "דל לקטוז"},
        blocking=True,
    )
    await hass.services.async_call(
        "todo",
        "update_item",
        {"entity_id": TODO, "item": TOMATOES, "description": ""},
        blocking=True,
    )

    assert writes(api) == [
        ("PATCH", f"{ITEMS_URL}/{MILK}", {"notes": "דל לקטוז"}),
        ("PATCH", f"{ITEMS_URL}/{TOMATOES}", {"notes": None}),
    ]


async def test_a_renamed_item_is_replaced_in_its_place(
    hass: HomeAssistant, api, entry
) -> None:
    api.get(PRODUCTS_URL, json={"products": []})
    api.post(
        PRODUCTS_URL,
        status=201,
        json={**fixture("list")["items"][2], "id": NEW_PRODUCT, "name": "עגבניות שרי"},
    )
    api.post(ITEMS_URL, status=201, json=new_item(NEW_PRODUCT, "עגבניות שרי", "בשלות"))
    api.delete(f"{ITEMS_URL}/{TOMATOES}", status=204)
    api.put(f"{ITEMS_URL}/order", status=204)
    await setup(hass, entry)

    await hass.services.async_call(
        "todo",
        "update_item",
        {"entity_id": TODO, "item": TOMATOES, "rename": "עגבניות שרי"},
        blocking=True,
    )

    assert writes(api) == [
        ("POST", PRODUCTS_URL, {"name": "עגבניות שרי"}),
        ("POST", ITEMS_URL, {"householdProductId": NEW_PRODUCT, "notes": "בשלות"}),
        ("DELETE", f"{ITEMS_URL}/{TOMATOES}", None),
        ("PUT", f"{ITEMS_URL}/order", {"itemIds": [MILK, NEW_ITEM, CANDLES, COFFEE]}),
    ]


async def test_removing_items_removes_them_in_adifli_even_when_one_is_already_gone(
    hass: HomeAssistant, api, entry
) -> None:
    api.delete(f"{ITEMS_URL}/{MILK}", status=404)
    api.delete(f"{ITEMS_URL}/{COFFEE}", status=204)
    await setup(hass, entry)

    await hass.services.async_call(
        "todo",
        "remove_item",
        {"entity_id": TODO, "item": [MILK, COFFEE]},
        blocking=True,
    )

    assert writes(api) == [
        ("DELETE", f"{ITEMS_URL}/{MILK}", None),
        ("DELETE", f"{ITEMS_URL}/{COFFEE}", None),
    ]


async def test_moving_an_item_sends_the_whole_new_order(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    api.put(f"{ITEMS_URL}/order", status=204)
    await setup(hass, entry)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id(
        {
            "type": "todo/item/move",
            "entity_id": TODO,
            "uid": COFFEE,
            "previous_uid": MILK,
        }
    )
    assert (await client.receive_json())["success"]
    await client.send_json_auto_id(
        {"type": "todo/item/move", "entity_id": TODO, "uid": CANDLES}
    )
    assert (await client.receive_json())["success"]

    assert writes(api) == [
        ("PUT", f"{ITEMS_URL}/order", {"itemIds": [MILK, COFFEE, TOMATOES, CANDLES]}),
        ("PUT", f"{ITEMS_URL}/order", {"itemIds": [CANDLES, MILK, TOMATOES, COFFEE]}),
    ]


async def test_a_write_on_an_ended_connection_says_so_and_asks_to_reconnect(
    hass: HomeAssistant, api, entry
) -> None:
    api.patch(f"{ITEMS_URL}/{MILK}", status=401)
    await setup(hass, entry)

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(
            "todo",
            "update_item",
            {"entity_id": TODO, "item": MILK, "status": "completed"},
            blocking=True,
        )
    await hass.async_block_till_done()

    assert error.value.translation_key == "connection_ended"
    assert [
        flow["context"]["source"]
        for flow in entry.async_get_active_flows(hass, {"reauth"})
    ] == ["reauth"]


async def test_a_write_while_adifli_is_unreachable_says_the_list_was_not_changed(
    hass: HomeAssistant, api, entry
) -> None:
    api.get(PRODUCTS_URL, status=503)
    await setup(hass, entry)

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(
            "todo", "add_item", {"entity_id": TODO, "item": "חלב"}, blocking=True
        )

    assert error.value.translation_key == "cannot_connect"
    assert writes(api) == []
    assert hass.states.get(TODO).state == "3"


async def test_the_sensors_show_the_basket_at_my_branch_and_nearby(
    hass: HomeAssistant, api, entry
) -> None:
    await setup(hass, entry)

    my_branch = hass.states.get(MY_BRANCH)
    cheapest = hass.states.get(CHEAPEST)
    saving = hass.states.get(SAVING)
    promotions = hass.states.get(PROMOTIONS)

    assert my_branch.state == "24.85"
    assert my_branch.attributes["unit_of_measurement"] == "ILS"
    assert my_branch.attributes["chain_name"] == "אושר עד"
    assert my_branch.attributes["branch_name"] == "פתח תקווה — סגולה"
    assert my_branch.attributes["matched_item_count"] == 2
    assert my_branch.attributes["total_item_count"] == 3
    assert cheapest.state == "23.10"
    assert cheapest.attributes["chain_name"] == "רמי לוי"
    assert cheapest.attributes["distance_meters"] == 2300
    assert saving.state == "1.75"
    assert promotions.state == "1"
    assert promotions.attributes["items"] == [
        {"name": "חלב 3% 1 ליטר", "promotion": "2 ב-10 ₪"}
    ]


async def test_my_branch_is_the_cheapest_when_no_branch_nearby_beats_it(
    hass: HomeAssistant, aioclient_mock, entry
) -> None:
    prices = fixture("prices")
    prices["basket"]["cheapest"] = None
    aioclient_mock.get(LIST_URL, json=fixture("list"))
    aioclient_mock.get(PRICES_URL, json=prices)

    await setup(hass, entry)

    assert hass.states.get(CHEAPEST).state == "24.85"
    assert hass.states.get(CHEAPEST).attributes["chain_name"] == "אושר עד"
    assert hass.states.get(SAVING).state == "0.00"


async def test_without_a_my_branch_the_amounts_are_unknown(
    hass: HomeAssistant, aioclient_mock, entry
) -> None:
    prices = fixture("prices")
    prices["myBranch"] = None
    prices["basket"] = {"myBranch": None, "cheapest": None}
    for item in prices["items"]:
        item["myBranch"] = None
        item["unpricedReason"] = item["unpricedReason"] or "no_my_branch"
    aioclient_mock.get(LIST_URL, json=fixture("list"))
    aioclient_mock.get(PRICES_URL, json=prices)

    await setup(hass, entry)

    assert hass.states.get(MY_BRANCH).state == "unknown"
    assert hass.states.get(CHEAPEST).state == "unknown"
    assert hass.states.get(SAVING).state == "unknown"
    assert hass.states.get(PROMOTIONS).state == "0"


async def test_an_item_added_in_the_app_shows_within_a_minute_with_its_name(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    added = fixture("list")
    bread = {
        **added["items"][0],
        "id": "a1000000-0000-4000-8000-000000000005",
        "exactProductId": "gtin:7290000000091:each",
        "quantity": 1,
    }
    added["items"].append(bread)
    prices = fixture("prices")
    prices["items"].append(
        {**prices["items"][1], "itemId": bread["id"], "nameHe": "לחם אחיד פרוס"}
    )
    api.clear_requests()
    api.get(LIST_URL, json=added)
    api.get(PRICES_URL, json=prices)

    await tick(hass, freezer)

    assert (await todo_items(hass))[-1]["summary"] == "לחם אחיד פרוס"


async def test_prices_are_read_every_15_minutes_and_items_every_minute(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, json=fixture("list"))
    api.get(PRICES_URL, json=fixture("prices"))

    for _ in range(14):
        await tick(hass, freezer)
    before = [str(call[1]) for call in api.mock_calls]
    await tick(hass, freezer)
    after = [str(call[1]) for call in api.mock_calls]

    assert before.count(LIST_URL) == 14
    assert before.count(PRICES_URL) == 0
    assert after.count(PRICES_URL) == 1


async def test_the_sensors_keep_their_values_through_one_failed_price_read(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, json=fixture("list"))
    api.get(PRICES_URL, status=503, json={"error": "comparison_unavailable"})

    await tick(hass, freezer, 15)
    after_one = hass.states.get(MY_BRANCH).state
    await tick(hass, freezer, 15)
    after_two = hass.states.get(MY_BRANCH).state
    api.clear_requests()
    api.get(LIST_URL, json=fixture("list"))
    api.get(PRICES_URL, json=fixture("prices"))
    await tick(hass, freezer, 15)

    assert after_one == "24.85"
    assert after_two == STATE_UNAVAILABLE
    # The list itself was read all along.
    assert hass.states.get(TODO).state == "3"
    assert hass.states.get(MY_BRANCH).state == "24.85"


async def test_an_ended_connection_asks_to_reconnect(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, status=401, json={"error": "unauthorized"})

    await tick(hass, freezer)

    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]
    assert hass.states.get(TODO).state == STATE_UNAVAILABLE


async def test_a_connection_that_ended_before_start_asks_to_reconnect(
    hass: HomeAssistant, aioclient_mock, entry
) -> None:
    aioclient_mock.get(LIST_URL, status=401, json={"error": "unauthorized"})

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_a_list_deleted_in_the_app_goes_unavailable_without_a_reconnect(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, status=404, json={"error": "list_not_found"})

    await tick(hass, freezer)

    assert hass.states.get(TODO).state == STATE_UNAVAILABLE
    assert hass.states.get(MY_BRANCH).state == STATE_UNAVAILABLE
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_a_deleted_list_leaves_the_other_lists_working(
    hass: HomeAssistant, api, freezer: FrozenDateTimeFactory
) -> None:
    other_id = "5d2f7c1a-3b64-4e8f-9a10-6c7d8e9f0a14"
    other_url = f"{API_URL}/v1/households/{HOUSEHOLD_ID}/lists/{other_id}"
    api.get(other_url, json={**fixture("list"), "id": other_id, "name": "Party"})
    api.get(f"{other_url}/prices", json=fixture("prices"))
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ACCOUNT_ID,
        data={
            CONF_TOKEN: TOKEN,
            CONF_ACCOUNT_ID: ACCOUNT_ID,
            CONF_LISTS: [
                {CONF_HOUSEHOLD_ID: HOUSEHOLD_ID, CONF_LIST_ID: LIST_ID},
                {CONF_HOUSEHOLD_ID: HOUSEHOLD_ID, CONF_LIST_ID: other_id},
            ],
        },
    )
    entry.add_to_hass(hass)
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, status=404, json={"error": "list_not_found"})
    api.get(other_url, json={**fixture("list"), "id": other_id, "name": "Party"})

    await tick(hass, freezer)

    assert hass.states.get(TODO).state == STATE_UNAVAILABLE
    assert hass.states.get("todo.party").state == "3"
    assert hass.states.get("sensor.party_basket_at_my_branch").state == "24.85"


async def test_an_unreachable_api_makes_everything_unavailable_until_it_returns(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, status=502)
    await tick(hass, freezer)
    down = hass.states.get(TODO).state
    api.clear_requests()
    api.get(LIST_URL, json=fixture("list"))
    api.get(PRICES_URL, json=fixture("prices"))

    await tick(hass, freezer)

    assert down == STATE_UNAVAILABLE
    assert hass.states.get(TODO).state == "3"


async def test_removing_the_integration_ends_the_connection_in_adifli(
    hass: HomeAssistant, api, entry
) -> None:
    await setup(hass, entry)
    api.post(f"{API_URL}/v1/auth/logout", status=204)

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    logout = api.mock_calls[-1]
    assert (logout[0], str(logout[1])) == ("POST", f"{API_URL}/v1/auth/logout")
    assert logout[3]["Authorization"] == f"Bearer {TOKEN}"


async def test_removing_the_integration_succeeds_when_adifli_is_unreachable(
    hass: HomeAssistant, api, entry
) -> None:
    await setup(hass, entry)
    api.post(f"{API_URL}/v1/auth/logout", status=503)

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.config_entries.async_entries(DOMAIN) == []


async def test_a_list_taken_out_by_reconfigure_leaves_with_its_entities(
    hass: HomeAssistant, api, entry, device_registry: dr.DeviceRegistry
) -> None:
    other_id = "5d2f7c1a-3b64-4e8f-9a10-6c7d8e9f0a14"
    other_url = f"{API_URL}/v1/households/{HOUSEHOLD_ID}/lists/{other_id}"
    api.get(other_url, json={**fixture("list"), "id": other_id, "name": "Party"})
    api.get(f"{other_url}/prices", json=fixture("prices"))
    await setup(hass, entry)

    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_LISTS: [{CONF_HOUSEHOLD_ID: HOUSEHOLD_ID, CONF_LIST_ID: other_id}],
        },
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(TODO) is None
    assert hass.states.get(MY_BRANCH) is None
    assert hass.states.get("todo.party").state == "3"
    assert [
        device.identifiers
        for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    ] == [{(DOMAIN, other_id)}]


async def test_items_get_their_names_a_minute_after_a_failed_price_read(
    hass: HomeAssistant, aioclient_mock, entry, freezer: FrozenDateTimeFactory
) -> None:
    aioclient_mock.get(LIST_URL, json=fixture("list"))
    aioclient_mock.get(PRICES_URL, status=503)
    await setup(hass, entry)
    unnamed = (await todo_items(hass))[0]["summary"]
    aioclient_mock.clear_requests()
    aioclient_mock.get(LIST_URL, json=fixture("list"))
    aioclient_mock.get(PRICES_URL, json=fixture("prices"))

    await tick(hass, freezer)

    assert unnamed == "gtin:7290000000008:each"
    assert (await todo_items(hass))[0]["summary"] == "חלב 3% 1 ליטר"
    assert hass.states.get(MY_BRANCH).state == "24.85"


@pytest.mark.parametrize(
    ("status", "error"),
    [(429, "rate_limited"), (403, "home_assistant_forbidden")],
)
async def test_a_refused_poll_waits_for_the_next_one_without_a_reconnect(
    hass: HomeAssistant,
    api,
    entry,
    freezer: FrozenDateTimeFactory,
    status: int,
    error: str,
) -> None:
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, status=status, json={"error": error})
    await tick(hass, freezer)
    refused = hass.states.get(TODO).state
    api.clear_requests()
    api.get(LIST_URL, json=fixture("list"))
    api.get(PRICES_URL, json=fixture("prices"))

    await tick(hass, freezer)

    assert refused == STATE_UNAVAILABLE
    assert hass.states.get(TODO).state == "3"
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_a_list_already_gone_at_start_does_not_stop_the_others(
    hass: HomeAssistant, api
) -> None:
    gone_id = "5d2f7c1a-3b64-4e8f-9a10-6c7d8e9f0a15"
    api.get(
        f"{API_URL}/v1/households/{HOUSEHOLD_ID}/lists/{gone_id}",
        status=404,
        json={"error": "list_not_found"},
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ACCOUNT_ID,
        data={
            CONF_TOKEN: TOKEN,
            CONF_ACCOUNT_ID: ACCOUNT_ID,
            CONF_LISTS: [
                {CONF_HOUSEHOLD_ID: HOUSEHOLD_ID, CONF_LIST_ID: gone_id},
                {CONF_HOUSEHOLD_ID: HOUSEHOLD_ID, CONF_LIST_ID: LIST_ID},
            ],
        },
    )
    entry.add_to_hass(hass)

    await setup(hass, entry)

    assert hass.states.get(TODO).state == "3"


async def test_a_product_the_api_does_not_name_costs_no_extra_price_reads(
    hass: HomeAssistant, aioclient_mock, entry, freezer: FrozenDateTimeFactory
) -> None:
    prices = fixture("prices")
    prices["items"][3]["nameHe"] = None
    aioclient_mock.get(LIST_URL, json=fixture("list"))
    aioclient_mock.get(PRICES_URL, json=prices)
    await setup(hass, entry)
    aioclient_mock.clear_requests()
    aioclient_mock.get(LIST_URL, json=fixture("list"))
    aioclient_mock.get(PRICES_URL, json=prices)

    for _ in range(14):
        await tick(hass, freezer)

    assert [str(call[1]) for call in aioclient_mock.mock_calls].count(PRICES_URL) == 0
    assert (await todo_items(hass))[3]["summary"] == "gtin:7290000000053:each"
