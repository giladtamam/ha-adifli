"""Configure: picking the exact product of a free-text item, so it gets a price."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMockResponse,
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

ITEMS_URL = f"{LIST_URL}/items"
ORDER_URL = f"{ITEMS_URL}/order"
RESOLVE_URL = f"{API_URL}/v1/catalog/resolve"
SENSOR = "sensor.qnyvt_lshbv_items_without_a_price"
TODO = "todo.qnyvt_lshbv"

MILK_FREE = "c3000000-0000-4000-8000-000000000001"
TEA = "c3000000-0000-4000-8000-000000000002"
CUCUMBERS = "c3000000-0000-4000-8000-000000000003"
NEW_ITEM = "c3000000-0000-4000-8000-000000000009"
COFFEE = "a1000000-0000-4000-8000-000000000004"
CANDLES = "a1000000-0000-4000-8000-000000000003"
COFFEE_PRODUCT = "gtin:7290000000053:each"
MILK_3 = "gtin:7290000000091:each"
MILK_1 = "gtin:7290000000092:each"
CUCUMBERS_KG = "gtin:2000000000022:kg"


OTHER_LIST = "5d2f7c1a-3b64-4e8f-9a10-6c7d8e9f0a13"
OTHER_HOUSEHOLD = "0b8f6a52-1c9e-4a57-8f0e-2d6b1a9c7e42"
GONE_LIST = "5d2f7c1a-3b64-4e8f-9a10-6c7d8e9f0a14"


@pytest.fixture
def hass_entry_two_lists(hass):
    """Adifli connected with the weekly list, a second one and one now gone."""
    # The second list is another household's.
    base = f"{API_URL}/v1/households/{OTHER_HOUSEHOLD}/lists"
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Adifli",
        unique_id=ACCOUNT_ID,
        data={
            CONF_TOKEN: TOKEN,
            CONF_ACCOUNT_ID: ACCOUNT_ID,
            CONF_LISTS: [
                {CONF_HOUSEHOLD_ID: household_id, CONF_LIST_ID: list_id}
                for household_id, list_id in (
                    (HOUSEHOLD_ID, LIST_ID),
                    (OTHER_HOUSEHOLD, OTHER_LIST),
                    (OTHER_HOUSEHOLD, GONE_LIST),
                )
            ],
        },
    )
    config_entry.add_to_hass(hass)
    return config_entry, f"{base}/{OTHER_LIST}", f"{base}/{GONE_LIST}"


def free_text(item_id: str, name: str, **fields) -> dict:
    return {
        **fixture("list")["items"][2],
        "id": item_id,
        "householdProductId": "b2000000-0000-4000-8000-0000000000" + item_id[-2:],
        "householdProductName": name,
        "quantity": 1,
        "notes": None,
        "done": False,
        **fields,
    }


def items() -> list[dict]:
    """Milk and cucumbers as free text, tea (too short to search), the coffee
    as a catalog product, and the ticked candles."""
    by_id = {item["id"]: item for item in fixture("list")["items"]}
    return [
        free_text(MILK_FREE, "חלב", quantity=2, notes="טרי"),
        by_id[COFFEE],
        free_text(TEA, "תה"),
        free_text(CUCUMBERS, "מלפפונים", quantity=None, estimatedWeightKg=None),
        by_id[CANDLES],
    ]


# The milk once its product is picked.
MATCHED = {
    **fixture("list")["items"][0],
    "id": NEW_ITEM,
    "exactProductId": MILK_3,
}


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


def found(*products: dict, via: str = "catalog") -> dict:
    if not products:
        return {"status": "no_match", "via": None, "products": []}
    return {"status": "matched", "via": via, "products": list(products)}


def adifli_has(api, list_items: list[dict], pricing: dict | None = None) -> None:
    api.clear_requests()
    api.get(LIST_URL, json={**fixture("list"), "items": list_items})
    api.get(PRICES_URL, json=pricing or fixture("prices"))


def writes(api) -> list[tuple]:
    return [
        (call[0], str(call[1]), call[2])
        for call in api.mock_calls
        if call[0] != "GET" and str(call[1]) != RESOLVE_URL
    ]


def searches(api) -> list[dict]:
    return [call[2] for call in api.mock_calls if str(call[1]) == RESOLVE_URL]


def choices(step: dict, field: str) -> dict[str, str]:
    """The select's options of a form, value -> label."""
    selector = step["data_schema"].schema[field]
    return {option["value"]: option["label"] for option in selector.config["options"]}


