"""What the server opens to Home Assistant (ticket 311), and what happens
while it does not. See docs/plan.md, v0.7."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMockResponse,
)

from custom_components.adifli import images
from custom_components.adifli.api import (
    AdifliClient,
    AdifliError,
    Forbidden,
    RateLimited,
    Unavailable,
)
from custom_components.adifli.const import API_URL

from .conftest import (
    ALERTS_URL,
    CATALOG_URL,
    LIST_ID,
    LIST_URL,
    PRICES_URL,
    TOKEN,
    fixture,
)
from .test_card import (
    CANDLES,
    COFFEE,
    COFFEE_PRODUCT,
    COTTAGE,
    CUCUMBERS,
    MILK,
    MILK_PRODUCT,
    NEW_ITEM,
    PICTURE,
    RESOLVE_URL,
    TODO,
    TOMATOES,
    TOMATOES_PRODUCT,
    adifli_has,
    ask,
    by_id,
    found,
    items,
    searches,
    subscribed,
    suggestion,
    tick,
    writes,
)
from .test_events import alert as phone_alert

PRICED_URL = f"{API_URL}/v1/lists/prices"
SUGGESTIONS_URL = f"{API_URL}/v1/catalog/suggestions"
MY_BRANCH = "osher-ad-segula"

NOT_FOR_HA = {"error": "home_assistant_forbidden"}


async def setup(hass: HomeAssistant, entry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def refusal(hass: HomeAssistant, api, **answer) -> AdifliError:
    """The error the client raises for this answer."""
    api.clear_requests()
    api.get(f"{API_URL}/v1/households", **answer)
    client = AdifliClient(async_get_clientsession(hass), TOKEN)
    with pytest.raises(AdifliError) as raised:
        await client.households()
    return raised.value


# ---- errors ----


@pytest.mark.parametrize(
    ("status", "body", "kind", "code"),
    [
        (403, {"json": NOT_FOR_HA}, Forbidden, "home_assistant_forbidden"),
        (403, {"json": {"error": "customer_role_required"}}, Forbidden, "customer_role_required"),
        (403, {"text": ""}, Forbidden, None),
        (403, {"text": "<html>no</html>"}, Forbidden, None),
        (403, {"json": ["error"]}, Forbidden, None),
        (403, {"json": {"error": 7}}, Forbidden, None),
        (409, {"json": {"error": "price_alert_exists", "alertId": "x"}}, AdifliError, "price_alert_exists"),
        (400, {"json": {"error": "invalid_request"}}, AdifliError, "invalid_request"),
    ],
)  # fmt: skip
async def test_a_refusal_carries_the_code_its_body_names(
    hass: HomeAssistant, api, status, body, kind, code
) -> None:
    error = await refusal(hass, api, status=status, **body)

    assert type(error) is kind
    assert error.code == code


async def test_a_429_and_a_503_stay_what_they_were(hass: HomeAssistant, api) -> None:
    limited = await refusal(hass, api, status=429, json={"error": "rate_limited"})
    down = await refusal(hass, api, status=503, json={"error": "catalog_unavailable"})

    assert type(limited) is RateLimited
    assert type(down) is Unavailable


# ---- what the server allows ----


def forbidden(code: str | None) -> Forbidden:
    error = Forbidden("403")
    error.code = code
    return error


async def test_only_that_one_403_closes_a_feature_and_only_that_feature(
    hass: HomeAssistant, api, entry
) -> None:
    api.catalog = []
    await setup(hass, entry)
    coordinator = entry.runtime_data

    for error in (
        forbidden("customer_role_required"),
        forbidden(None),
        RateLimited(),
        Unavailable("503"),
        AdifliError("400"),
    ):
        assert not coordinator.closes("prices", error)
        assert coordinator.allows("prices")

    assert coordinator.closes("prices", forbidden("home_assistant_forbidden"))
    assert not coordinator.allows("prices")
    assert coordinator.allows("suggestions")
    assert coordinator.allows("pictures")
    assert coordinator.allows("alerts")


async def test_a_closed_feature_is_asked_again_after_a_day_and_after_a_reload(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    coordinator = entry.runtime_data
    coordinator.closes("alerts", forbidden("home_assistant_forbidden"))

    freezer.tick(timedelta(hours=23, minutes=59))
    assert not coordinator.allows("alerts")
    freezer.tick(timedelta(minutes=1))
    assert coordinator.allows("alerts")

    coordinator.closes("alerts", forbidden("home_assistant_forbidden"))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data is not coordinator
    assert entry.runtime_data.allows("alerts")


# ---- the prices of what a search found ----


def a_price(index: int, total: str, promotion: str | None = None) -> dict:
    """An item of `guestListPricingSchema` that My Branch prices."""
    return {
        "itemId": str(index),
        "nameHe": "מוצר",
        "myBranch": {
            "regularPrice": total,
            "pricingUnit": "each",
            "estimatedTotal": total,
            "sourceUpdatedAt": "2026-12-05T21:00:00.000Z",
            "promotion": {
                **fixture("prices")["items"][0]["myBranch"]["promotion"],
                "description": promotion,
            }
            if promotion
            else None,
        },
        "unpricedReason": None,
        "cheaperNearby": None,
    }


def no_price(index: int, reason: str = "not_at_my_branch") -> dict:
    return {
        "itemId": str(index),
        "nameHe": "מוצר",
        "myBranch": None,
        "unpricedReason": reason,
        "cheaperNearby": None,
    }


def priced_answer(*priced_items: dict) -> dict:
    return {**fixture("prices"), "items": list(priced_items)}


def price_reads(api) -> list[dict]:
    return [call[2] for call in api.mock_calls if str(call[1]) == PRICED_URL]


async def searched(hass: HomeAssistant, api, hass_ws_client, *products: dict):
    """A card that searched and was shown these products."""
    client = await hass_ws_client(hass)
    api.post(RESOLVE_URL, json=found(*products))
    assert (await ask(client, "adifli/search", text="קוטג"))["success"]
    return client


THREE = (
    suggestion(COTTAGE, "קוטג' 5%"),
    suggestion(CUCUMBERS, "מלפפונים"),
    suggestion(COFFEE_PRODUCT, "קפה נמס"),
)
THREE_IDS = [COTTAGE, CUCUMBERS, COFFEE_PRODUCT]


async def test_what_a_search_found_is_priced_at_my_branch_one_of_each(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await searched(
        hass, api, hass_ws_client, *THREE, suggestion(MILK_PRODUCT, "חלב")
    )
    api.post(
        PRICED_URL,
        json=priced_answer(
            a_price(0, "5.90", "2 ב-10 ₪"),
            a_price(1, "7.90"),
            no_price(2),
            no_price(3, "my_branch_unavailable"),
        ),
    )

    answer = await ask(
        client,
        "adifli/priced",
        # One no search found, one the route cannot price, and one twice.
        product_ids=[*THREE_IDS, MILK_PRODUCT, "gtin:1:each", "manual:x", COTTAGE],
    )

    assert price_reads(api) == [
        {
            "branchId": "osher-ad-segula",
            "radiusMeters": 2000,
            "items": [
                {"itemId": "0", "exactProductId": COTTAGE, "quantity": 1},
                {"itemId": "1", "exactProductId": CUCUMBERS, "estimatedWeightKg": "1"},
                {"itemId": "2", "exactProductId": COFFEE_PRODUCT, "quantity": 1},
                {"itemId": "3", "exactProductId": MILK_PRODUCT, "quantity": 1},
            ],
        }
    ]
    assert answer["result"] == {
        COTTAGE: {"price": "5.90", "promotion": "2 ב-10 ₪", "sold": True},
        CUCUMBERS: {"price": "7.90", "promotion": None, "sold": True},
        COFFEE_PRODUCT: {"price": None, "promotion": None, "sold": False},
        # Nothing is known about the milk: it is left out.
    }


async def test_an_id_the_price_route_cannot_take_is_never_sent(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    odd = "manual:tahini"
    client = await searched(
        hass,
        api,
        hass_ws_client,
        suggestion(COTTAGE, "קוטג'"),
        suggestion(odd, "טחינה"),
    )
    api.post(PRICED_URL, json=priced_answer(a_price(0, "5.90")))

    answer = await ask(client, "adifli/priced", product_ids=[odd, COTTAGE])

    # One such id would fail the whole read with a 400.
    assert [item["exactProductId"] for item in price_reads(api)[0]["items"]] == [
        COTTAGE
    ]
    assert list(answer["result"]) == [COTTAGE]


async def test_a_product_is_priced_once_in_15_minutes(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    client = await searched(hass, api, hass_ws_client, *THREE)
    api.post(PRICED_URL, json=priced_answer(a_price(0, "5.90")))

    first = await ask(client, "adifli/priced", product_ids=[COTTAGE])
    again = await ask(client, "adifli/priced", product_ids=[COTTAGE])

    assert first["result"] == again["result"] != {}
    assert len(price_reads(api)) == 1
    # Only the one not priced yet is asked about.
    await ask(client, "adifli/priced", product_ids=[COTTAGE, CUCUMBERS])
    assert [item["exactProductId"] for item in price_reads(api)[1]["items"]] == [
        CUCUMBERS
    ]

    freezer.tick(timedelta(minutes=15))
    later = await hass_ws_client(hass)
    await ask(later, "adifli/priced", product_ids=[COTTAGE])
    assert len(price_reads(api)) == 3


async def test_without_my_branch_nothing_is_priced_and_nothing_is_asked(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    api.clear_requests()
    api.get(LIST_URL, json=fixture("list"))
    api.get(PRICES_URL, json={**fixture("prices"), "myBranch": None})
    await setup(hass, entry)
    client = await searched(hass, api, hass_ws_client, *THREE)
    api.post(PRICED_URL, json=priced_answer(a_price(0, "5.90")))

    answer = await ask(client, "adifli/priced", product_ids=THREE_IDS)

    assert answer["result"] == {}
    assert not price_reads(api)


async def test_a_server_that_does_not_price_for_home_assistant_is_asked_once_a_day(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    client = await searched(hass, api, hass_ws_client, *THREE)
    api.post(PRICED_URL, status=403, json=NOT_FOR_HA)

    for _ in range(3):
        answer = await ask(client, "adifli/priced", product_ids=THREE_IDS)
        # As v0.6: the results simply have no prices.
        assert answer["success"]
        assert answer["result"] == {}
    assert len(price_reads(api)) == 1

    # A day on a websocket's login has ended: the card's side is asked.
    freezer.tick(timedelta(hours=23, minutes=59))
    assert await entry.runtime_data.priced(LIST_ID, THREE_IDS) == {}
    assert len(price_reads(api)) == 1
    freezer.tick(timedelta(minutes=1))
    assert await entry.runtime_data.priced(LIST_ID, THREE_IDS) == {}
    assert len(price_reads(api)) == 2


async def test_a_reload_asks_a_server_that_did_not_price_again(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await searched(hass, api, hass_ws_client, *THREE)
    api.post(PRICED_URL, status=403, json=NOT_FOR_HA)
    await ask(client, "adifli/priced", product_ids=THREE_IDS)

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await ask(client, "adifli/search", text="קוטג"))["success"]
    await ask(client, "adifli/priced", product_ids=THREE_IDS)

    assert len(price_reads(api)) == 2


@pytest.mark.parametrize(
    "refused",
    [
        {"status": 403, "json": {"error": "customer_role_required"}},
        {"status": 400, "json": {"error": "my_branch_not_offered"}},
        {"status": 503, "json": {"error": "comparison_unavailable"}},
    ],
    ids=["another 403", "branch not offered", "503"],
)
async def test_a_price_read_refused_another_way_says_nothing_and_is_asked_again(
    hass: HomeAssistant, api, entry, hass_ws_client, refused
) -> None:
    await setup(hass, entry)
    client = await searched(hass, api, hass_ws_client, *THREE)
    api.post(PRICED_URL, **refused)

    for _ in range(2):
        answer = await ask(client, "adifli/priced", product_ids=THREE_IDS)
        assert answer["success"]
        assert answer["result"] == {}

    assert len(price_reads(api)) == 2
    assert entry.runtime_data.allows("prices")


async def test_a_429_stops_the_price_reads_for_15_minutes(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    client = await searched(hass, api, hass_ws_client, *THREE)
    api.post(PRICED_URL, status=429, json={"error": "list_pricing_rate_limited"})

    for _ in range(2):
        assert (await ask(client, "adifli/priced", product_ids=THREE_IDS))[
            "result"
        ] == {}
    assert len(price_reads(api)) == 1
    assert entry.runtime_data.allows("prices")

    freezer.tick(timedelta(minutes=14, seconds=59))
    soon = await hass_ws_client(hass)
    await ask(soon, "adifli/priced", product_ids=THREE_IDS)
    assert len(price_reads(api)) == 1
    freezer.tick(timedelta(seconds=1))
    later = await hass_ws_client(hass)
    await ask(later, "adifli/priced", product_ids=THREE_IDS)
    assert len(price_reads(api)) == 2


async def test_at_most_60_price_reads_in_15_minutes(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    ids = [f"gtin:72900000{number:05d}:each" for number in range(62)]
    for product_id in ids:
        entry.runtime_data.found[product_id] = suggestion(product_id, "מוצר")
    api.post(PRICED_URL, json=priced_answer(a_price(0, "5.90")))

    for product_id in ids[:61]:
        answer = await ask(client, "adifli/priced", product_ids=[product_id])

    assert len(price_reads(api)) == 60
    assert answer["result"] == {}
    # What was read before the limit is still told.
    assert (await ask(client, "adifli/priced", product_ids=[ids[0]]))["result"]

    freezer.tick(timedelta(minutes=15))
    later = await hass_ws_client(hass)
    assert (await ask(later, "adifli/priced", product_ids=[ids[61]]))["result"]
    assert len(price_reads(api)) == 61


async def test_a_price_read_on_an_ended_connection_asks_to_reconnect(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await searched(hass, api, hass_ws_client, *THREE)
    api.post(PRICED_URL, status=401)

    answer = await ask(client, "adifli/priced", product_ids=THREE_IDS)

    assert answer["error"]["translation_key"] == "connection_ended"
    assert entry.async_get_active_flows(hass, {SOURCE_REAUTH})


async def test_a_user_who_may_only_look_gets_no_prices_of_products(
    hass: HomeAssistant, api, entry, hass_ws_client, hass_read_only_access_token
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass, hass_read_only_access_token)

    answer = await ask(client, "adifli/priced", product_ids=THREE_IDS)

    assert answer["error"]["code"] == "unauthorized"
    assert not price_reads(api)


# ---- typing: the suggestions ----


def suggestion_reads(api) -> list[dict]:
    """The query of each suggestions read."""
    return [
        dict(call[1].query)
        for call in api.mock_calls
        if str(call[1]).startswith(SUGGESTIONS_URL)
    ]


def suggestions_answer(api, text: str, branch: str | None = MY_BRANCH, **answer):
    api.get(
        SUGGESTIONS_URL,
        params={"q": text, **({"branchId": branch} if branch else {})},
        **answer,
    )


async def test_typing_asks_the_suggestions_of_my_branch_and_not_the_search(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    suggestions_answer(
        api,
        "קוטג",
        json={"products": [suggestion(COTTAGE, "קוטג' 5%", imageUrl=PICTURE)]},
    )
    api.post(RESOLVE_URL, json=found(suggestion(CUCUMBERS, "מלפפונים")))

    typed = await ask(client, "adifli/search", text=" קוטג ", typing=True)

    assert suggestion_reads(api) == [{"q": "קוטג", "branchId": MY_BRANCH}]
    assert not searches(api)
    assert typed["result"] == {
        "products": [
            {
                "id": COTTAGE,
                "name": "קוטג' 5%",
                "brand": None,
                "size": None,
                "image": PICTURE,
                "by_weight": False,
                "on_list": False,
            }
        ],
        # Enter on these words still has the full search to ask.
        "full": False,
    }
    # What the typing found can be tapped.
    assert COTTAGE in entry.runtime_data.found

    entered = await ask(client, "adifli/search", text="קוטג")

    assert len(suggestion_reads(api)) == 1
    assert searches(api) == [{"text": "קוטג", "branchId": MY_BRANCH}]
    assert entered["result"]["full"] is True
    assert entered["result"]["products"][0]["id"] == CUCUMBERS


async def test_typing_on_a_server_without_suggestions_searches_as_before(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    suggestions_answer(api, "קוטג", status=403, json=NOT_FOR_HA)
    api.post(RESOLVE_URL, json=found(suggestion(COTTAGE, "קוטג' 5%")))

    for _ in range(2):
        typed = await ask(client, "adifli/search", text="קוטג", typing=True)
        # As v0.6: the search answered, in the same question.
        assert typed["result"]["products"][0]["id"] == COTTAGE
        assert typed["result"]["full"] is True

    assert len(suggestion_reads(api)) == 1
    assert searches(api) == [{"text": "קוטג", "branchId": MY_BRANCH}] * 2

    coordinator = entry.runtime_data
    freezer.tick(timedelta(hours=23, minutes=59))
    assert await coordinator.suggest(LIST_ID, "קוטג") is None
    assert len(suggestion_reads(api)) == 1
    freezer.tick(timedelta(minutes=1))
    assert await coordinator.suggest(LIST_ID, "קוטג") is None
    assert len(suggestion_reads(api)) == 2


async def test_a_reload_asks_a_server_without_suggestions_again(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    suggestions_answer(api, "קוטג", status=403, json=NOT_FOR_HA)
    api.post(RESOLVE_URL, json=found())
    await ask(client, "adifli/search", text="קוטג", typing=True)

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await ask(client, "adifli/search", text="קוטג", typing=True)

    assert len(suggestion_reads(api)) == 2


@pytest.mark.parametrize(
    "refused",
    [
        {"status": 403, "json": {"error": "customer_role_required"}},
        {"status": 400, "json": {"error": "invalid_request"}},
    ],
    ids=["another 403", "an unknown branch"],
)
async def test_suggestions_my_branch_is_refused_for_come_from_all_the_catalog(
    hass: HomeAssistant, api, entry, hass_ws_client, refused
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    suggestions_answer(api, "קוטג", **refused)
    suggestions_answer(
        api, "קוטג", None, json={"products": [suggestion(COTTAGE, "קוטג' 5%")]}
    )
    api.post(RESOLVE_URL, json=found())

    typed = await ask(client, "adifli/search", text="קוטג", typing=True)

    assert suggestion_reads(api) == [
        {"q": "קוטג", "branchId": MY_BRANCH},
        {"q": "קוטג"},
    ]
    assert typed["result"]["products"][0]["id"] == COTTAGE
    assert typed["result"]["full"] is False
    assert not searches(api)
    assert entry.runtime_data.allows("suggestions")


@pytest.mark.parametrize(
    ("status", "error"), [(429, "rate_limited"), (503, "catalog_unavailable")]
)
async def test_suggestions_that_do_not_answer_fail_the_typing_and_stay_open(
    hass: HomeAssistant, api, entry, hass_ws_client, status, error
) -> None:
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    suggestions_answer(api, "קוטג", status=status, json={"error": error})
    api.post(RESOLVE_URL, json=found(suggestion(COTTAGE, "קוטג' 5%")))

    for _ in range(2):
        typed = await ask(client, "adifli/search", text="קוטג", typing=True)
        assert typed["error"]["translation_key"] == "cannot_connect"

    # Not the paid search in their place, and they are asked again.
    assert not searches(api)
    assert len(suggestion_reads(api)) == 2


async def test_without_my_branch_the_typing_asks_all_the_catalog(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    api.clear_requests()
    api.get(LIST_URL, json=fixture("list"))
    api.get(PRICES_URL, json={**fixture("prices"), "myBranch": None})
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    suggestions_answer(api, "קוטג", None, json={"products": []})

    typed = await ask(client, "adifli/search", text="קוטג", typing=True)

    assert suggestion_reads(api) == [{"q": "קוטג"}]
    assert typed["result"] == {"products": [], "full": False}


# ---- pictures and product types: one catalog read per list ----


def of_catalog(product_id: str, **fields) -> dict:
    """A product of `listCatalogProductsWithPicturesResponseSchema`."""
    return {
        "exactProductId": product_id,
        "nameHe": "מוצר",
        "conceptHe": None,
        "imageUrl": None,
        **fields,
    }


def catalog_reads(api) -> int:
    return sum(1 for call in api.mock_calls if str(call[1]) == CATALOG_URL)


async def looked(hass: HomeAssistant) -> None:
    """Let a round of barcode searches, if one started, run to its end."""
    with patch.object(images, "APART", 0):
        await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.pictures
async def test_the_pictures_come_in_one_read_and_no_barcode_is_searched(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    api.catalog = [
        of_catalog(MILK_PRODUCT, imageUrl=PICTURE),
        of_catalog(TOMATOES_PRODUCT, imageUrl="http://not.safe/x.jpg"),
        of_catalog(COFFEE_PRODUCT),
    ]
    api.post(RESOLVE_URL, json=found())

    await setup(hass, entry)
    await looked(hass)

    assert catalog_reads(api) == 1
    assert not searches(api)
    shown = by_id(await subscribed(await hass_ws_client(hass)))
    assert shown[MILK]["image"] == PICTURE
    assert shown[TOMATOES]["image"] is None
    assert shown[COFFEE]["image"] is None
    # Kept on the disk, as the pictures of the barcode searches are.
    assert entry.runtime_data.images.of(MILK_PRODUCT) == PICTURE


@pytest.mark.pictures
async def test_the_catalog_is_read_every_15_minutes_and_when_the_products_change(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer: FrozenDateTimeFactory
) -> None:
    api.catalog = [of_catalog(MILK_PRODUCT)]
    await setup(hass, entry)

    for _ in range(14):
        await tick(hass, freezer)
    assert catalog_reads(api) == 1
    await tick(hass, freezer)
    assert catalog_reads(api) == 2

    # Another amount is the same products: no read.
    changed = items()
    changed[0]["quantity"] = 5
    adifli_has(api, changed)
    await tick(hass, freezer)
    assert catalog_reads(api) == 0

    # A new product is read about at once, and its picture shows.
    api.catalog = [of_catalog(COTTAGE, imageUrl=PICTURE)]
    adifli_has(
        api,
        [
            *changed,
            {**changed[0], "id": NEW_ITEM, "exactProductId": COTTAGE},
        ],
    )
    await tick(hass, freezer)
    await looked(hass)

    assert catalog_reads(api) == 1
    assert not searches(api)
    shown = by_id(await subscribed(await hass_ws_client(hass)))
    assert shown[NEW_ITEM]["image"] == PICTURE


@pytest.mark.pictures
async def test_a_server_without_the_catalog_read_gets_barcode_searches_as_before(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer: FrozenDateTimeFactory
) -> None:
    api.post(RESOLVE_URL, json=found(suggestion(MILK_PRODUCT, "חלב", imageUrl=PICTURE)))

    with patch.object(images, "APART", 0):
        await setup(hass, entry)
        await looked(hass)

    # Asked once; then as v0.6: each product by its barcode.
    assert catalog_reads(api) == 1
    assert len(searches(api)) == 3
    shown = by_id(await subscribed(await hass_ws_client(hass)))
    assert shown[MILK]["image"] == PICTURE

    # Not asked again for a day, also when the products change.
    adifli_has(api, items()[:2])
    api.post(RESOLVE_URL, json=found())
    for _ in range(20):
        await tick(hass, freezer)
    await tick(hass, freezer, hours=23, minutes=39)
    assert catalog_reads(api) == 0
    await tick(hass, freezer)
    assert catalog_reads(api) == 1

    # A reload asks at once.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert catalog_reads(api) == 2


@pytest.mark.pictures
@pytest.mark.parametrize("status", [403, 429, 503, 404])
async def test_a_catalog_read_that_fails_another_way_fails_no_poll_and_closes_nothing(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory, status
) -> None:
    api.catalog = status
    api.post(RESOLVE_URL, json=found())

    await setup(hass, entry)
    await looked(hass)

    coordinator = entry.runtime_data
    assert coordinator.last_update_success
    assert coordinator.allows("pictures")
    # The barcode searches are for a server that has no catalog read.
    assert not searches(api)
    assert hass.states.get(TODO).state == "3"

    # It waits for the next quarter of an hour, then it is asked again.
    for _ in range(14):
        await tick(hass, freezer)
    assert catalog_reads(api) == 1
    api.catalog = [of_catalog(MILK_PRODUCT, imageUrl=PICTURE)]
    await tick(hass, freezer)
    assert catalog_reads(api) == 2
    assert coordinator.images.of(MILK_PRODUCT) == PICTURE


async def test_a_picture_a_search_gave_stays_when_the_catalog_has_none(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    api.catalog = [of_catalog(MILK_PRODUCT)]
    await setup(hass, entry)
    await entry.runtime_data.images.keep(MILK_PRODUCT, PICTURE)

    await tick(hass, freezer, minutes=15)

    assert catalog_reads(api) == 2
    assert entry.runtime_data.images.of(MILK_PRODUCT) == PICTURE


async def test_what_a_product_is_decides_its_aisle_before_its_name(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    api.catalog = [
        # "עגבניות" by its name is fruit and vegetables.
        of_catalog(TOMATOES_PRODUCT, conceptHe="יוגורט"),
        # A type no aisle knows leaves the name to decide.
        of_catalog(MILK_PRODUCT, conceptHe="דבר מה"),
        of_catalog(COFFEE_PRODUCT),
    ]
    await setup(hass, entry)

    shown = by_id(await subscribed(await hass_ws_client(hass)))

    assert shown[TOMATOES]["aisle"] == "dairy"
    assert shown[MILK]["aisle"] == "dairy"
    assert shown[COFFEE]["aisle"] == "pantry"


async def test_on_a_server_without_the_catalog_read_the_aisles_are_by_name(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await setup(hass, entry)

    shown = by_id(await subscribed(await hass_ws_client(hass)))

    assert shown[TOMATOES]["aisle"] == "produce"


async def test_a_list_with_no_catalog_product_asks_the_catalog_nothing(
    hass: HomeAssistant, api, entry
) -> None:
    adifli_has(api, [items()[2]])

    await setup(hass, entry)

    assert catalog_reads(api) == 0


async def test_a_list_emptied_of_products_stops_taking_their_pictures(
    hass: HomeAssistant, api, entry, hass_storage, freezer: FrozenDateTimeFactory
) -> None:
    api.catalog = [of_catalog(MILK_PRODUCT, imageUrl=PICTURE)]
    await setup(hass, entry)
    pictures = entry.runtime_data.images
    assert pictures.of(MILK_PRODUCT) == PICTURE

    # The bought items are cleared: only the candles, in words, are left.
    adifli_has(api, [items()[2]])
    reads = catalog_reads(api)
    with patch.object(pictures, "_save", wraps=pictures._save) as saved:
        for _ in range(12):
            await tick(hass, freezer)

    # Forgotten once, and not taken again from the catalog as it was last
    # read, round after round.
    assert saved.call_count == 1
    assert pictures.of(MILK_PRODUCT) is None
    assert entry.runtime_data.catalog() == {}
    assert catalog_reads(api) == reads


async def test_a_product_removed_while_the_catalog_cannot_be_read_is_forgotten_once(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    api.catalog = [
        of_catalog(MILK_PRODUCT, imageUrl=PICTURE),
        of_catalog(TOMATOES_PRODUCT, imageUrl=PICTURE),
    ]
    await setup(hass, entry)
    pictures = entry.runtime_data.images

    api.catalog = 503
    adifli_has(api, [item for item in items() if item["id"] != MILK])
    with patch.object(pictures, "_save", wraps=pictures._save) as saved:
        for _ in range(8):
            await tick(hass, freezer)

    assert saved.call_count == 1
    assert pictures.of(MILK_PRODUCT) is None
    assert pictures.of(TOMATOES_PRODUCT) == PICTURE


# ---- price alerts: a bell on a row ----

HOME = (32.0853, 34.7818)
BELL = "d4000000-0000-4000-8000-000000000077"


def set_here(product_id: str = MILK_PRODUCT, **fields) -> dict:
    """An alert as the server keeps one set from Home Assistant: around a
    place that is no saved location, at the server's one-tap target."""
    return {
        **phone_alert(None),
        "id": BELL,
        "exactProductId": product_id,
        "productName": "חלב 3% 1 ליטר",
        "targetPriceAgorot": 540,
        "area": {
            "source": "device",
            "latitude": HOME[0],
            "longitude": HOME[1],
            "radiusMeters": 5000,
            "branchCount": 6,
        },
        "inAppOnly": True,
        **fields,
    }


