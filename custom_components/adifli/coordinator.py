"""Polls the selected lists: items every minute, prices every 15 minutes."""

from __future__ import annotations

import contextlib
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    NOT_FOR_HOME_ASSISTANT,
    AdifliClient,
    AdifliError,
    AuthExpired,
    Forbidden,
    NotFound,
    RateLimited,
    Unavailable,
)
from .const import (
    CONF_HOUSEHOLD_ID,
    CONF_LIST_ID,
    CONF_LISTS,
    DOMAIN,
    ITEMS_INTERVAL,
    PRICE_MISSES_ALLOWED,
    PRICES_INTERVAL,
    SEARCHES_A_MINUTE,
)

if TYPE_CHECKING:
    from .habits import Habits
    from .images import Images
    from .news import News

_LOGGER = logging.getLogger(__name__)

FOUND_KEPT = 200
# Prices of the products a search found: the server gives an account 120
# reads in 15 minutes, shared with the phone; the card takes half.
PRICED_IN_WINDOW = 60
PRICED_WINDOW = timedelta(minutes=15)
# The smallest radius the contract takes: only My Branch is wanted.
PRICED_RADIUS = 2000
# A server that does not open a feature to Home Assistant is asked again then.
CLOSED_FOR = timedelta(hours=24)
MINUTE = timedelta(minutes=1)


