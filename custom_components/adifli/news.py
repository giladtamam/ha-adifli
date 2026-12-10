"""What is new since the last look: promotions that started, alerts met.

Each price read and each alert read is compared once with what was seen
before, which is kept in a store so a restart never tells the same news
twice. See docs/plan.md, v0.4.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, CoreState, HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_LIST_ID, CONF_LISTS, DOMAIN

if TYPE_CHECKING:
    from .coordinator import AdifliCoordinator

_LOGGER = logging.getLogger(__name__)

ALERTS = "alerts"
STARTED = "started"
MET = "met"
# An event entity's state is the time of its event in milliseconds, and a
# state trigger ignores a change to the same state.
_APART = 0.002

type Fire = Callable[[str, dict[str, Any]], None]


def store_of(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")


def shekels(agorot: int) -> str:
    """Agorot as the sensors show money: "12.90"."""
    return f"{agorot // 100}.{agorot % 100:02d}"


class News:
    """Compares what the coordinator read with what was seen, and tells."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, coordinator: AdifliCoordinator
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._coordinator = coordinator
        self._store = store_of(hass, entry)
        # By list id: My Branch, the products held and the promotions seen.
        self._lists: dict[str, dict[str, Any]] = {}
        # By alert id; None until the alerts were read once.
        self._alerts: dict[str, dict[str, Any]] | None = None
        # The reads already compared. In memory only: after a restart the
        # store makes the second look a silent one.
        self._compared: dict[str, int] = {}
        self._listeners: dict[str, Fire] = {}

    async def async_load(self) -> None:
        saved = await self._store.async_load() or {}
        selected = {chosen[CONF_LIST_ID] for chosen in self._entry.data[CONF_LISTS]}
        # A list taken out and added again starts from a recorded read.
        self._lists = {
            list_id: seen
            for list_id, seen in saved.get("lists", {}).items()
            if list_id in selected
        }
        self._alerts = saved.get(ALERTS)
        if len(self._lists) != len(saved.get("lists", {})):
            await self._save()

    @callback
    def listen(self, key: str, fire: Fire) -> CALLBACK_TYPE:
        """Events of a list (by its id) or of the alerts go to `fire`."""
        self._listeners[key] = fire

        @callback
        def stop() -> None:
            self._listeners.pop(key, None)

        return stop

    @callback
    def announce(self) -> None:
        """Compare the new reads; fire what is new, then save.

        Not before Home Assistant runs: automations listen only from then,
        and news told to nobody would still count as told.
        """
        if self._hass.state is not CoreState.running:
            return
        # A failed poll leaves the last lists standing next to whatever
        # prices it did read: they are compared when a poll succeeds.
        if not self._coordinator.last_update_success:
            return
        before = (repr(self._lists), repr(self._alerts))
        events = [*self._new_promotions(), *self._met_alerts()]
        if events or before != (repr(self._lists), repr(self._alerts)):
            self._entry.async_create_task(self._hass, self._tell(events), "adifli news")

    async def _tell(self, events: list[tuple[str, str, dict[str, Any]]]) -> None:
        told: set[str] = set()
        for key, event_type, attributes in events:
            if (fire := self._listeners.get(key)) is None:
                continue
            if key in told:
                await asyncio.sleep(_APART)
            told.add(key)
            fire(event_type, attributes)
        await self._save()

    async def _save(self) -> None:
        await self._store.async_save({"lists": self._lists, ALERTS: self._alerts})

    def _new_promotions(self) -> list[tuple[str, str, dict[str, Any]]]:
        events = []
        now = dt_util.utcnow()
        for list_id, state in (self._coordinator.data or {}).items():
            serial = self._coordinator.price_reads(list_id)
            if state is None or self._compared.get(list_id) == serial:
                continue
            self._compared[list_id] = serial
            pricing = state.pricing
            my_branch = pricing["myBranch"] if pricing else None
            if not my_branch or my_branch["status"] != "current":
                # No read at all: the day the prices are back, the promotions
                # that ran all along are not news.
                continue
            before = self._lists.get(list_id)
            branch_id = my_branch["branch"]["id"]
            same_branch = before is not None and before["branch"] == branch_id
            held = set(before["products"]) if same_branch else set()
            seen: dict[str, str] = dict(before["promotions"]) if same_branch else {}
            items = {item["id"]: item for item in state.list["items"]}
            products: set[str] = set()
            shown: set[str] = set()
            for priced in pricing["items"]:
                item = items.get(priced["itemId"])
                if item is None or not item["exactProductId"]:
                    continue
                product = item["exactProductId"]
                products.add(product)
                promotion = priced["myBranch"] and priced["myBranch"]["promotion"]
                if not promotion:
                    continue
                key = f"{product}/{promotion['promotionId']}"
                shown.add(key)
                known = key in seen
                # A promotion that was extended ends when it now says.
                seen[key] = promotion["validity"]["endsAt"]
                if known:
                    continue
                # News only for an item that was there, unticked, when the
                # promotion started.
                if product in held and not item["done"]:
                    events.append(
                        (
                            list_id,
                            STARTED,
                            {
                                "item": priced["nameHe"]
                                or state.item_name(
                                    item, self._coordinator.names(list_id)
                                ),
                                "promotion": promotion["description"],
                                "ends": promotion["validity"]["endsAt"],
                                "restricted": bool(promotion["restrictions"]),
                                "branch": my_branch["branch"]["branchName"],
                            },
                        )
                    )
            self._lists[list_id] = {
                "branch": branch_id,
                "products": sorted(products),
                "promotions": {
                    key: ends
                    for key, ends in seen.items()
                    if key in shown or not _is_past(ends, now)
                },
            }
        return events

    def _met_alerts(self) -> list[tuple[str, str, dict[str, Any]]]:
        alerts = self._coordinator.alerts
        serial = self._coordinator.alert_reads
        if alerts is None or self._compared.get(ALERTS) == serial:
            return []
        self._compared[ALERTS] = serial
        events = []
        seen: dict[str, dict[str, Any]] = {}
        for alert in alerts:
            met = alert["met"]
            area = alert["area"]
            now = {
                "at": met["at"] if met else None,
                "target": alert["targetPriceAgorot"],
                # By `get`: an area of another kind may lack one of them.
                "area": [
                    area.get("latitude"),
                    area.get("longitude"),
                    area.get("radiusMeters"),
                ],
            }
            seen[alert["id"]] = now
            before = (self._alerts or {}).get(alert["id"])
            # A new alert, or one just edited, that is met at once is the
            # server's stamp and not a price that came down.
            if (
                not met
                or before is None
                or (before["target"], before["area"]) != (now["target"], now["area"])
                or before["at"] == now["at"]
            ):
                continue
            best = alert["currentBest"]
            events.append(
                (
                    ALERTS,
                    MET,
                    {
                        "product": alert["productName"],
                        "price": shekels(met["priceAgorot"]),
                        "target": shekels(alert["targetPriceAgorot"]),
                        "per_kg": alert["pricingUnit"] == "kg",
                        **(
                            {
                                "chain": best["chainName"],
                                "branch": best["branchName"],
                            }
                            if best and best["branchId"] == met["branchId"]
                            else {}
                        ),
                    },
                )
            )
        self._alerts = seen
        return events


def _is_past(ends: str, now) -> bool:
    parsed = dt_util.parse_datetime(ends)
    return parsed is None or parsed < now
