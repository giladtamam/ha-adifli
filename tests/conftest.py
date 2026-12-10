"""Shared fixtures. The only fake is the network: Adifli's API answers."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.const import CONF_TOKEN
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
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

ACCOUNT_ID = "3f0b4c5e-8a51-4d0c-9a52-7b1c2d3e4f50"
HOUSEHOLD_ID = "0b8f6a52-1c9e-4a57-8f0e-2d6b1a9c7e41"
LIST_ID = "5d2f7c1a-3b64-4e8f-9a10-6c7d8e9f0a12"
TOKEN = "home-assistant-bearer"

LIST_URL = f"{API_URL}/v1/households/{HOUSEHOLD_ID}/lists/{LIST_ID}"
PRICES_URL = f"{LIST_URL}/prices"


def fixture(name: str) -> Any:
    """A payload shaped by the Adifli contracts.

    Built from `packages/contracts/src/households.ts` and `list-pricing.ts`;
    to be replaced by payloads recorded from the production API once the
    link-code routes are live (docs/plan.md).
    """
    return json.loads(
        (Path(__file__).parent / "fixtures" / f"{name}.json").read_text("utf-8")
    )


@pytest.fixture(autouse=True)
def enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load the integration under custom_components."""


@pytest.fixture(autouse=True)
def no_picture_search(request):
    """Lists do not look for their products' pictures, except in a test
    marked `pictures`: that search would need an answer in every test."""
    if request.node.get_closest_marker("pictures"):
        yield
        return
    with patch("custom_components.adifli.images.Images._missing", return_value=[]):
        yield


@pytest.fixture
def entry(hass) -> MockConfigEntry:
    """Adifli connected with the weekly list selected."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Adifli",
        unique_id=ACCOUNT_ID,
        data={
            CONF_TOKEN: TOKEN,
            CONF_ACCOUNT_ID: ACCOUNT_ID,
            CONF_LISTS: [{CONF_HOUSEHOLD_ID: HOUSEHOLD_ID, CONF_LIST_ID: LIST_ID}],
        },
    )
    config_entry.add_to_hass(hass)
    return config_entry


ALERTS_URL = f"{API_URL}/v1/customer/price-alerts"


def alerts_answer(alerts: list[dict]) -> dict:
    """`priceAlertListResponseSchema` around these alerts."""
    return {
        "alerts": alerts,
        "plan": "free",
        "used": len(alerts),
        "limit": 5,
        "lastVisitedAt": None,
        "hasMetSinceLastVisit": False,
    }


CATALOG_URL = f"{LIST_URL}/catalog-products?pictures=1"
# What a server without ticket 311 answers on the routes it opens.
NOT_FOR_HOME_ASSISTANT = {"error": "home_assistant_forbidden"}


@pytest.fixture
def aioclient_mock(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """The account's price alerts answer in every test: none, unless the
    test sets `alerts` (a list of alerts, or a status for a failed read).

    And the server is one without ticket 311, as production is today: the
    catalog read of a list's products is refused, unless the test sets
    `catalog` (a list of products, or a status for a failed read).
    """
    aioclient_mock.alerts = []
    aioclient_mock.catalog = None

    async def catalog(method, url, data):
        products = aioclient_mock.catalog
        if products is None:
            return AiohttpClientMockResponse(
                method, url, status=403, json=NOT_FOR_HOME_ASSISTANT
            )
        if isinstance(products, int):
            return AiohttpClientMockResponse(method, url, status=products)
        return AiohttpClientMockResponse(method, url, json={"products": products})

    catalog_url = re.compile(r"/catalog-products\?pictures=1$")

    async def answer(method, url, data):
        alerts = aioclient_mock.alerts
        if isinstance(alerts, int):
            return AiohttpClientMockResponse(method, url, status=alerts)
        return AiohttpClientMockResponse(method, url, json=alerts_answer(alerts))

    clear = aioclient_mock.clear_requests

    def clear_requests() -> None:
        clear()
        aioclient_mock.get(ALERTS_URL, side_effect=answer)
        aioclient_mock.get(catalog_url, side_effect=catalog)

    aioclient_mock.clear_requests = clear_requests
    aioclient_mock.get(ALERTS_URL, side_effect=answer)
    aioclient_mock.get(catalog_url, side_effect=catalog)
    return aioclient_mock


@pytest.fixture
def api(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """The API answering for the weekly list and its prices."""
    aioclient_mock.get(LIST_URL, json=fixture("list"))
    aioclient_mock.get(PRICES_URL, json=fixture("prices"))
    return aioclient_mock
