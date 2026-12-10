"""A thin client over the Adifli API routes a Home Assistant session may call.

Payload shapes are the Adifli contracts (`packages/contracts/src/households.ts`
and `list-pricing.ts` in the Adifli repository); this client returns them as
the API sent them.
"""

from __future__ import annotations

from typing import Any

from aiohttp import ClientError, ClientResponse, ClientSession, ClientTimeout

from .const import API_URL

_TIMEOUT = ClientTimeout(total=30)


# The refusal of a server that does not open a route to Home Assistant.
NOT_FOR_HOME_ASSISTANT = "home_assistant_forbidden"


class AdifliError(Exception):
    """The API could not be reached or refused the request."""

    # The `error` in the body of a refusal, when it named one.
    code: str | None = None


class Forbidden(AdifliError):
    """403: this session may not do that; `code` says which refusal it is."""


class AuthExpired(AdifliError):
    """401: the connection ended; a new link code is needed."""


class InvalidLinkCode(AdifliError):
    """401 on the exchange: the code is wrong, used or expired."""


class RateLimited(AdifliError):
    """429: too many requests; try again later."""


class NotFound(AdifliError):
    """404: the household or list is gone, or this account left it."""


class Unavailable(AdifliError):
    """A network failure or a 5xx answer."""


async def _code(response: ClientResponse) -> str | None:
    """The `error` a refusal's body names; None for a body that names none."""
    try:
        body = await response.json(content_type=None)
    except (ClientError, TimeoutError, ValueError):
        return None
    code = body.get("error") if isinstance(body, dict) else None
    return code if isinstance(code, str) else None