def takes_alerts(api, *, during=None) -> None:
    """The server sets the alert it is asked for, and lists it from then."""

    async def create(method, url, data):
        if during:
            await during()
        api.alerts = [*api.alerts, set_here(data["exactProductId"])]
        return AiohttpClientMockResponse(
            method,
            url,
            status=201,
            json={"alert": api.alerts[-1], "plan": "free", "used": 1, "limit": 5},
        )

    api.post(ALERTS_URL, side_effect=create)


def alert_reads(api) -> int:
    return sum(
        1 for call in api.mock_calls if call[0] == "GET" and str(call[1]) == ALERTS_URL
    )


async def with_bells(hass: HomeAssistant, api, entry) -> None:
    """Set up against a server with ticket 311, in a home that has a place."""
    hass.config.latitude, hass.config.longitude = HOME
    if api.catalog is None:
        api.catalog = [of_catalog(MILK_PRODUCT)]
    await setup(hass, entry)


async def bell(client, item_id: str = MILK, on: bool = True) -> dict:
    return await ask(client, "adifli/alert", item_id=item_id, on=on)


async def bell_and_view(client, on: bool = True) -> tuple[dict, dict]:
    """The answer to a tap on the milk's bell, and the view a subscribed
    card got with it: the view is read again before the answer goes out."""
    shown = await bell(client, MILK, on)
    answer = await client.receive_json()
    return answer, shown["event"]["view"]


