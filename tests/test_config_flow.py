"""Connecting, choosing lists, reconnecting and changing the lists."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_CODE, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.adifli.const import (
    API_URL,
    CONF_ACCOUNT_ID,
    CONF_HOUSEHOLD_ID,
    CONF_LIST_ID,
    CONF_LISTS,
    DOMAIN,
)

from .conftest import ACCOUNT_ID, HOUSEHOLD_ID, LIST_ID, fixture

EXCHANGE_URL = f"{API_URL}/v1/auth/home-assistant/exchange"
LOGOUT_URL = f"{API_URL}/v1/auth/logout"
CHOICE = f"{HOUSEHOLD_ID}/{LIST_ID}"


def logged_out(api) -> list[str]:
    """The bearer tokens whose sessions were ended."""
    return [
        call[3]["Authorization"]
        for call in api.mock_calls
        if str(call[1]) == LOGOUT_URL
    ]


def answer_account(api) -> None:
    api.get(f"{API_URL}/v1/households", json=fixture("households"))
    api.get(f"{API_URL}/v1/households/{HOUSEHOLD_ID}/lists", json=fixture("lists"))


async def start(hass: HomeAssistant, code: str = "K7QM-4XRP"):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CODE: code}
    )


async def test_a_link_code_connects_the_account_and_its_chosen_list(
    hass: HomeAssistant, api
) -> None:
    api.post(EXCHANGE_URL, json=fixture("exchange"))
    answer_account(api)

    lists = await start(hass)
    created = await hass.config_entries.flow.async_configure(
        lists["flow_id"], {CONF_LISTS: [CHOICE]}
    )
    await hass.async_block_till_done()

    assert lists["step_id"] == "lists"
    offered = lists["data_schema"].schema[CONF_LISTS].config["options"]
    # The Template is not offered.
    assert offered == [{"value": CHOICE, "label": "קניות לשבוע"}]
    assert created["type"] is FlowResultType.CREATE_ENTRY
    assert created["result"].unique_id == ACCOUNT_ID
    assert created["data"] == {
        CONF_TOKEN: "home-assistant-bearer",
        CONF_ACCOUNT_ID: ACCOUNT_ID,
        CONF_LISTS: [{CONF_HOUSEHOLD_ID: HOUSEHOLD_ID, CONF_LIST_ID: LIST_ID}],
    }
    exchange = next(call for call in api.mock_calls if str(call[1]) == EXCHANGE_URL)
    assert exchange[2] == {"code": "K7QM-4XRP"}
    assert "Authorization" not in (exchange[3] or {})


async def test_a_wrong_code_asks_again_and_a_good_one_then_connects(
    hass: HomeAssistant, api
) -> None:
    api.post(EXCHANGE_URL, status=401, json={"error": "invalid_link_code"})
    refused = await start(hass)
    api.clear_requests()
    api.post(EXCHANGE_URL, json=fixture("exchange"))
    answer_account(api)

    accepted = await hass.config_entries.flow.async_configure(
        refused["flow_id"], {CONF_CODE: "K7QM-4XRP"}
    )

    assert refused["step_id"] == "user"
    assert refused["errors"] == {"base": "invalid_link_code"}
    assert accepted["step_id"] == "lists"


async def test_too_many_tries_and_an_unreachable_api_say_so(
    hass: HomeAssistant, api
) -> None:
    api.post(EXCHANGE_URL, status=429, json={"error": "link_code_rate_limited"})
    limited = await start(hass)
    api.clear_requests()
    api.post(EXCHANGE_URL, status=503)

    unreachable = await hass.config_entries.flow.async_configure(
        limited["flow_id"], {CONF_CODE: "K7QM-4XRP"}
    )

    assert limited["errors"] == {"base": "rate_limited"}
    assert unreachable["errors"] == {"base": "cannot_connect"}


async def test_an_account_connects_only_once(hass: HomeAssistant, api, entry) -> None:
    api.post(EXCHANGE_URL, json={**fixture("exchange"), "token": "second-bearer"})
    api.post(LOGOUT_URL, status=204)

    result = await start(hass)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    # The session the second code made is ended, not left behind.
    assert logged_out(api) == ["Bearer second-bearer"]


async def test_an_account_without_lists_is_told_to_make_one(
    hass: HomeAssistant, api
) -> None:
    api.post(EXCHANGE_URL, json=fixture("exchange"))
    api.get(f"{API_URL}/v1/households", json=fixture("households"))
    api.get(f"{API_URL}/v1/households/{HOUSEHOLD_ID}/lists", json={"lists": []})
    api.post(LOGOUT_URL, status=503)

    result = await start(hass)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_lists"
    assert logged_out(api) == ["Bearer home-assistant-bearer"]


async def test_choosing_no_list_asks_again(hass: HomeAssistant, api) -> None:
    api.post(EXCHANGE_URL, json=fixture("exchange"))
    answer_account(api)
    lists = await start(hass)

    result = await hass.config_entries.flow.async_configure(
        lists["flow_id"], {CONF_LISTS: []}
    )

    assert result["step_id"] == "lists"
    assert result["errors"] == {"base": "no_list_selected"}


async def test_a_new_code_from_the_same_account_reconnects(
    hass: HomeAssistant, api, entry
) -> None:
    api.post(EXCHANGE_URL, json={**fixture("exchange"), "token": "renewed-bearer"})
    flow = await entry.start_reauth_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_CODE: "8WZT-3HNC"}
    )
    await hass.async_block_till_done()

    assert flow["step_id"] == "reauth_confirm"
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_TOKEN] == "renewed-bearer"
    assert entry.data[CONF_LISTS] == [
        {CONF_HOUSEHOLD_ID: HOUSEHOLD_ID, CONF_LIST_ID: LIST_ID}
    ]


async def test_a_code_from_another_account_does_not_reconnect(
    hass: HomeAssistant, api, entry
) -> None:
    api.post(
        EXCHANGE_URL,
        json={
            **fixture("exchange"),
            "accountId": "9c1d2e3f-0000-4000-8000-000000000099",
            "token": "someone-elses-bearer",
        },
    )
    api.post(LOGOUT_URL, status=204)
    flow = await entry.start_reauth_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_CODE: "8WZT-3HNC"}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert entry.data[CONF_TOKEN] == "home-assistant-bearer"
    assert logged_out(api) == ["Bearer someone-elses-bearer"]


async def test_reconfiguring_changes_the_lists_and_keeps_the_connection(
    hass: HomeAssistant, api, entry
) -> None:
    other = "5d2f7c1a-3b64-4e8f-9a10-6c7d8e9f0a14"
    lists = fixture("lists")
    lists["lists"].append({**lists["lists"][0], "id": other, "name": "לחג"})
    api.get(f"{API_URL}/v1/households", json=fixture("households"))
    api.get(f"{API_URL}/v1/households/{HOUSEHOLD_ID}/lists", json=lists)
    flow = await entry.start_reconfigure_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_LISTS: [f"{HOUSEHOLD_ID}/{other}"]}
    )
    await hass.async_block_till_done()

    assert flow["step_id"] == "lists"
    # The list already brought in is ticked.
    assert flow["data_schema"]({}) == {CONF_LISTS: [CHOICE]}
    assert result["reason"] == "reconfigure_successful"
    assert logged_out(api) == []
    assert entry.data[CONF_TOKEN] == "home-assistant-bearer"
    assert entry.data[CONF_LISTS] == [
        {CONF_HOUSEHOLD_ID: HOUSEHOLD_ID, CONF_LIST_ID: other}
    ]


async def test_something_that_is_no_code_is_refused_as_a_wrong_code(
    hass: HomeAssistant, api
) -> None:
    api.post(EXCHANGE_URL, status=400, json={"error": "invalid_request"})

    result = await start(hass, "x" * 40)

    assert result["errors"] == {"base": "invalid_link_code"}


async def test_reconfiguring_an_ended_connection_says_to_reconnect_first(
    hass: HomeAssistant, api, entry
) -> None:
    api.get(f"{API_URL}/v1/households", status=401, json={"error": "unauthorized"})

    result = await entry.start_reconfigure_flow(hass)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_needed"
    assert logged_out(api) == []
