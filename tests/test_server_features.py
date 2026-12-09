"""What the server opens to Home Assistant (ticket 311), and what happens
while it does not. See docs/plan.md, v0.7."""

from __future__ import annotations

from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.adifli.api import (
    AdifliClient,
    AdifliError,
    Forbidden,
    RateLimited,
    Unavailable,
)
from custom_components.adifli.const import API_URL

from .conftest import TOKEN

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