class AdifliClient:
    """Calls the Adifli API with a Home Assistant session's bearer token."""

    def __init__(self, session: ClientSession, token: str | None = None) -> None:
        self._session = session
        self._token = token

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> Any:
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else {}
        try:
            async with self._session.request(
                method,
                f"{API_URL}{path}",
                json=json,
                params=params,
                headers=headers,
                timeout=_TIMEOUT,
            ) as response:
                if response.status == 401:
                    raise AuthExpired
                if response.status == 429:
                    raise RateLimited
                if response.status >= 500:
                    raise Unavailable(f"{response.status} from {path}")
                if response.status == 404:
                    raise NotFound(path)
                if response.status >= 400:
                    refusal = Forbidden if response.status == 403 else AdifliError
                    error = refusal(f"{response.status} from {path}")
                    error.code = await _code(response)
                    raise error
                if response.status == 204:
                    return None
                return await response.json()
        except (ClientError, TimeoutError) as error:
            raise Unavailable(str(error)) from error

    async def exchange_link_code(self, code: str) -> dict[str, Any]:
        """Trade a link code from the Adifli app for a session.

        Returns `{accountId, roles, expiresAt, token}`.
        """
        try:
            return await self._request(
                "POST", "/v1/auth/home-assistant/exchange", json={"code": code}
            )
        except AuthExpired as error:
            raise InvalidLinkCode from error
        except (NotFound, RateLimited, Unavailable):
            raise
        except AdifliError as error:
            # 400: nothing a link code looks like.
            raise InvalidLinkCode from error

    async def logout(self) -> None:
        """End this connection, so it leaves the list in the Adifli app."""
        await self._request("POST", "/v1/auth/logout")

    async def households(self) -> list[dict[str, Any]]:
        return (await self._request("GET", "/v1/households"))["households"]

    async def lists(self, household_id: str) -> list[dict[str, Any]]:
        """The household's lists and Templates, as summaries."""
        return (await self._request("GET", f"/v1/households/{household_id}/lists"))[
            "lists"
        ]

    async def list(self, household_id: str, list_id: str) -> dict[str, Any]:
        """One list with its items."""
        return await self._request(
            "GET", f"/v1/households/{household_id}/lists/{list_id}"
        )

    async def prices(self, household_id: str, list_id: str) -> dict[str, Any]:
        """The list priced at My Branch and nearby (`listPricingSchema`)."""
        return await self._request(
            "GET", f"/v1/households/{household_id}/lists/{list_id}/prices"
        )

    async def catalog_products(
        self, household_id: str, list_id: str
    ) -> list[dict[str, Any]]:
        """What the catalog knows of each product on the list, with its
        picture: `{exactProductId, nameHe, conceptHe, imageUrl}`. Ticket 311."""
        return (
            await self._request(
                "GET",
                f"/v1/households/{household_id}/lists/{list_id}/catalog-products",
                params={"pictures": "1"},
            )
        )["products"]

    async def add_item(
        self, household_id: str, list_id: str, item: dict[str, Any]
    ) -> dict[str, Any]:
        """Add an item (`listItemCreateRequestSchema`); returns the item."""
        return await self._request(
            "POST", f"/v1/households/{household_id}/lists/{list_id}/items", json=item
        )

    async def update_item(
        self, household_id: str, list_id: str, item_id: str, changes: dict[str, Any]
    ) -> dict[str, Any]:
        """Tick, untick or edit an item (`listItemUpdateRequestSchema`)."""
        return await self._request(
            "PATCH",
            f"/v1/households/{household_id}/lists/{list_id}/items/{item_id}",
            json=changes,
        )

    async def delete_item(self, household_id: str, list_id: str, item_id: str) -> None:
        await self._request(
            "DELETE", f"/v1/households/{household_id}/lists/{list_id}/items/{item_id}"
        )

    async def reorder_items(
        self, household_id: str, list_id: str, item_ids: list[str]
    ) -> None:
        """Set the order; every item of the list, each once."""
        await self._request(
            "PUT",
            f"/v1/households/{household_id}/lists/{list_id}/items/order",
            json={"itemIds": item_ids},
        )

    async def products(self, household_id: str) -> list[dict[str, Any]]:
        """The household's own products: the names behind free-text items."""
        return (await self._request("GET", f"/v1/households/{household_id}/products"))[
            "products"
        ]

    async def create_product(self, household_id: str, name: str) -> dict[str, Any]:
        return await self._request(
            "POST", f"/v1/households/{household_id}/products", json={"name": name}
        )

    async def price_alerts(self) -> list[dict[str, Any]]:
        """The account's price alerts (`priceAlertListResponseSchema`)."""
        return (await self._request("GET", "/v1/customer/price-alerts"))["alerts"]

    async def price_products(
        self, branch_id: str, radius_meters: int, items: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Products priced at a branch (`guestListPricingRequestSchema`): each
        item is `{itemId, exactProductId}` with a `quantity`, or for a
        product by weight an `estimatedWeightKg`. Ticket 311."""
        return await self._request(
            "POST",
            "/v1/lists/prices",
            json={"branchId": branch_id, "radiusMeters": radius_meters, "items": items},
        )

    async def create_price_alert(
        self, product_id: str, name: str, latitude: float, longitude: float
    ) -> dict[str, Any]:
        """Watch a product's price around a place; returns the alert.

        No target is sent, so Adifli sets its one-tap default: a little
        under the lowest price around. `inAppOnly`: the phone does not also
        push what the Home Assistant event tells. Ticket 311.
        """
        return (
            await self._request(
                "POST",
                "/v1/customer/price-alerts",
                json={
                    "exactProductId": product_id,
                    "productName": name,
                    "area": {
                        "source": "device",
                        "latitude": latitude,
                        "longitude": longitude,
                    },
                    "inAppOnly": True,
                },
            )
        )["alert"]

    async def delete_price_alert(self, alert_id: str) -> None:
        await self._request("DELETE", f"/v1/customer/price-alerts/{alert_id}")

    async def suggestions(
        self, text: str, branch_id: str | None
    ) -> list[dict[str, Any]]:
        """Up to 10 catalog products whose name has the words, in the shape
        `resolve` gives; no fallback stands behind it. With a branch, only
        what it sells, and then with no brand or size. Ticket 311."""
        params = {"q": text}
        if branch_id:
            params["branchId"] = branch_id
        return (await self._request("GET", "/v1/catalog/suggestions", params=params))[
            "products"
        ]

    async def resolve(self, text: str, branch_id: str | None) -> list[dict[str, Any]]:
        """Up to 10 catalog products for free text; none when nothing fits.

        `text` is 3 to 120 characters. With a branch, only what it sells.
        """
        body: dict[str, Any] = {"text": text}
        if branch_id:
            body["branchId"] = branch_id
        return (await self._request("POST", "/v1/catalog/resolve", json=body))[
            "products"
        ]