async def test_a_bell_sets_an_alert_around_the_home_with_no_target_and_shows_at_once(
    hass: HomeAssistant, api, entry, hass_ws_client, hass_storage
) -> None:
    await with_bells(hass, api, entry)
    client = await hass_ws_client(hass)
    shown = await subscribed(client)
    assert shown["alerts"] is True
    assert all(item["alert"] is None for item in shown["items"])
    takes_alerts(api)
    reads = alert_reads(api)

    answer, shown = await bell_and_view(client)

    assert answer["success"]
    assert writes(api) == [
        (
            "POST",
            ALERTS_URL,
            {
                "exactProductId": MILK_PRODUCT,
                "productName": "חלב 3% 1 ליטר",
                "area": {"source": "device", "latitude": HOME[0], "longitude": HOME[1]},
                "inAppOnly": True,
            },
        )
    ]
    # Read again at once, not 15 minutes later.
    assert alert_reads(api) == reads + 1
    assert by_id(shown)[MILK]["alert"] == {"id": BELL, "target": "5.40", "ours": True}
    assert by_id(shown)[TOMATOES]["alert"] is None
    stored = hass_storage[f"adifli.{entry.entry_id}.habits"]["data"]
    assert stored["alerts"] == [BELL]

    # Set already: a second tap asks Adifli for nothing.
    assert (await bell(client))["success"]
    assert len(writes(api)) == 1