async def setup(hass: HomeAssistant, entry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def configure(hass: HomeAssistant, entry) -> dict:
    return await hass.config_entries.options.async_init(entry.entry_id)


async def answer(hass: HomeAssistant, step: dict, **data) -> dict:
    return await hass.config_entries.options.async_configure(step["flow_id"], data)


def key(item_id: str) -> str:
    return f"{fixture('list')['id']}/{item_id}"


async def test_a_sensor_counts_and_names_the_items_without_a_price(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    await setup(hass, entry)

    state = hass.states.get(SENSOR)

    assert state.state == "3"
    assert state.attributes["items"] == ["חלב", "תה", "מלפפונים"]


async def test_configure_offers_the_unticked_free_text_items_with_their_list(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    await setup(hass, entry)

    step = await configure(hass, entry)

    assert step["type"] is FlowResultType.FORM
    assert step["step_id"] == "init"
    # Not the coffee (a catalog product) and not the ticked candles.
    assert choices(step, "item") == {
        key(MILK_FREE): "חלב (קניות לשבוע)",
        key(TEA): "תה (קניות לשבוע)",
        key(CUCUMBERS): "מלפפונים (קניות לשבוע)",
    }


async def test_configure_with_nothing_to_pick_says_so(
    hass: HomeAssistant, api, entry
) -> None:
    await setup(hass, entry)

    step = await configure(hass, entry)

    assert (step["type"], step["reason"]) == (FlowResultType.ABORT, "no_items")


async def test_configure_while_adifli_is_not_connected_says_so(
    hass: HomeAssistant, api, entry
) -> None:
    api.clear_requests()
    api.get(LIST_URL, status=503)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    step = await configure(hass, entry)

    assert (step["type"], step["reason"]) == (FlowResultType.ABORT, "not_loaded")


@pytest.mark.parametrize(
    ("status", "reason"), [(503, "cannot_connect"), (401, "reauth_needed")]
)
async def test_configure_that_cannot_read_the_lists_says_why(
    hass: HomeAssistant, api, entry, status: int, reason: str
) -> None:
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, status=status)

    step = await configure(hass, entry)
    await hass.async_block_till_done()

    assert (step["type"], step["reason"]) == (FlowResultType.ABORT, reason)
    assert bool(list(entry.async_get_active_flows(hass, {"reauth"}))) == (status == 401)


async def test_the_products_offered_are_what_my_branch_sells_for_the_items_name(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(
        RESOLVE_URL,
        json=found(
            suggestion(MILK_3, "חלב תנובה 3% 1 ליטר"),
            suggestion(MILK_1, "חלב", brand="טרה", size="1 ליטר"),
            # Already on the list: not offered again.
            suggestion(COFFEE_PRODUCT, "קפה נמס 200 גרם"),
            via="model",
        ),
    )
    await setup(hass, entry)

    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))

    assert searches(api) == [{"text": "חלב", "branchId": "osher-ad-segula"}]
    assert step["step_id"] == "product"
    assert step["description_placeholders"] == {"item": "חלב"}
    assert choices(step, "product") == {
        MILK_3: "חלב תנובה 3% 1 ליטר",
        MILK_1: "חלב · טרה · 1 ליטר",
    }


@pytest.mark.parametrize("my_branch", [None, "unavailable"])
async def test_without_a_current_my_branch_the_whole_catalog_is_searched(
    hass: HomeAssistant, api, entry, my_branch
) -> None:
    pricing = fixture("prices")
    if my_branch is None:
        pricing["myBranch"] = None
    else:
        pricing["myBranch"]["status"] = my_branch
    adifli_has(api, items(), pricing)
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    await setup(hass, entry)

    await answer(hass, await configure(hass, entry), item=key(MILK_FREE))

    assert searches(api) == [{"text": "חלב"}]


async def test_picking_a_product_puts_it_in_the_items_place_with_amount_and_notes(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))
    # Someone moved the tea to the top in the app meanwhile.
    now = [items()[2], items()[0], items()[1], *items()[3:]]
    adifli_has(api, now)
    api.post(ITEMS_URL, status=201, json=MATCHED)
    api.delete(f"{ITEMS_URL}/{MILK_FREE}", status=204)
    api.put(ORDER_URL, json=fixture("list"))

    step = await answer(hass, step, product=MILK_3)

    assert writes(api) == [
        (
            "POST",
            ITEMS_URL,
            {"exactProductId": MILK_3, "quantity": 2, "notes": "טרי"},
        ),
        ("DELETE", f"{ITEMS_URL}/{MILK_FREE}", None),
        ("PUT", ORDER_URL, {"itemIds": [TEA, NEW_ITEM, COFFEE, CUCUMBERS, CANDLES]}),
    ]
    # Back on the first step for the next item.
    assert (step["step_id"], step["errors"]) == ("init", {})
    # The card offers this milk for the next item written the same way.
    remembered = entry.runtime_data.habits.pick_for(items()[0]["householdProductName"])
    assert remembered["id"] == MILK_3


