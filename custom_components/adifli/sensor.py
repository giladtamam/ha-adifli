"""What the list costs: at My Branch, at the cheapest nearby branch, and the gap.

Amounts are Adifli's final prices in shekels. A Promotion is shown as a count
and never changes an amount.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AdifliConfigEntry
from .entity import AdifliListEntity

CURRENCY = "ILS"


def _my_branch_total(pricing: dict[str, Any]) -> Decimal | None:
    basket = pricing["basket"]["myBranch"]
    return Decimal(basket["amount"]) if basket else None


def _my_branch_attributes(pricing: dict[str, Any]) -> dict[str, Any]:
    basket = pricing["basket"]["myBranch"]
    my_branch = pricing["myBranch"]
    if not basket or not my_branch:
        return {}
    return {
        "chain_name": my_branch["branch"]["chainName"],
        "branch_name": my_branch["branch"]["branchName"],
        "matched_item_count": basket["matchedItemCount"],
        "total_item_count": basket["totalItemCount"],
    }


def _cheapest_total(pricing: dict[str, Any]) -> Decimal | None:
    """The lowest total nearby for the items My Branch prices.

    Adifli names a nearby branch only when it beats My Branch; otherwise My
    Branch is the cheapest.
    """
    cheapest = pricing["basket"]["cheapest"]
    return Decimal(cheapest["amount"]) if cheapest else _my_branch_total(pricing)


def _cheapest_attributes(pricing: dict[str, Any]) -> dict[str, Any]:
    cheapest = pricing["basket"]["cheapest"]
    if cheapest:
        branch = cheapest["branch"]
    elif pricing["basket"]["myBranch"] and pricing["myBranch"]:
        branch = pricing["myBranch"]["branch"]
    else:
        return {}
    return {
        "chain_name": branch["chainName"],
        "branch_name": branch["branchName"],
        "distance_meters": branch["distanceMeters"],
    }


def _saving(pricing: dict[str, Any]) -> Decimal | None:
    if not pricing["basket"]["myBranch"]:
        return None
    cheapest = pricing["basket"]["cheapest"]
    return Decimal(cheapest["saving"]) if cheapest else Decimal("0.00")


def _promoted(pricing: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item
        for item in pricing["items"]
        if item["myBranch"] and item["myBranch"]["promotion"]
    ]


@dataclass(frozen=True, kw_only=True)
class AdifliSensorDescription(SensorEntityDescription):
    value: Callable[[dict[str, Any]], Decimal | int | None]
    attributes: Callable[[dict[str, Any]], dict[str, Any]] = lambda pricing: {}


SENSORS = (
    AdifliSensorDescription(
        key="basket_my_branch",
        translation_key="basket_my_branch",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        suggested_display_precision=2,
        value=_my_branch_total,
        attributes=_my_branch_attributes,
    ),
    AdifliSensorDescription(
        key="cheapest_nearby_total",
        translation_key="cheapest_nearby_total",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        suggested_display_precision=2,
        value=_cheapest_total,
        attributes=_cheapest_attributes,
    ),
    AdifliSensorDescription(
        key="potential_saving",
        translation_key="potential_saving",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        suggested_display_precision=2,
        value=_saving,
    ),
    AdifliSensorDescription(
        key="items_on_promotion",
        translation_key="items_on_promotion",
        value=lambda pricing: len(_promoted(pricing)),
        attributes=lambda pricing: {
            "items": [
                {
                    "name": item["nameHe"],
                    "promotion": item["myBranch"]["promotion"]["description"],
                }
                for item in _promoted(pricing)
            ]
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AdifliConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    lists = [
        list_id for list_id, state in coordinator.data.items() if state is not None
    ]
    async_add_entities(
        [
            *(
                AdifliSensor(coordinator, list_id, description)
                for list_id in lists
                for description in SENSORS
            ),
            *(ItemsWithoutPrice(coordinator, list_id) for list_id in lists),
        ]
    )


class AdifliSensor(AdifliListEntity, SensorEntity):
    """One figure of the priced list."""

    entity_description: AdifliSensorDescription

    def __init__(self, coordinator, list_id: str, description) -> None:
        super().__init__(coordinator, list_id, description.key)
        self.entity_description = description

    @property
    def _pricing(self) -> dict[str, Any] | None:
        state = self.state_of_list
        return state.pricing if state else None

    @property
    def available(self) -> bool:
        """Unavailable too while the prices could not be read."""
        return super().available and self._pricing is not None

    @property
    def native_value(self) -> Decimal | int | None:
        pricing = self._pricing
        return self.entity_description.value(pricing) if pricing else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        pricing = self._pricing
        return self.entity_description.attributes(pricing) if pricing else {}


def free_text_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The items still to buy that name no catalog product, so have no price."""
    return [item for item in items if item["householdProductId"] and not item["done"]]


class ItemsWithoutPrice(AdifliListEntity, SensorEntity):
    """How many items wait for their product to be picked (Configure)."""

    _attr_translation_key = "items_without_price"

    def __init__(self, coordinator, list_id: str) -> None:
        super().__init__(coordinator, list_id, "items_without_price")

    @property
    def native_value(self) -> int | None:
        state = self.state_of_list
        return len(free_text_items(state.list["items"])) if state else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        state = self.state_of_list
        if not state:
            return {}
        return {
            "items": [
                item["householdProductName"]
                for item in free_text_items(state.list["items"])
            ]
        }