def matched_item(product: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
    """The item that takes a free-text item's place once its product is picked."""
    return {
        "exactProductId": product["id"],
        # A product by weight has a weight, any other a quantity.
        **(
            {"estimatedWeightKg": old["estimatedWeightKg"] or "1"}
            if product["pricingUnit"] == "kg"
            else {"quantity": old["quantity"]}
            if old["quantity"]
            else {}
        ),
        **({"notes": old["notes"]} if old["notes"] else {}),
    }


# Refusals of a price alert that have their own words.
_REFUSALS = {
    "price_alert_limit_reached": "alert_limit",
    "price_alert_exists": "alert_exists",
    "price_alert_target_required": "alert_no_price",
}


def failure(error: AdifliError) -> HomeAssistantError:
    """The error to show for a write or a search Adifli did not do."""
    key = _REFUSALS.get(error.code or "") or (
        "item_gone"
        if isinstance(error, NotFound)
        else "cannot_connect"
        if isinstance(error, (Unavailable, RateLimited))
        else "refused"
    )
    return HomeAssistantError(translation_domain=DOMAIN, translation_key=key)


@dataclass
class ListState:
    """One list as last read: the list with its items, and its prices."""

    list: dict[str, Any]
    # None while never read, or after too many failed price reads in a row.
    pricing: dict[str, Any] | None

    def item_name(self, item: dict[str, Any], names: dict[str, str]) -> str:
        """The name to show for an item.

        A Household Product carries its own name. A catalog product is named
        by the price read; until one arrives its product id stands in.
        """
        return (
            item["householdProductName"]
            or names.get(item["id"])
            or item["exactProductId"]
        )


@dataclass
class _Prices:
    """What the coordinator remembers about one list's price reads."""

    pricing: dict[str, Any] | None = None
    # The items the last read priced, so a changed list is priced at once.
    items_key: tuple | None = None
    attempted_at: datetime | None = None
    misses: int = 0
    names: dict[str, str] = field(default_factory=dict)
    # How many reads succeeded: the news compares each one once.
    reads: int = 0


@dataclass
class _Catalog:
    """What the catalog said of one list's products: pictures and types."""

    # By product id, as `catalog_products` gave them.
    products: dict[str, dict[str, Any]] = field(default_factory=dict)
    # The products the last read was for, so a changed list is read at once.
    key: frozenset[str] | None = None
    attempted_at: datetime | None = None
    missed: bool = False


class AdifliCoordinator(DataUpdateCoordinator[dict[str, ListState | None]]):
    """Data by list id; None for a list that is gone from Adifli."""

    config_entry: ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: AdifliClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=ITEMS_INTERVAL,
        )
        self.client = client
        self._prices: dict[str, _Prices] = {}
        self._catalogs: dict[str, _Catalog] = {}
        # Whether the server answered a catalog read since this start: it
        # has ticket 311, which opens the price alerts with the pictures.
        self.catalog_read = False
        # The account's price alerts as last read; None until read once.
        self.alerts: list[dict[str, Any]] | None = None
        self.alert_reads = 0
        self._alerts_attempted_at: datetime | None = None
        self.news: News
        self.images: Images
        self.habits: Habits
        # Told when the entry unloads: the cards' subscriptions end.
        self.card_ended: set[Callable[[], None]] = set()
        # Catalog products the searches found, by id: an add knows the name,
        # the unit and the picture of what was tapped.
        self.found: dict[str, dict[str, Any]] = {}
        self._searched_at: deque[datetime] = deque(maxlen=SEARCHES_A_MINUTE)
        # When the server said a feature is not for Home Assistant: prices,
        # suggestions, pictures, alerts. In memory: a reload asks again.
        self._closed_at: dict[str, datetime] = {}

        # The prices of search results: by (branch, product), when read and
        # what; the reads of this window; and until when a 429 stops them.
        self._priced: dict[tuple[str, str], tuple[datetime, dict[str, Any]]] = {}
        self._priced_at: deque[datetime] = deque(maxlen=PRICED_IN_WINDOW)
        self._priced_from: datetime | None = None

    def allows(self, feature: str) -> bool:
        """Whether the server may be asked for this feature now."""
        closed = self._closed_at.get(feature)
        return closed is None or dt_util.utcnow() - closed >= CLOSED_FOR

    def closes(self, feature: str, error: AdifliError) -> bool:
        """Whether this error is the server not opening the feature to Home
        Assistant; if so it is not asked again for a day. Any other refusal,
        a 429 and a 5xx close nothing."""
        if isinstance(error, Forbidden) and error.code == NOT_FOR_HOME_ASSISTANT:
            self._closed_at[feature] = dt_util.utcnow()
            return True
        return False

    def price_reads(self, list_id: str) -> int:
        """How many price reads of the list succeeded so far."""
        return self._prices[list_id].reads if list_id in self._prices else 0

    def names(self, list_id: str) -> dict[str, str]:
        """Catalog product names by item id, as the price reads gave them."""
        return self._prices[list_id].names if list_id in self._prices else {}

    def catalog(self) -> dict[str, dict[str, Any]]:
        """What the catalog said of the products on the lists, by product."""
        return {
            product_id: product
            for catalog in self._catalogs.values()
            for product_id, product in catalog.products.items()
        }

    def concepts(self, list_id: str) -> dict[str, str]:
        """What each product of the list is ("יוגורט"), where the catalog
        knows: an aisle by the type, before the name."""
        catalog = self._catalogs.get(list_id)
        return {
            product_id: product["conceptHe"]
            for product_id, product in (catalog.products if catalog else {}).items()
            if product["conceptHe"]
        }

    def bells(self) -> dict[str, dict[str, Any]] | None:
        """The price alerts by product, for the bells on the card's rows.

        None while a bell would not work: the server is only known to open
        the alerts to Home Assistant once it answered a catalog read, which
        the same ticket opens (a tap cannot be tried out without setting an
        alert), and not after it refused one.
        """
        if (
            self.alerts is None
            or not self.catalog_read
            or not self.allows("pictures")
            or not self.allows("alerts")
        ):
            return None
        return {alert["exactProductId"]: alert for alert in self.alerts}

    def alerts_changed(self) -> None:
        """The next poll reads the alerts again, not on their clock."""
        self._alerts_attempted_at = None

    async def write(self, change: Callable[[], Awaitable[Any]]) -> Any:
        """Write to Adifli, say why when it fails, and read the lists again."""
        try:
            result = await change()
        except AuthExpired as error:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="connection_ended"
            ) from error
        except AdifliError as error:
            # Part of the change may have gone through: show what is there.
            await self.async_refresh()
            raise failure(error) from error
        await self.async_refresh()
        return result

    def name_item(self, list_id: str, item_id: str, name: str) -> None:
        """Name a new item before a price read does."""
        self._prices.setdefault(list_id, _Prices()).names[item_id] = name

    def my_branch(self, list_id: str) -> str | None:
        """My Branch of the list, while its prices are current."""
        state = (self.data or {}).get(list_id)
        branch = state.pricing["myBranch"] if state and state.pricing else None
        if branch and branch["status"] == "current":
            return branch["branch"]["id"]
        return None

    async def search(self, list_id: str, text: str) -> list[dict[str, Any]]:
        """Catalog products for the words: what My Branch sells, when known."""
        branch_id = self.my_branch(list_id)
        try:
            products = await self.client.resolve(text, branch_id)
        except (AuthExpired, NotFound, Unavailable, RateLimited):
            raise
        except AdifliError:
            # A branch the catalog no longer knows: search all of it.
            if branch_id is None:
                raise
            products = await self.client.resolve(text, None)
        return self._remember(products)

    async def suggest(self, list_id: str, text: str) -> list[dict[str, Any]] | None:
        """Products for words still being typed, from the suggestions: half
        a word never reaches the search's paid fallback. None from a server
        that keeps them closed: the search answers then, as before."""
        if not self.allows("suggestions"):
            return None
        branch_id = self.my_branch(list_id)
        try:
            products = await self.client.suggestions(text, branch_id)
        except (AuthExpired, NotFound, Unavailable, RateLimited):
            raise
        except AdifliError as error:
            # Not through `search`: its second try would hide this answer.
            if self.closes("suggestions", error):
                return None
            # A branch the catalog no longer knows: all of it.
            if branch_id is None:
                raise
            products = await self.client.suggestions(text, None)
        return self._remember(products)

    def _remember(self, products: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Keep what was found: an add knows what was tapped."""
        for product in products:
            self.found.pop(product["id"], None)
            self.found[product["id"]] = product
        while len(self.found) > FOUND_KEPT:
            del self.found[next(iter(self.found))]
        return products

    async def priced(self, list_id: str, product_ids: list[str]) -> dict[str, Any]:
        """What one of each product costs at My Branch: by product id,
        `{price, promotion, sold}`. A product nothing is known about is left
        out, and without My Branch, on a server that keeps this closed, or
        past the limit, so are all of them: this never fails a search."""
        branch_id = self.my_branch(list_id)
        if branch_id is None:
            return {}
        now = dt_util.utcnow()
        answer: dict[str, Any] = {}
        ask: list[str] = []
        for product_id in dict.fromkeys(product_ids):
            known = self._priced.get((branch_id, product_id))
            if known and now - known[0] < PRICES_INTERVAL:
                answer[product_id] = known[1]
            else:
                ask.append(product_id)
        reads = self._priced_at
        if (
            not ask
            or not self.allows("prices")
            or (self._priced_from is not None and now < self._priced_from)
            or (len(reads) == reads.maxlen and now - reads[0] < PRICED_WINDOW)
        ):
            return answer
        reads.append(now)
        try:
            pricing = await self.client.price_products(
                branch_id,
                PRICED_RADIUS,
                [
                    {
                        # The place in the question: an item id is shorter
                        # than a product id may be.
                        "itemId": str(index),
                        "exactProductId": product_id,
                        **(
                            {"estimatedWeightKg": "1"}
                            if product_id.endswith(":kg")
                            else {"quantity": 1}
                        ),
                    }
                    for index, product_id in enumerate(ask)
                ],
            )
        except AuthExpired:
            raise
        except RateLimited:
            self._priced_from = now + PRICED_WINDOW
            return answer
        except AdifliError as error:
            self.closes("prices", error)
            _LOGGER.debug("Prices of search results not read: %s", error)
            return answer
        asked = {str(index): product_id for index, product_id in enumerate(ask)}
        for item in pricing["items"]:
            product_id = asked.get(item["itemId"])
            price = item["myBranch"]
            if product_id is None:
                continue
            if price:
                promotion = price["promotion"]
                one = {
                    "price": price["estimatedTotal"],
                    "promotion": promotion["description"] if promotion else None,
                    "sold": True,
                }
            elif item["unpricedReason"] == "not_at_my_branch":
                one = {"price": None, "promotion": None, "sold": False}
            else:
                # My Branch has no price list now: nothing to say.
                continue
            answer[product_id] = one
            self._priced.pop((branch_id, product_id), None)
            self._priced[(branch_id, product_id)] = (now, one)
        while len(self._priced) > FOUND_KEPT:
            del self._priced[next(iter(self._priced))]
        return answer

    def may_search(self) -> bool:
        """Count one search; False when this minute had its share already."""
        now = dt_util.utcnow()
        searched = self._searched_at
        if len(searched) == searched.maxlen and now - searched[0] < MINUTE:
            return False
        searched.append(now)
        return True

    async def replace_item(
        self,
        household_id: str,
        list_id: str,
        item_id: str,
        new_item: Callable[[dict[str, Any]], Any],
        *,
        done: bool = False,
        name: str | None = None,
        only_open: bool = False,
    ) -> dict[str, Any]:
        """Put a new item in an item's place: Adifli's rename and re-match.

        Adifli can change neither an item's name nor its product. The list is
        read first, so an item removed (or, with `only_open`, ticked) in the
        app meanwhile is not brought back: that is `NotFound`. `new_item` is
        awaited with the old item and gives the body of the new one. The new
        item is added before the old one goes, so a failure never loses it;
        when the old one then cannot be removed and is still on the list, the
        new one is taken back, so trying again does not leave two.
        """
        current = await self.client.list(household_id, list_id)
        old = next((item for item in current["items"] if item["id"] == item_id), None)
        if old is None or (only_open and old["done"]):
            raise NotFound(item_id)
        created = await self.client.add_item(household_id, list_id, await new_item(old))
        try:
            if done:
                await self.client.update_item(
                    household_id, list_id, created["id"], {"done": True}
                )
            # Gone already when someone removed it in the app in this moment.
            with contextlib.suppress(NotFound):
                await self.client.delete_item(household_id, list_id, item_id)
        except AuthExpired:
            raise
        except AdifliError:
            # An answer can be lost after Adifli did the work. The new item is
            # taken back only while the old one is seen to be there; when the
            # list cannot be read, both stay: two, never none.
            try:
                after = await self.client.list(household_id, list_id)
            except AuthExpired:
                raise
            except AdifliError:
                after = None
            if after is None:
                raise
            if any(item["id"] == item_id for item in after["items"]):
                try:
                    await self.client.delete_item(household_id, list_id, created["id"])
                except AuthExpired:
                    raise
                except AdifliError:
                    pass
                raise
            # The old one is gone: the replace went through.
        if name:
            # Shown at once, before the price read names the product.
            self._prices.setdefault(list_id, _Prices()).names[created["id"]] = name
        try:
            await self.client.reorder_items(
                household_id,
                list_id,
                [
                    created["id"] if item["id"] == item_id else item["id"]
                    for item in current["items"]
                ],
            )
        except AuthExpired:
            raise
        except AdifliError as error:
            # Replaced, only not in its old place: it stays last.
            _LOGGER.debug("Item %s left at the end: %s", created["id"], error)
        return created

    async def _async_update_data(self) -> dict[str, ListState | None]:
        data: dict[str, ListState | None] = {}
        try:
            for selected in self.config_entry.data[CONF_LISTS]:
                household_id = selected[CONF_HOUSEHOLD_ID]
                list_id = selected[CONF_LIST_ID]
                try:
                    current = await self.client.list(household_id, list_id)
                except NotFound:
                    data[list_id] = None
                    continue
                data[list_id] = ListState(
                    current, await self._pricing(household_id, list_id, current)
                )
                await self._catalog(household_id, list_id, current)
            await self._read_alerts()
        except AuthExpired as error:
            raise ConfigEntryAuthFailed from error
        except AdifliError as error:
            raise UpdateFailed(str(error)) from error
        return data

    async def _catalog(
        self, household_id: str, list_id: str, current: dict[str, Any]
    ) -> None:
        """Read the pictures and types of the list's products: on the prices'
        clock, and at once when the products changed. Never fails a poll."""
        if not self.allows("pictures"):
            return
        catalog = self._catalogs.setdefault(list_id, _Catalog())
        key = frozenset(
            item["exactProductId"]
            for item in current["items"]
            if item["exactProductId"]
        )
        now = dt_util.utcnow()
        due = (
            catalog.attempted_at is None
            or now - catalog.attempted_at >= PRICES_INTERVAL
            # A failed read waits for the next interval.
            or (key != catalog.key and not catalog.missed)
        )
        if not key:
            # No catalog product is left: nothing of the last read stands.
            catalog.key = key
            catalog.products = {}
            return
        if not due:
            return
        catalog.attempted_at = now
        try:
            products = await self.client.catalog_products(household_id, list_id)
        except AuthExpired:
            raise
        except AdifliError as error:
            catalog.missed = True
            if self.closes("pictures", error):
                # As v0.6: the pictures come one barcode search at a time.
                catalog.products = {}
            _LOGGER.debug("Catalog products of list %s not read: %s", list_id, error)
            return
        catalog.missed = False
        catalog.key = key
        catalog.products = {product["exactProductId"]: product for product in products}
        self.catalog_read = True

    async def _read_alerts(self) -> None:
        """The price alerts, on the prices' clock; a miss waits a round."""
        now = dt_util.utcnow()
        if (
            self._alerts_attempted_at is not None
            and now - self._alerts_attempted_at < PRICES_INTERVAL
        ):
            return
        self._alerts_attempted_at = now
        try:
            self.alerts = await self.client.price_alerts()
        except AuthExpired:
            raise
        except AdifliError as error:
            _LOGGER.debug("Price alerts not read: %s", error)
            return
        self.alert_reads += 1

    async def _pricing(
        self, household_id: str, list_id: str, current: dict[str, Any]
    ) -> dict[str, Any] | None:
        prices = self._prices.setdefault(list_id, _Prices())
        now = dt_util.utcnow()
        items_key = tuple(
            (item["id"], item["quantity"], item["estimatedWeightKg"])
            for item in current["items"]
        )
        due = (
            prices.attempted_at is None
            or now - prices.attempted_at >= PRICES_INTERVAL
            # A failed read waits for the next interval; a changed list only
            # jumps the queue while reads succeed.
            or (items_key != prices.items_key and prices.misses == 0)
            # The price read names the catalog products: until the first
            # one succeeds it is asked for again every minute.
            or (prices.items_key is None and prices.misses < PRICE_MISSES_ALLOWED)
        )
        if not due:
            return prices.pricing
        prices.attempted_at = now
        try:
            pricing = await self.client.prices(household_id, list_id)
        except AuthExpired:
            raise
        except AdifliError as error:
            prices.misses += 1
            _LOGGER.debug("Prices of list %s not read: %s", list_id, error)
            if prices.misses >= PRICE_MISSES_ALLOWED:
                prices.pricing = None
            return prices.pricing
        prices.misses = 0
        prices.reads += 1
        prices.items_key = items_key
        prices.pricing = pricing
        # A product the price read does not name keeps the name it had.
        prices.names = {
            item["itemId"]: name
            for item in pricing["items"]
            if (name := item["nameHe"] or prices.names.get(item["itemId"]))
        }
        return pricing
