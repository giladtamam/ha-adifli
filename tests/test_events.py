"""The events automations act on: a promotion started, an alert was met."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components import automation
from homeassistant.components.blueprint import models
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.setup import async_setup_component
from homeassistant.util import yaml as yaml_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.adifli.const import (
    CONF_ACCOUNT_ID,
    CONF_HOUSEHOLD_ID,
    CONF_LIST_ID,
    CONF_LISTS,
    DOMAIN,
)

from .conftest import (
    ACCOUNT_ID,
    ALERTS_URL,
    API_URL,
    HOUSEHOLD_ID,
    LIST_ID,
    LIST_URL,
    PRICES_URL,
    TOKEN,
    fixture,
)

PROMOTION = "event.qnyvt_lshbv_new_promotion"
ALERT = "event.adifli_price_alert"
BLUEPRINT = (
    Path(__file__).parent.parent / "blueprints" / "automation" / "adifli/notify.yaml"
)

MILK = "a1000000-0000-4000-8000-000000000001"
TOMATOES = "a1000000-0000-4000-8000-000000000002"
COFFEE = "a1000000-0000-4000-8000-000000000004"
NEW = "a1000000-0000-4000-8000-000000000009"
MILK_DEAL = "osher-ad:segula:8841"
ALERT_ID = "d4000000-0000-4000-8000-000000000001"


def promotion(promotion_id: str, text: str = "מבצע", **fields) -> dict:
    return {
        **fixture("prices")["items"][0]["myBranch"]["promotion"],
        "promotionId": promotion_id,
        "description": text,
        **fields,
    }


def prices(promotions: dict[str, dict], **fields) -> dict:
    """The price read with exactly these promotions, by item id."""
    read = fixture("prices")
    for item in read["items"]:
        if item["itemId"] in promotions and not item["myBranch"]:
            # The coffee, which the fixture's My Branch does not sell.
            item["myBranch"] = {**read["items"][0]["myBranch"]}
            item["unpricedReason"] = None
        if item["myBranch"]:
            item["myBranch"]["promotion"] = promotions.get(item["itemId"])
    return {**read, **fields}


def my_branch(branch_id: str = "osher-ad-segula", status: str = "current") -> dict:
    branch = fixture("prices")["myBranch"]
    return {"branch": {**branch["branch"], "id": branch_id}, "status": status}


def the_list(**changes: dict) -> dict:
    """The list, with fields changed by item id."""
    current = fixture("list")
    return {
        **current,
        "items": [{**item, **changes.get(item["id"], {})} for item in current["items"]],
    }


def adifli_has(api, list_read: dict, price_read: dict | int) -> None:
    api.clear_requests()
    api.get(LIST_URL, json=list_read)
    if isinstance(price_read, int):
        api.get(PRICES_URL, status=price_read)
    else:
        api.get(PRICES_URL, json=price_read)


def alert(at: str | None = "2026-12-07T06:00:00.000Z", **fields) -> dict:
    return {
        "id": ALERT_ID,
        "exactProductId": "gtin:7290000000053:each",
        "productName": "קפה נמס 200 גרם",
        "pricingUnit": "each",
        "targetPriceAgorot": 1500,
        "state": "met" if at else "watching",
        "pausedBy": None,
        "area": {
            "source": "saved_location",
            "savedLocationId": "e5000000-0000-4000-8000-000000000001",
            "label": "בית",
            "latitude": 32.09,
            "longitude": 34.88,
            "radiusMeters": 5000,
            "branchCount": 6,
        },
        "met": {"priceAgorot": 1290, "branchId": "rami-levy-bnei-brak", "at": at}
        if at
        else None,
        "currentBest": {
            "priceAgorot": 1290,
            "branchId": "rami-levy-bnei-brak",
            "chainName": "רמי לוי",
            "branchName": "בני ברק",
            "priceUpdatedAt": "2026-12-07T05:30:00.000Z",
        },
        "inAppOnly": False,
        "createdAt": "2026-12-01T10:00:00.000Z",
        "updatedAt": "2026-12-01T10:00:00.000Z",
        **fields,
    }


LATER = "2026-12-08T06:00:00.000Z"


@pytest.fixture
def told(hass: HomeAssistant) -> list[tuple[str, dict]]:
    """Every event of the two entities, as automations see them."""
    seen: list[tuple[str, dict]] = []

    @callback
    def record(event) -> None:
        state = event.data["new_state"]
        old = event.data["old_state"]
        if state is None or state.state in ("unknown", "unavailable"):
            return
        # An entity restored after a reload shows its last event again;
        # automations leave that out the same way (the blueprint).
        if old is None or old.state == "unavailable":
            return
        attributes = dict(state.attributes)
        attributes.pop("event_types", None)
        attributes.pop("friendly_name", None)
        seen.append((state.entity_id, attributes))

    async_track_state_change_event(hass, [PROMOTION, ALERT], record)
    return seen


async def setup(hass: HomeAssistant, entry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def next_price_read(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def restart(hass: HomeAssistant, entry) -> None:
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


@contextmanager
def the_blueprint():
    load = models.DomainBlueprints._load_blueprint

    def from_the_repo(self, path):
        if path != "adifli/notify.yaml":
            return load(self, path)
        return models.Blueprint(
            yaml_util.load_yaml(BLUEPRINT),
            expected_domain=self.domain,
            path=path,
            schema=automation.config.AUTOMATION_BLUEPRINT_SCHEMA,
        )

    with patch.object(models.DomainBlueprints, "_load_blueprint", from_the_repo):
        yield


async def notifying(hass: HomeAssistant) -> list:
    """An automation made from the blueprint; its messages, as they come."""
    calls = async_mock_service(hass, "test", "notify")
    with the_blueprint():
        assert await async_setup_component(
            hass,
            "automation",
            {
                "automation": {
                    "use_blueprint": {
                        "path": "adifli/notify.yaml",
                        "input": {
                            "events": [PROMOTION, ALERT],
                            "actions": [
                                {
                                    "action": "test.notify",
                                    "data": {"message": "{{ message }}"},
                                }
                            ],
                        },
                    }
                }
            },
        )
    await hass.async_block_till_done()
    return calls


def messages(calls: list) -> list[str]:
    return [call.data["message"] for call in calls]


async def test_what_is_there_when_adifli_is_connected_is_not_news(
    hass: HomeAssistant, api, entry, told
) -> None:
    api.alerts = [alert()]

    await setup(hass, entry)

    assert told == []
    assert hass.states.get(PROMOTION).state == "unknown"
    assert hass.states.get(ALERT).state == "unknown"


async def test_a_promotion_that_starts_fires_once(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    adifli_has(
        api,
        the_list(),
        prices(
            {
                MILK: promotion(MILK_DEAL),
                COFFEE: promotion(
                    "osher-ad:segula:9000",
                    "1+1",
                    restrictions=[{"kind": "club", "label": "מועדון"}],
                ),
            }
        ),
    )

    await next_price_read(hass, freezer)
    await next_price_read(hass, freezer)

    assert told == [
        (
            PROMOTION,
            {
                "event_type": "started",
                "item": "קפה נמס 200 גרם",
                "promotion": "1+1",
                "ends": "2026-12-12T23:59:00.000+02:00",
                "restricted": True,
                "branch": "פתח תקווה — סגולה",
            },
        )
    ]


async def test_after_a_restart_nothing_fires_again(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    api.alerts = [alert()]
    await setup(hass, entry)
    adifli_has(api, the_list(), prices({COFFEE: promotion("new")}))
    api.alerts = [alert(LATER)]
    await next_price_read(hass, freezer)
    assert len(told) == 2

    await restart(hass, entry)
    await next_price_read(hass, freezer)

    assert len(told) == 2


async def test_news_from_while_home_assistant_was_off_waits_until_it_runs(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory, hass_storage
) -> None:
    await setup(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    stored = repr(hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"])
    calls = await notifying(hass)
    adifli_has(api, the_list(), prices({COFFEE: promotion("new", "1+1")}))

    for state in (CoreState.not_running, CoreState.starting):
        hass.set_state(state)
        if entry.state.recoverable and state is CoreState.not_running:
            await setup(hass, entry)
        await next_price_read(hass, freezer)
        assert told == []
        assert repr(hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]) == stored

    hass.set_state(CoreState.running)
    await next_price_read(hass, freezer)
    await next_price_read(hass, freezer)

    assert [attributes["promotion"] for _, attributes in told] == ["1+1"]
    assert messages(calls) == ["קפה נמס 200 גרם: 1+1"]


async def test_a_ticked_items_promotion_is_not_news_also_once_unticked(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    deal = prices({COFFEE: promotion("new")})
    adifli_has(api, the_list(**{COFFEE: {"done": True}}), deal)
    await next_price_read(hass, freezer)

    adifli_has(api, the_list(), deal)
    await next_price_read(hass, freezer)

    assert told == []


async def test_the_same_product_under_a_new_item_is_not_news(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    replaced = the_list(**{MILK: {"id": NEW}})
    read = prices({MILK: promotion(MILK_DEAL)})
    read["items"][0]["itemId"] = NEW
    adifli_has(api, replaced, read)

    await next_price_read(hass, freezer)

    assert told == []


async def test_a_promotion_gone_for_one_read_and_back_is_not_news_a_new_one_is(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    adifli_has(api, the_list(), prices({}))
    await next_price_read(hass, freezer)
    adifli_has(api, the_list(), prices({MILK: promotion(MILK_DEAL)}))
    await next_price_read(hass, freezer)
    assert told == []

    adifli_has(
        api, the_list(), prices({MILK: promotion("osher-ad:segula:9999", "3 ב-15")})
    )
    await next_price_read(hass, freezer)

    assert [attributes["promotion"] for _, attributes in told] == ["3 ב-15"]


async def test_an_ended_promotion_is_forgotten_only_once_it_is_no_longer_shown(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory, hass_storage
) -> None:
    def remembered() -> list[str]:
        seen = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]["lists"][LIST_ID]
        return list(seen["promotions"])

    await setup(hass, entry)
    key = f"gtin:7290000000008:each/{MILK_DEAL}"
    assert remembered() == [key]

    # Past its end on 12 December, and still shown.
    freezer.move_to("2026-12-20T10:00:00+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert remembered() == [key]

    adifli_has(api, the_list(), prices({}))
    await next_price_read(hass, freezer)

    assert remembered() == []
    assert told == []


async def test_a_new_my_branch_is_a_new_start(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    there = my_branch("rami-levy-bnei-brak")
    adifli_has(
        api,
        the_list(),
        prices({COFFEE: promotion("rami-levy:1")}, myBranch=there),
    )
    await next_price_read(hass, freezer)
    assert told == []

    adifli_has(
        api,
        the_list(),
        prices(
            {COFFEE: promotion("rami-levy:1"), MILK: promotion("rami-levy:2", "2 ב-9")},
            myBranch=there,
        ),
    )
    await next_price_read(hass, freezer)

    assert [attributes["promotion"] for _, attributes in told] == ["2 ב-9"]


@pytest.mark.parametrize("branch", [None, my_branch(status="unavailable")])
async def test_a_read_without_a_current_my_branch_is_no_read(
    hass: HomeAssistant,
    api,
    entry,
    told,
    freezer: FrozenDateTimeFactory,
    hass_storage,
    branch,
) -> None:
    await setup(hass, entry)
    stored = repr(hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"])
    nothing_priced = prices({}, myBranch=branch)
    for item in nothing_priced["items"]:
        item["myBranch"] = None
    adifli_has(api, the_list(), nothing_priced)
    await next_price_read(hass, freezer)
    assert repr(hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]) == stored

    adifli_has(api, the_list(), prices({MILK: promotion(MILK_DEAL)}))
    await next_price_read(hass, freezer)

    assert told == []


async def test_an_item_added_while_my_branch_has_no_current_prices_is_not_news(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    without_coffee = the_list()
    without_coffee["items"] = without_coffee["items"][:3]
    first = prices({MILK: promotion(MILK_DEAL)})
    first["items"] = first["items"][:3]
    adifli_has(api, without_coffee, first)
    await setup(hass, entry)

    # The coffee is added during the outage; the read still lists it.
    running = {MILK: promotion(MILK_DEAL), COFFEE: promotion("old", "1+1")}
    outage = prices({}, myBranch=my_branch(status="unavailable"))
    for item in outage["items"]:
        item["myBranch"] = None
    adifli_has(api, the_list(), outage)
    await next_price_read(hass, freezer)
    adifli_has(api, the_list(), prices(running))
    await next_price_read(hass, freezer)

    assert told == []


async def test_a_promotion_that_was_extended_is_not_news_after_its_first_end(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    def until(day: int) -> dict:
        ends = {
            "validity": {
                **promotion("x")["validity"],
                "endsAt": f"2026-12-{day}T23:59:00.000+02:00",
            }
        }
        return prices({MILK: promotion(MILK_DEAL, **ends)})

    await setup(hass, entry)
    adifli_has(api, the_list(), until(30))
    await next_price_read(hass, freezer)

    # Past the first end; gone for a read, and back.
    freezer.move_to("2026-12-20T10:00:00+00:00")
    adifli_has(api, the_list(), prices({}))
    await next_price_read(hass, freezer)
    adifli_has(api, the_list(), until(30))
    await next_price_read(hass, freezer)

    assert told == []


async def test_a_poll_that_fails_uses_up_no_price_read(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    other_id = "5d2f7c1a-3b64-4e8f-9a10-6c7d8e9f0a14"
    other_url = f"{API_URL}/v1/households/{HOUSEHOLD_ID}/lists/{other_id}"
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_LISTS: [
                {CONF_HOUSEHOLD_ID: HOUSEHOLD_ID, CONF_LIST_ID: list_id}
                for list_id in (LIST_ID, other_id)
            ],
        },
    )
    party = {**fixture("list"), "id": other_id, "name": "Party", "items": []}
    api.get(other_url, json=party)
    api.get(f"{other_url}/prices", json=prices({}))
    await setup(hass, entry)

    # The weekly list's prices are read, then the party list ends the poll
    # in failure.
    adifli_has(
        api,
        the_list(),
        prices({MILK: promotion(MILK_DEAL), TOMATOES: promotion("new", "1+1")}),
    )
    api.get(other_url, status=503)
    await next_price_read(hass, freezer)
    assert told == []

    api.clear_requests()
    api.get(LIST_URL, json=the_list())
    api.get(other_url, json=party)
    api.get(f"{other_url}/prices", json=prices({}))
    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert [attributes["promotion"] for _, attributes in told] == ["1+1"]


async def test_the_events_stay_as_they_are_while_adifli_cannot_be_reached(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    api.clear_requests()
    api.get(LIST_URL, status=503)

    await next_price_read(hass, freezer)

    assert hass.states.get("todo.qnyvt_lshbv").state == "unavailable"
    assert hass.states.get(PROMOTION).state == "unknown"
    assert hass.states.get(ALERT).state == "unknown"
    assert told == []


async def test_an_alert_met_while_home_assistant_was_off_fires_after_it_is_back(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    api.alerts = [alert()]
    await setup(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    api.alerts = [alert(LATER)]
    await setup(hass, entry)

    assert [attributes["price"] for _, attributes in told] == ["12.90"]


async def test_a_product_the_price_read_does_not_name_is_told_by_the_name_it_had(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)
    unnamed = prices({MILK: promotion(MILK_DEAL), TOMATOES: promotion("new", "1+1")})
    unnamed["items"][1]["nameHe"] = None
    adifli_has(api, the_list(), unnamed)

    await next_price_read(hass, freezer)

    assert [attributes["item"] for _, attributes in told] == ["עגבניות"]


async def test_a_list_whose_first_price_read_fails_starts_at_the_first_that_succeeds(
    hass: HomeAssistant, aioclient_mock, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    adifli_has(aioclient_mock, the_list(), 503)
    await setup(hass, entry)
    adifli_has(aioclient_mock, the_list(), prices({MILK: promotion(MILK_DEAL)}))
    await next_price_read(hass, freezer)
    assert told == []

    adifli_has(
        aioclient_mock,
        the_list(),
        prices({MILK: promotion(MILK_DEAL), COFFEE: promotion("new", "1+1")}),
    )
    await next_price_read(hass, freezer)

    assert [attributes["promotion"] for _, attributes in told] == ["1+1"]


async def test_an_item_added_with_a_running_promotion_is_not_news_a_later_one_is(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    without_coffee = the_list()
    without_coffee["items"] = without_coffee["items"][:3]
    first = prices({MILK: promotion(MILK_DEAL)})
    first["items"] = first["items"][:3]
    adifli_has(api, without_coffee, first)
    await setup(hass, entry)

    # The coffee is added while price reads fail, its promotion running.
    adifli_has(api, the_list(), 503)
    await next_price_read(hass, freezer)
    running = {MILK: promotion(MILK_DEAL), COFFEE: promotion("old", "1+1")}
    adifli_has(api, the_list(), prices(running))
    await next_price_read(hass, freezer)
    await next_price_read(hass, freezer)
    assert told == []

    adifli_has(api, the_list(), prices({**running, COFFEE: promotion("new", "2 ב-30")}))
    await next_price_read(hass, freezer)

    assert [attributes["promotion"] for _, attributes in told] == ["2 ב-30"]


async def test_a_list_added_later_starts_recorded_and_one_taken_out_is_forgotten(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory, hass_storage
) -> None:
    other_id = "5d2f7c1a-3b64-4e8f-9a10-6c7d8e9f0a14"
    other_url = f"{API_URL}/v1/households/{HOUSEHOLD_ID}/lists/{other_id}"
    await setup(hass, entry)

    def lists_are(*list_ids: str) -> None:
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_LISTS: [
                    {CONF_HOUSEHOLD_ID: HOUSEHOLD_ID, CONF_LIST_ID: list_id}
                    for list_id in list_ids
                ],
            },
        )

    def remembered() -> list[str]:
        return list(hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]["lists"])

    api.get(other_url, json={**fixture("list"), "id": other_id, "name": "Party"})
    api.get(f"{other_url}/prices", json=prices({COFFEE: promotion("party")}))
    lists_are(LIST_ID, other_id)
    await restart(hass, entry)

    assert told == []
    assert remembered() == [LIST_ID, other_id]

    # Back to the weekly list alone, with nothing new on it: the party list
    # is forgotten all the same, so adding it again would start recorded.
    lists_are(LIST_ID)
    await restart(hass, entry)

    assert remembered() == [LIST_ID]
    assert told == []


async def test_an_alert_met_again_fires_with_its_price_and_branch(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    api.alerts = [alert()]
    await setup(hass, entry)

    api.alerts = [alert(LATER)]
    await next_price_read(hass, freezer)
    await next_price_read(hass, freezer)

    assert told == [
        (
            ALERT,
            {
                "event_type": "met",
                "product": "קפה נמס 200 גרם",
                "price": "12.90",
                "target": "15.00",
                "per_kg": False,
                "chain": "רמי לוי",
                "branch": "בני ברק",
            },
        )
    ]


async def test_an_alert_first_met_fires_and_names_no_branch_it_cannot_name(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    api.alerts = [alert(None)]
    await setup(hass, entry)

    elsewhere = {**alert()["currentBest"], "branchId": "victory-1"}
    api.alerts = [alert(LATER, currentBest=elsewhere, pricingUnit="kg")]
    await next_price_read(hass, freezer)

    assert told == [
        (
            ALERT,
            {
                "event_type": "met",
                "product": "קפה נמס 200 גרם",
                "price": "12.90",
                "target": "15.00",
                "per_kg": True,
            },
        )
    ]


@pytest.mark.parametrize(
    "now",
    [
        # Set in the app while the price is already below it.
        alert(LATER, id="d4000000-0000-4000-8000-000000000002"),
        alert(LATER, targetPriceAgorot=1400),
        alert(LATER, area={**alert()["area"], "radiusMeters": 10000}),
        alert(LATER, area={**alert()["area"], "latitude": 32.1}),
    ],
    ids=["new alert", "new target", "new radius", "new place"],
)
async def test_an_alert_set_or_edited_below_the_price_is_not_news(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory, now
) -> None:
    api.alerts = [alert()]
    await setup(hass, entry)

    api.alerts = [now]
    await next_price_read(hass, freezer)

    assert told == []


async def test_alerts_first_read_late_start_recorded_and_the_lists_do_not_wait(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    api.alerts = 503
    await setup(hass, entry)
    assert hass.states.get("todo.qnyvt_lshbv").state == "3"

    api.alerts = [alert()]
    await next_price_read(hass, freezer)
    assert told == []

    api.alerts = [alert(LATER)]
    await next_price_read(hass, freezer)

    assert len(told) == 1


async def test_the_alerts_are_read_every_15_minutes_not_every_minute(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    def alert_reads() -> int:
        return sum(1 for call in api.mock_calls if str(call[1]) == ALERTS_URL)

    await setup(hass, entry)
    for _ in range(14):
        freezer.tick(timedelta(minutes=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert alert_reads() == 1

    await next_price_read(hass, freezer)

    assert alert_reads() == 2


async def test_a_connection_that_ended_when_the_alerts_are_read_asks_to_reconnect(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, entry)

    api.alerts = 401
    await next_price_read(hass, freezer)

    assert list(entry.async_get_active_flows(hass, {"reauth"}))


async def test_the_connections_device_and_its_event_survive_a_reload(
    hass: HomeAssistant, api, entry
) -> None:
    await setup(hass, entry)
    entities = er.async_get(hass)
    entities.async_update_entity(ALERT, name="מחיר ירד")
    device_id = entities.async_get(ALERT).device_id

    await restart(hass, entry)

    assert entities.async_get(ALERT).device_id == device_id

    assert entities.async_get(ALERT).name == "מחיר ירד"
    device = dr.async_get(hass).async_get(entities.async_get(ALERT).device_id)
    assert (device.name, device.identifiers) == (
        "Adifli",
        {(DOMAIN, entry.entry_id)},
    )
    assert hass.states.get(ALERT).state == "unknown"


async def test_two_promotions_in_one_read_notify_twice_and_a_reload_not_at_all(
    hass: HomeAssistant, api, entry, told
) -> None:
    await setup(hass, entry)
    calls = await notifying(hass)
    # A changed amount has the prices read at once.
    adifli_has(
        api,
        the_list(**{COFFEE: {"quantity": 2}}),
        prices(
            {
                MILK: promotion(MILK_DEAL),
                TOMATOES: promotion("a", "1+1"),
                COFFEE: promotion("b", "2 ב-30"),
            }
        ),
    )

    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    await restart(hass, entry)

    assert messages(calls) == ["עגבניות: 1+1", "קפה נמס 200 גרם: 2 ב-30"]
    assert len(told) == 2


async def test_a_met_alert_notifies_with_the_price_and_where(
    hass: HomeAssistant, api, entry, freezer: FrozenDateTimeFactory
) -> None:
    api.alerts = [alert()]
    await setup(hass, entry)
    calls = await notifying(hass)

    api.alerts = [alert(LATER)]
    await next_price_read(hass, freezer)

    assert messages(calls) == ["קפה נמס 200 גרם: ₪12.90, רמי לוי בני ברק"]


async def test_a_disabled_event_is_dropped_and_the_other_still_fires(
    hass: HomeAssistant, api, entry, told, freezer: FrozenDateTimeFactory
) -> None:
    api.alerts = [alert()]
    await setup(hass, entry)
    er.async_get(hass).async_update_entity(
        PROMOTION, disabled_by=er.RegistryEntryDisabler.USER
    )
    await restart(hass, entry)

    adifli_has(api, the_list(), prices({COFFEE: promotion("new")}))
    api.alerts = [alert(LATER)]
    await next_price_read(hass, freezer)

    assert [entity_id for entity_id, _ in told] == [ALERT]


async def test_removing_adifli_removes_what_it_remembered(
    hass: HomeAssistant, api, entry, hass_storage
) -> None:
    api.post(f"{API_URL}/v1/auth/logout", status=204)
    await setup(hass, entry)
    assert f"{DOMAIN}.{entry.entry_id}" in hass_storage

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert f"{DOMAIN}.{entry.entry_id}" not in hass_storage


def test_the_blueprint_is_queued_and_filters_what_is_not_an_event() -> None:
    blueprint = yaml_util.load_yaml(BLUEPRINT)

    assert blueprint["mode"] == "queued"
    assert blueprint["triggers"][0]["not_from"] == "unavailable"
    assert blueprint["triggers"][0]["not_to"] == ["unavailable", "unknown"]


def _unused() -> tuple:
    return MockConfigEntry, ACCOUNT_ID, CONF_ACCOUNT_ID, TOKEN