@pytest.mark.parametrize("gone", [204, 404])
async def test_a_bell_tapped_again_removes_the_alert_set_from_here(
    hass: HomeAssistant, api, entry, hass_ws_client, hass_storage, gone
) -> None:
    await with_bells(hass, api, entry)
    client = await hass_ws_client(hass)
    await subscribed(client)
    takes_alerts(api)
    await bell_and_view(client)

    async def remove(method, url, data):
        api.alerts = []
        body = {"json": {"error": "price_alert_not_found"}} if gone == 404 else {}
        return AiohttpClientMockResponse(method, url, status=gone, **body)

    api.delete(f"{ALERTS_URL}/{BELL}", side_effect=remove)
    reads = alert_reads(api)

    answer, shown = await bell_and_view(client, on=False)

    assert answer["success"]
    assert writes(api)[-1][:2] == ("DELETE", f"{ALERTS_URL}/{BELL}")
    assert alert_reads(api) == reads + 1
    assert by_id(shown)[MILK]["alert"] is None
    # Forgotten with the alert.
    assert hass_storage[f"adifli.{entry.entry_id}.habits"]["data"]["alerts"] == []

    # Not set: a tap to remove asks Adifli for nothing.
    assert (await bell(client, on=False))["success"]
    assert len(writes(api)) == 2