async def test_a_product_by_weight_gets_one_kilo_when_the_item_had_no_weight(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(CUCUMBERS_KG, "מלפפונים")))
    api.post(
        ITEMS_URL, status=201, json={**fixture("list")["items"][1], "id": NEW_ITEM}
    )
    api.delete(f"{ITEMS_URL}/{CUCUMBERS}", status=204)
    api.put(ORDER_URL, status=409, json={"error": "item_order_mismatch"})
    await setup(hass, entry)

    step = await answer(hass, await configure(hass, entry), item=key(CUCUMBERS))
    step = await answer(hass, step, product=CUCUMBERS_KG)

    assert writes(api)[0] == (
        "POST",
        ITEMS_URL,
        {"exactProductId": CUCUMBERS_KG, "estimatedWeightKg": "1"},
    )
    # A refused place is no failure: the flow goes on.
    assert step["step_id"] == "init"
    assert step["errors"] == {}


async def test_a_name_too_short_to_search_and_a_search_that_finds_nothing_ask_for_other_words(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found())
    await setup(hass, entry)

    short = await answer(hass, await configure(hass, entry), item=key(TEA))
    assert short["step_id"] == "search"
    assert short["description_placeholders"] == {"item": "תה"}
    assert short["errors"] == {}
    assert searches(api) == []

    too_short = await answer(hass, short, text=" ת ")
    assert too_short["errors"] == {"base": "search_length"}
    assert searches(api) == []

    nothing = await answer(hass, too_short, text=" תה ירוק ")
    assert nothing["step_id"] == "search"
    assert nothing["errors"] == {"base": "nothing_found"}
    assert searches(api) == [{"text": "תה ירוק", "branchId": "osher-ad-segula"}]

    # A name long enough that finds nothing asks too, without an error.
    first = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))
    assert first["step_id"] == "search"
    assert not first["errors"]


async def test_other_words_that_find_products_lead_to_the_pick(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "תה ירוק ויסוצקי")))
    await setup(hass, entry)

    step = await answer(hass, await configure(hass, entry), item=key(TEA))
    step = await answer(hass, step, text="תה ירוק")

    assert step["step_id"] == "product"
    assert choices(step, "product") == {MILK_3: "תה ירוק ויסוצקי"}


@pytest.mark.parametrize(
    ("status", "error"),
    [(503, "cannot_connect"), (429, "cannot_connect"), (400, "refused")],
)
async def test_a_search_that_fails_says_why_on_the_step_that_asked(
    hass: HomeAssistant, api, entry, status: int, error: str
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, status=status)
    await setup(hass, entry)

    from_item = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))
    assert (from_item["step_id"], from_item["errors"]) == ("init", {"base": error})

    from_words = await answer(hass, await configure(hass, entry), item=key(TEA))
    from_words = await answer(hass, from_words, text="תה ירוק")
    assert (from_words["step_id"], from_words["errors"]) == ("search", {"base": error})


async def test_an_item_ticked_in_the_app_meanwhile_is_not_replaced(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))
    ticked = [{**items()[0], "done": True}, *items()[1:]]
    adifli_has(api, ticked)

    step = await answer(hass, step, product=MILK_3)

    assert writes(api) == []
    assert (step["step_id"], step["errors"]) == ("init", {"base": "item_gone"})
    assert key(MILK_FREE) not in choices(step, "item")


@pytest.mark.parametrize(
    ("status", "error"), [(409, "refused"), (503, "cannot_connect")]
)
async def test_a_pick_adifli_refuses_says_why_back_on_the_items(
    hass: HomeAssistant, api, entry, status: int, error: str
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    # 409: the list is full.
    api.post(ITEMS_URL, status=status)
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))

    step = await answer(hass, step, product=MILK_3)

    assert (step["step_id"], step["errors"]) == ("init", {"base": error})
    assert [call[0] for call in writes(api)] == ["POST"]


