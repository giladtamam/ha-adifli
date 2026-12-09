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

from custom_components.adifli import images
from custom_components.adifli.api import (
    AdifliClient,
    AdifliError,
    Forbidden,
    RateLimited,
    Unavailable,
)
from custom_components.adifli.const import API_URL

from .conftest import CATALOG_URL, LIST_ID, LIST_URL, PRICES_URL, TOKEN, fixture
from .test_card import (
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
)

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