async def test_an_alert_set_on_the_phone_shows_and_is_not_removed_from_here(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    api.alerts = [phone_alert(None)]
    await with_bells(hass, api, entry)
    client = await hass_ws_client(hass)

    shown = by_id(await subscribed(client))
    assert shown[COFFEE]["alert"] == {
        "id": phone_alert()["id"],
        "target": "15.00",
        "ours": False,
    }

    answer = await bell(client, COFFEE, on=False)

    assert answer["error"]["translation_key"] == "alert_exists"
    assert not writes(api)


@pytest.mark.parametrize(
    ("status", "code", "key"),
    [
        (409, "price_alert_limit_reached", "alert_limit"),
        (409, "price_alert_exists", "alert_exists"),
        (422, "price_alert_target_required", "alert_no_price"),
        (400, "invalid_request", "refused"),
        (403, "customer_role_required", "refused"),
        (503, "catalog_unavailable", "cannot_connect"),
    ],
)
async def test_an_alert_adifli_refuses_says_why_and_the_bell_stays(
    hass: HomeAssistant, api, entry, hass_ws_client, status, code, key
) -> None:
    await with_bells(hass, api, entry)
    client = await hass_ws_client(hass)
    await subscribed(client)
    api.post(ALERTS_URL, status=status, json={"error": code})
    reads = alert_reads(api)

    answer = await bell(client)

    assert answer["error"]["translation_key"] == key
    assert answer["error"]["translation_domain"] == "adifli"
    # Read again all the same: an alert set in the app meanwhile shows.
    assert alert_reads(api) == reads + 1
    assert entry.runtime_data.allows("alerts")
    assert (await subscribed(await hass_ws_client(hass)))["alerts"] is True


async def test_a_home_with_no_place_sets_no_alert_and_sends_nothing(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await with_bells(hass, api, entry)
    hass.config.latitude = hass.config.longitude = 0
    client = await hass_ws_client(hass)
    takes_alerts(api)

    answer = await bell(client)

    assert answer["error"]["translation_key"] == "no_home"
    assert not writes(api)


async def test_a_server_that_takes_no_alerts_from_home_assistant_loses_its_bells(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await with_bells(hass, api, entry)
    client = await hass_ws_client(hass)
    await subscribed(client)
    api.post(ALERTS_URL, status=403, json=NOT_FOR_HA)

    answer, shown = await bell_and_view(client)

    assert answer["error"]["translation_key"] == "refused"
    assert shown["alerts"] is False
    # Not asked again that day.
    assert (await bell(client))["error"]["translation_key"] == "refused"
    assert len(writes(api)) == 1
    # After a reload it is.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await subscribed(await hass_ws_client(hass)))["alerts"] is True


async def test_a_server_without_the_ticket_shows_no_bell_and_gets_no_place(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    hass.config.latitude, hass.config.longitude = HOME
    api.alerts = [phone_alert(None)]
    await setup(hass, entry)
    client = await hass_ws_client(hass)

    shown = await subscribed(client)
    assert shown["alerts"] is False
    assert all(item["alert"] is None for item in shown["items"])

    answer = await bell(client)

    assert answer["error"]["translation_key"] == "refused"
    assert not writes(api)


async def test_a_bell_needs_a_catalog_read_answered_and_not_refused_since(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    hass.config.latitude, hass.config.longitude = HOME
    # The catalog read fails another way: nothing says yet that this server
    # takes alerts from Home Assistant.
    api.catalog = 503
    await setup(hass, entry)
    coordinator = entry.runtime_data
    assert coordinator.allows("pictures")
    assert (await subscribed(await hass_ws_client(hass)))["alerts"] is False

    # Answered once: bells.
    api.catalog = [of_catalog(MILK_PRODUCT)]
    coordinator._catalogs.clear()
    await coordinator.async_refresh()
    assert (await subscribed(await hass_ws_client(hass)))["alerts"] is True

    # Refused later (the server was rolled back): no bells again.
    api.catalog = None
    coordinator._catalogs.clear()
    await coordinator.async_refresh()
    assert not coordinator.allows("pictures")
    assert (await subscribed(await hass_ws_client(hass)))["alerts"] is False


async def test_a_product_no_price_read_named_gets_no_alert(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    hass.config.latitude, hass.config.longitude = HOME
    api.catalog = [of_catalog(MILK_PRODUCT)]
    api.clear_requests()
    api.get(LIST_URL, json=fixture("list"))
    api.get(PRICES_URL, status=503)
    await setup(hass, entry)
    takes_alerts(api)

    # Its id would be the alert's name on the phone.
    answer = await bell(await hass_ws_client(hass))

    assert answer["error"]["translation_key"] == "refused"
    assert not writes(api)


async def test_a_read_during_the_write_that_misses_the_new_alert_leaves_it_ours(
    hass: HomeAssistant, api, entry, hass_ws_client, hass_storage
) -> None:
    await with_bells(hass, api, entry)
    client = await hass_ws_client(hass)
    coordinator = entry.runtime_data

    async def create(method, url, data):
        return AiohttpClientMockResponse(
            method,
            url,
            status=201,
            json={"alert": set_here(), "plan": "free", "used": 1, "limit": 5},
        )

    # The server's list is a moment behind: the read after the write does
    # not name the new alert yet.
    api.post(ALERTS_URL, side_effect=create)
    assert (await bell(client))["success"]
    assert hass_storage[f"adifli.{entry.entry_id}.habits"]["data"]["alerts"] == [BELL]

    api.alerts = [set_here()]
    coordinator.alerts_changed()
    await coordinator.async_refresh()
    shown = by_id(await subscribed(await hass_ws_client(hass)))
    assert shown[MILK]["alert"]["ours"] is True


async def test_only_a_product_still_to_buy_can_have_an_alert(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await with_bells(hass, api, entry)
    client = await hass_ws_client(hass)
    takes_alerts(api)

    # Free text; and an item that is not on the list.
    assert (await bell(client, CANDLES))["error"]["translation_key"] == "refused"
    assert (await bell(client, NEW_ITEM))["error"]["translation_key"] == "item_gone"
    assert not writes(api)

    # A ticked product shows no alert, though its product has one.
    api.alerts = [set_here()]
    ticked = items()
    ticked[0]["done"] = True
    adifli_has(api, ticked)
    await entry.runtime_data.async_refresh()
    entry.runtime_data.alerts_changed()
    await entry.runtime_data.async_refresh()
    shown = by_id(await subscribed(client))
    assert shown[MILK]["alert"] is None


async def test_an_alert_set_from_here_is_still_ours_after_a_restart(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await with_bells(hass, api, entry)
    client = await hass_ws_client(hass)
    takes_alerts(api)
    await bell(client)

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    shown = by_id(await subscribed(await hass_ws_client(hass)))
    assert shown[MILK]["alert"]["ours"] is True


async def test_a_poll_while_adifli_sets_the_alert_does_not_make_it_the_phones(
    hass: HomeAssistant, api, entry, hass_ws_client
) -> None:
    await with_bells(hass, api, entry)
    client = await hass_ws_client(hass)
    coordinator = entry.runtime_data

    async def a_poll() -> None:
        # It reads the alerts as they were: without the new one.
        coordinator.alerts_changed()
        await coordinator.async_refresh()

    takes_alerts(api, during=a_poll)

    assert (await bell(client))["success"]

    shown = by_id(await subscribed(client))
    assert shown[MILK]["alert"] == {"id": BELL, "target": "5.40", "ours": True}


async def test_an_alert_set_from_here_is_read_poll_after_poll_and_fires_when_met(
    hass: HomeAssistant, api, entry, hass_ws_client, freezer: FrozenDateTimeFactory
) -> None:
    api.alerts = [set_here()]
    await with_bells(hass, api, entry)
    met = {
        "priceAgorot": 520,
        "branchId": "rami-levy-bnei-brak",
        "at": "2026-12-08T06:00:00.000Z",
    }
    # An area with fewer keys than a saved location's fails no poll.
    area = {"source": "device", "latitude": HOME[0], "longitude": HOME[1]}
    api.alerts = [set_here(area=area)]
    await tick(hass, freezer, minutes=15)
    assert entry.runtime_data.last_update_success

    api.alerts = [set_here(area=area, met=met, state="met")]
    await tick(hass, freezer, minutes=15)

    assert entry.runtime_data.last_update_success
    fired = hass.states.get("event.adifli_price_alert")
    assert fired.attributes["event_type"] == "met"
    assert fired.attributes["target"] == "5.40"