async def test_a_pick_whose_old_item_cannot_be_removed_is_taken_back_so_a_retry_adds_one(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    api.post(ITEMS_URL, status=201, json=MATCHED)
    api.delete(f"{ITEMS_URL}/{MILK_FREE}", status=503)
    api.delete(f"{ITEMS_URL}/{NEW_ITEM}", status=204)
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))

    step = await answer(hass, step, product=MILK_3)

    assert (step["step_id"], step["errors"]) == ("init", {"base": "cannot_connect"})
    assert [call[:2] for call in writes(api)] == [
        ("POST", ITEMS_URL),
        ("DELETE", f"{ITEMS_URL}/{MILK_FREE}"),
        ("DELETE", f"{ITEMS_URL}/{NEW_ITEM}"),
    ]
    # The item is offered again.
    assert key(MILK_FREE) in choices(step, "item")


async def test_a_removal_whose_answer_is_lost_does_not_take_the_new_item_back(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    api.post(ITEMS_URL, status=201, json=MATCHED)

    async def removed_but_no_answer(method, url, data):
        # Adifli removed the old item; the answer never arrived.
        adifli_has(api, [MATCHED, *items()[1:]])
        api.delete(f"{ITEMS_URL}/{NEW_ITEM}", status=204)
        api.put(ORDER_URL, json=fixture("list"))
        raise TimeoutError

    api.delete(f"{ITEMS_URL}/{MILK_FREE}", side_effect=removed_but_no_answer)
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))

    step = await answer(hass, step, product=MILK_3)

    assert (step["step_id"], step["errors"]) == ("init", {})
    # The new item stays, and takes the old one's place.
    assert [call[:2] for call in writes(api)] == [("PUT", ORDER_URL)]
    assert key(MILK_FREE) not in choices(step, "item")


async def test_a_pick_that_fails_while_the_list_cannot_be_read_leaves_both_items(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    api.post(ITEMS_URL, status=201, json=MATCHED)

    async def adifli_goes_down(method, url, data):
        api.clear_requests()
        api.get(LIST_URL, status=503)
        api.get(PRICES_URL, status=503)
        api.delete(f"{ITEMS_URL}/{NEW_ITEM}", status=204)
        raise TimeoutError

    api.delete(f"{ITEMS_URL}/{MILK_FREE}", side_effect=adifli_goes_down)
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))

    step = await answer(hass, step, product=MILK_3)

    assert (step["type"], step["reason"]) == (FlowResultType.ABORT, "cannot_connect")
    # Two, never none: nothing was removed blind.
    assert writes(api) == []


async def test_a_pick_on_the_second_list_is_written_to_that_list(
    hass: HomeAssistant, api, hass_entry_two_lists
) -> None:
    entry, other_url, gone_url = hass_entry_two_lists
    adifli_has(api, items())
    api.get(
        other_url,
        json={
            **fixture("list"),
            "id": OTHER_LIST,
            "name": "מסיבה",
            "items": [free_text(MILK_FREE, "חלב")],
        },
    )
    api.get(f"{other_url}/prices", json=fixture("prices"))
    api.get(gone_url, status=404)
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    api.post(f"{other_url}/items", status=201, json=MATCHED)
    api.delete(f"{other_url}/items/{MILK_FREE}", status=204)
    api.put(f"{other_url}/items/order", json=fixture("list"))
    await setup(hass, entry)
    step = await answer(
        hass, await configure(hass, entry), item=f"{OTHER_LIST}/{MILK_FREE}"
    )

    await answer(hass, step, product=MILK_3)

    assert [call[:2] for call in writes(api)] == [
        ("POST", f"{other_url}/items"),
        ("DELETE", f"{other_url}/items/{MILK_FREE}"),
        ("PUT", f"{other_url}/items/order"),
    ]


@pytest.mark.parametrize("at", ["search", "product"])
async def test_adifli_unloaded_between_two_steps_says_so(
    hass: HomeAssistant, api, entry, at: str
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    await setup(hass, entry)
    step = await configure(hass, entry)
    if at == "product":
        step = await answer(hass, step, item=key(MILK_FREE))
    assert await hass.config_entries.async_unload(entry.entry_id)

    if at == "product":
        step = await answer(hass, step, product=MILK_3)
    else:
        step = await answer(hass, step, item=key(MILK_FREE))

    assert (step["type"], step["reason"]) == (FlowResultType.ABORT, "not_loaded")
    assert writes(api) == []


async def test_a_product_by_weight_gets_a_weight_and_the_notes_not_the_quantity(
    hass: HomeAssistant, api, entry
) -> None:
    counted = [
        {**item, "quantity": 2, "notes": "קטנים"} if item["id"] == CUCUMBERS else item
        for item in items()
    ]
    adifli_has(api, counted)
    api.post(RESOLVE_URL, json=found(suggestion(CUCUMBERS_KG, "מלפפונים")))
    api.post(
        ITEMS_URL, status=201, json={**fixture("list")["items"][1], "id": NEW_ITEM}
    )
    api.delete(f"{ITEMS_URL}/{CUCUMBERS}", status=204)
    api.put(ORDER_URL, json=fixture("list"))
    await setup(hass, entry)

    step = await answer(hass, await configure(hass, entry), item=key(CUCUMBERS))
    await answer(hass, step, product=CUCUMBERS_KG)

    assert writes(api)[0][2] == {
        "exactProductId": CUCUMBERS_KG,
        "estimatedWeightKg": "1",
        "notes": "קטנים",
    }


async def test_words_of_the_longest_length_are_searched(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(TEA))

    step = await answer(hass, step, text="ת" * 120)

    assert step["step_id"] == "product"


async def test_a_connection_that_ends_during_the_pick_asks_to_reconnect(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    api.post(ITEMS_URL, status=401)
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))

    step = await answer(hass, step, product=MILK_3)
    await hass.async_block_till_done()

    assert (step["type"], step["reason"]) == (FlowResultType.ABORT, "reauth_needed")
    assert list(entry.async_get_active_flows(hass, {"reauth"}))


async def test_a_failed_pick_shows_the_list_as_adifli_has_it(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))
    # The cucumbers were removed in the app; then the add is refused.
    adifli_has(api, [item for item in items() if item["id"] != CUCUMBERS])
    api.post(ITEMS_URL, status=409)

    await answer(hass, step, product=MILK_3)

    assert hass.states.get(SENSOR).state == "2"


async def test_an_item_removed_in_the_app_meanwhile_updates_the_entities_too(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))
    adifli_has(api, items()[1:])

    step = await answer(hass, step, product=MILK_3)

    assert step["errors"] == {"base": "item_gone"}
    assert hass.states.get(SENSOR).state == "2"


async def test_a_product_by_weight_keeps_the_weight_the_item_had(
    hass: HomeAssistant, api, entry
) -> None:
    weighed = [
        {**item, "quantity": None, "estimatedWeightKg": "0.5"}
        if item["id"] == CUCUMBERS
        else item
        for item in items()
    ]
    adifli_has(api, weighed)
    api.post(RESOLVE_URL, json=found(suggestion(CUCUMBERS_KG, "מלפפונים")))
    api.post(
        ITEMS_URL, status=201, json={**fixture("list")["items"][1], "id": NEW_ITEM}
    )
    api.delete(f"{ITEMS_URL}/{CUCUMBERS}", status=204)
    api.put(ORDER_URL, json=fixture("list"))
    await setup(hass, entry)

    step = await answer(hass, await configure(hass, entry), item=key(CUCUMBERS))
    await answer(hass, step, product=CUCUMBERS_KG)

    assert writes(api)[0][2] == {
        "exactProductId": CUCUMBERS_KG,
        "estimatedWeightKg": "0.5",
    }


async def test_a_ticked_product_on_the_list_is_still_offered_and_long_words_are_refused(
    hass: HomeAssistant, api, entry
) -> None:
    ticked_coffee = [
        {**item, "done": True} if item["id"] == COFFEE else item for item in items()
    ]
    adifli_has(api, ticked_coffee)
    api.post(RESOLVE_URL, json=found(suggestion(COFFEE_PRODUCT, "קפה נמס 200 גרם")))
    await setup(hass, entry)

    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))
    assert choices(step, "product") == {COFFEE_PRODUCT: "קפה נמס 200 גרם"}

    words = await answer(hass, await configure(hass, entry), item=key(TEA))
    assert words["errors"] == {}
    too_long = await answer(hass, words, text="ת" * 121)
    assert too_long["errors"] == {"base": "search_length"}


async def test_a_branch_the_catalog_no_longer_knows_is_searched_without_it(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    answers = iter(
        [
            AiohttpClientMockResponse("POST", RESOLVE_URL, status=400),
            AiohttpClientMockResponse(
                "POST",
                RESOLVE_URL,
                json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")),
            ),
        ]
    )

    async def resolve(method, url, data):
        return next(answers)

    api.post(RESOLVE_URL, side_effect=resolve)
    await setup(hass, entry)

    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))

    assert step["step_id"] == "product"
    assert searches(api) == [
        {"text": "חלב", "branchId": "osher-ad-segula"},
        {"text": "חלב"},
    ]


async def test_a_connection_that_ends_while_taking_the_pick_back_asks_to_reconnect(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    api.post(ITEMS_URL, status=201, json=MATCHED)
    api.delete(f"{ITEMS_URL}/{MILK_FREE}", status=503)
    api.delete(f"{ITEMS_URL}/{NEW_ITEM}", status=401)
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))

    step = await answer(hass, step, product=MILK_3)

    assert (step["type"], step["reason"]) == (FlowResultType.ABORT, "reauth_needed")


async def test_a_catalog_that_cannot_be_reached_is_not_searched_again(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, status=503)
    await setup(hass, entry)

    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))

    assert (step["step_id"], step["errors"]) == ("init", {"base": "cannot_connect"})
    assert len(searches(api)) == 1


async def test_the_same_name_on_two_lists_is_two_choices_and_a_list_that_is_gone_none(
    hass: HomeAssistant, api, hass_entry_two_lists
) -> None:
    entry, other_url, gone_url = hass_entry_two_lists
    adifli_has(api, items())
    api.get(
        other_url,
        json={
            **fixture("list"),
            "id": OTHER_LIST,
            "name": "מסיבה",
            "items": [free_text(MILK_FREE, "חלב")],
        },
    )
    api.get(f"{other_url}/prices", json=fixture("prices"))
    api.get(gone_url, status=404)
    await setup(hass, entry)

    step = await configure(hass, entry)

    offered = choices(step, "item")
    assert offered[key(MILK_FREE)] == "חלב (קניות לשבוע)"
    assert offered[f"{OTHER_LIST}/{MILK_FREE}"] == "חלב (מסיבה)"
    assert len(offered) == 4


async def test_a_connection_that_ended_asks_to_reconnect(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, items())
    api.post(RESOLVE_URL, status=401)
    await setup(hass, entry)

    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))
    await hass.async_block_till_done()

    assert (step["type"], step["reason"]) == (FlowResultType.ABORT, "reauth_needed")
    assert list(entry.async_get_active_flows(hass, {"reauth"}))


async def test_after_the_last_pick_configure_ends_and_the_todo_names_the_product(
    hass: HomeAssistant, api, entry
) -> None:
    only_milk = [items()[0], items()[1]]
    adifli_has(api, only_milk)
    api.post(RESOLVE_URL, json=found(suggestion(MILK_3, "חלב תנובה 3% 1 ליטר")))
    await setup(hass, entry)
    step = await answer(hass, await configure(hass, entry), item=key(MILK_FREE))
    reads = 0

    async def the_list(method, url, data):
        """The read for the pick still holds the milk; later ones the product."""
        nonlocal reads
        reads += 1
        current = only_milk if reads == 1 else [MATCHED, only_milk[1]]
        return AiohttpClientMockResponse(
            method, url, json={**fixture("list"), "items": current}
        )

    api.clear_requests()
    api.get(LIST_URL, side_effect=the_list)
    # No price read names the product yet.
    api.get(PRICES_URL, status=503)
    api.post(ITEMS_URL, status=201, json=MATCHED)
    api.delete(f"{ITEMS_URL}/{MILK_FREE}", status=204)
    api.put(ORDER_URL, json=fixture("list"))

    step = await answer(hass, step, product=MILK_3)

    assert (step["type"], step["reason"]) == (FlowResultType.ABORT, "all_matched")
    todo = await hass.services.async_call(
        "todo", "get_items", {"entity_id": TODO}, blocking=True, return_response=True
    )
    assert [item["summary"] for item in todo[TODO]["items"]] == [
        "חלב תנובה 3% 1 ליטר",
        "קפה נמס 200 גרם",
    ]
    assert hass.states.get(SENSOR).state == "0"


def test_the_three_text_files_have_the_same_keys() -> None:
    def keys(node, prefix="") -> set[str]:
        if not isinstance(node, dict):
            return {prefix}
        return {
            key
            for name, child in node.items()
            for key in keys(child, f"{prefix}/{name}")
        }

    folder = Path(__file__).parent.parent / "custom_components" / "adifli"
    strings, english, hebrew = (
        keys(json.loads((folder / name).read_text("utf-8")))
        for name in ("strings.json", "translations/en.json", "translations/he.json")
    )

    assert strings == english == hebrew
    assert "/options/abort/all_matched" in strings
