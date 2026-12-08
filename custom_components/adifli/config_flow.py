"""Connect Adifli with a link code from the Adifli app, then pick the lists."""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_CODE, CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import (
    AdifliClient,
    AdifliError,
    AuthExpired,
    InvalidLinkCode,
    NotFound,
    RateLimited,
    Unavailable,
)
from .const import (
    CONF_ACCOUNT_ID,
    CONF_HOUSEHOLD_ID,
    CONF_LIST_ID,
    CONF_LISTS,
    DOMAIN,
)

CODE_SCHEMA = vol.Schema({vol.Required(CONF_CODE): str})


class AdifliConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry per Adifli account."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PickProductsFlow()

    def __init__(self) -> None:
        self._token: str | None = None
        self._account_id: str | None = None
        # "household id/list id" -> the label shown for it.
        self._choices: dict[str, str] = {}

    async def _exchange(self, code: str, errors: dict[str, str]) -> bool:
        """Trade the typed code for a session; on refusal say why."""
        client = AdifliClient(async_get_clientsession(self.hass))
        try:
            session = await client.exchange_link_code(code)
        except InvalidLinkCode:
            errors["base"] = "invalid_link_code"
        except RateLimited:
            errors["base"] = "rate_limited"
        except AdifliError:
            errors["base"] = "cannot_connect"
        else:
            self._token = session["token"]
            self._account_id = session["accountId"]
            return True
        return False

    async def _abort_connection(self, reason: str) -> ConfigFlowResult:
        """Abort, ending the session this flow made so none is left behind.

        Reconfigure uses the entry's own session, which stays.
        """
        if self.source != SOURCE_RECONFIGURE and self._token:
            with contextlib.suppress(AdifliError):
                await AdifliClient(
                    async_get_clientsession(self.hass), self._token
                ).logout()
        return self.async_abort(reason=reason)

    def _selected(self) -> list[str]:
        """The entry's lists that are still offered, when reconfiguring."""
        if self.source != SOURCE_RECONFIGURE:
            return []
        return [
            choice
            for chosen in self._get_reconfigure_entry().data[CONF_LISTS]
            if (choice := f"{chosen[CONF_HOUSEHOLD_ID]}/{chosen[CONF_LIST_ID]}")
            in self._choices
        ]

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and await self._exchange(
            user_input[CONF_CODE], errors
        ):
            await self.async_set_unique_id(self._account_id)
            if any(
                entry.unique_id == self._account_id
                for entry in self._async_current_entries()
            ):
                return await self._abort_connection("already_configured")
            return await self.async_step_lists()
        return self.async_show_form(
            step_id="user", data_schema=CODE_SCHEMA, errors=errors
        )

    async def async_step_lists(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the lists to bring in. Templates are not offered."""
        errors: dict[str, str] = {}
        if user_input is not None and user_input[CONF_LISTS]:
            lists = []
            for choice in user_input[CONF_LISTS]:
                household_id, list_id = choice.split("/")
                lists.append({CONF_HOUSEHOLD_ID: household_id, CONF_LIST_ID: list_id})
            if self.source == SOURCE_RECONFIGURE:
                return self.async_update_reload_and_abort(
                    self._get_reconfigure_entry(), data_updates={CONF_LISTS: lists}
                )
            return self.async_create_entry(
                title="Adifli",
                data={
                    CONF_TOKEN: self._token,
                    CONF_ACCOUNT_ID: self._account_id,
                    CONF_LISTS: lists,
                },
            )
        if user_input is not None:
            errors["base"] = "no_list_selected"
        if not self._choices:
            client = AdifliClient(async_get_clientsession(self.hass), self._token)
            try:
                households = await client.households()
                for household in households:
                    prefix = (
                        f"{household['name']} · "
                        if len(households) > 1 and household["name"]
                        else ""
                    )
                    for summary in await client.lists(household["id"]):
                        if not summary["isTemplate"]:
                            self._choices[f"{household['id']}/{summary['id']}"] = (
                                f"{prefix}{summary['name']}"
                            )
            except AuthExpired:
                # Home Assistant starts no reauth while a reconfigure runs;
                # the next poll, within a minute, asks to reconnect.
                return self.async_abort(reason="reauth_needed")
            except AdifliError:
                return await self._abort_connection("cannot_connect")
        if not self._choices:
            return await self._abort_connection("no_lists")
        return self.async_show_form(
            step_id="lists",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LISTS, default=self._selected()): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=value, label=label)
                                for value, label in self._choices.items()
                            ],
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change which lists are brought in."""
        self._token = self._get_reconfigure_entry().data[CONF_TOKEN]
        return await self.async_step_lists()

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The connection ended: a new code from the same account renews it."""
        errors: dict[str, str] = {}
        if user_input is not None and await self._exchange(
            user_input[CONF_CODE], errors
        ):
            if self._account_id != self._get_reauth_entry().unique_id:
                return await self._abort_connection("wrong_account")
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data_updates={CONF_TOKEN: self._token}
            )
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=CODE_SCHEMA, errors=errors
        )


# The catalog search takes this many characters.
SEARCH_MIN, SEARCH_MAX = 3, 120


def _failure(error: AdifliError) -> str:
    return (
        "cannot_connect" if isinstance(error, (Unavailable, RateLimited)) else "refused"
    )


class PickProductsFlow(OptionsFlow):
    """Configure: pick the exact product of a free-text item, so it has a price.

    It stores nothing. Each pick replaces the item in Adifli, then the next
    item is offered.
    """

    def __init__(self) -> None:
        # "list id/item id" -> the item, with where it is and its label.
        self._items: dict[str, dict[str, Any]] = {}
        self._chosen: dict[str, Any] = {}
        self._products: dict[str, dict[str, Any]] = {}
        self._picked = False

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Which item?"""
        if user_input is not None and user_input["item"] in self._items:
            self._chosen = self._items[user_input["item"]]
            return await self._search(self._chosen["name"], "init")
        return await self._offer_items({})

    @property
    def _coordinator(self) -> Any:
        """The entry's coordinator; None while the entry is not loaded."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return None
        return self.config_entry.runtime_data

    async def _offer_items(self, errors: dict[str, str]) -> ConfigFlowResult:
        if self._coordinator is None:
            return self.async_abort(reason="not_loaded")
        client = self._coordinator.client
        self._items = {}
        try:
            for selected in self.config_entry.data[CONF_LISTS]:
                try:
                    current = await client.list(
                        selected[CONF_HOUSEHOLD_ID], selected[CONF_LIST_ID]
                    )
                except NotFound:
                    continue
                for item in current["items"]:
                    if item["householdProductId"] and not item["done"]:
                        self._items[f"{current['id']}/{item['id']}"] = {
                            "household_id": selected[CONF_HOUSEHOLD_ID],
                            "list_id": current["id"],
                            "item_id": item["id"],
                            "name": item["householdProductName"],
                            "label": f"{item['householdProductName']} ({current['name']})",
                            # Products this list already holds are not offered.
                            "on_list": {
                                other["exactProductId"]
                                for other in current["items"]
                                if other["exactProductId"] and not other["done"]
                            },
                        }
        except AuthExpired:
            return self._reconnect()
        except AdifliError:
            return self.async_abort(reason="cannot_connect")
        if not self._items:
            return self.async_abort(
                reason="all_matched" if self._picked else "no_items"
            )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required("item"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=key, label=item["label"])
                                for key, item in self._items.items()
                            ],
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_search(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Other words to search for, when the item's name found nothing."""
        if not self._chosen:
            return await self._offer_items({})
        if user_input is None:
            return self._search_form({})
        return await self._search(user_input["text"], "search")

    def _search_form(self, errors: dict[str, str]) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="search",
            data_schema=vol.Schema({vol.Required("text"): str}),
            description_placeholders={"item": self._chosen["name"]},
            errors=errors,
        )

    async def _search(self, text: str, step: str) -> ConfigFlowResult:
        """Search the catalog; show the products, or ask for other words."""
        text = text.strip()
        if not SEARCH_MIN <= len(text) <= SEARCH_MAX:
            return self._search_form(
                {"base": "search_length"} if step == "search" else {}
            )
        coordinator = self._coordinator
        if coordinator is None:
            return self.async_abort(reason="not_loaded")
        state = coordinator.data.get(self._chosen["list_id"])
        my_branch = state.pricing["myBranch"] if state and state.pricing else None
        # Only what My Branch sells, while its prices are current.
        branch_id = (
            my_branch["branch"]["id"]
            if my_branch and my_branch["status"] == "current"
            else None
        )
        try:
            try:
                products = await coordinator.client.resolve(text, branch_id)
            except (AuthExpired, NotFound, Unavailable, RateLimited):
                raise
            except AdifliError:
                # A branch the catalog no longer knows: search all of it.
                if branch_id is None:
                    raise
                products = await coordinator.client.resolve(text, None)
        except AuthExpired:
            return self._reconnect()
        except AdifliError as error:
            errors = {"base": _failure(error)}
            if step == "search":
                return self._search_form(errors)
            return await self._offer_items(errors)
        self._products = {
            product["id"]: product
            for product in products
            if product["id"] not in self._chosen["on_list"]
        }
        if not self._products:
            return self._search_form(
                {"base": "nothing_found"} if step == "search" else {}
            )
        return self._product_form({})

    def _product_form(self, errors: dict[str, str]) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="product",
            data_schema=vol.Schema(
                {
                    vol.Required("product"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(
                                    value=product["id"],
                                    label=" · ".join(
                                        part
                                        for part in (
                                            product["nameHe"],
                                            product["brand"],
                                            product["size"],
                                        )
                                        if part
                                    ),
                                )
                                for product in self._products.values()
                            ],
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            description_placeholders={"item": self._chosen["name"]},
            errors=errors,
        )

    async def async_step_product(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Which product? The item is replaced by it, in its place."""
        if not self._chosen:
            return await self._offer_items({})
        product = self._products.get((user_input or {}).get("product", ""))
        if product is None:
            return self._product_form({})
        by_weight = product["pricingUnit"] == "kg"

        async def matched(old: dict[str, Any]) -> dict[str, Any]:
            return {
                "exactProductId": product["id"],
                # A product by weight has a weight, any other a quantity.
                **(
                    {"estimatedWeightKg": old["estimatedWeightKg"] or "1"}
                    if by_weight
                    else {"quantity": old["quantity"]}
                    if old["quantity"]
                    else {}
                ),
                **({"notes": old["notes"]} if old["notes"] else {}),
            }

        coordinator = self._coordinator
        if coordinator is None:
            return self.async_abort(reason="not_loaded")
        try:
            await coordinator.replace_item(
                self._chosen["household_id"],
                self._chosen["list_id"],
                self._chosen["item_id"],
                matched,
                name=product["nameHe"],
                only_open=True,
            )
        except AuthExpired:
            return self._reconnect()
        except NotFound:
            await coordinator.async_refresh()
            return await self._offer_items({"base": "item_gone"})
        except AdifliError as error:
            # Back to the items, read again: the list is as Adifli has it.
            await coordinator.async_refresh()
            return await self._offer_items({"base": _failure(error)})
        self._picked = True
        await coordinator.async_refresh()
        return await self._offer_items({})

    def _reconnect(self) -> ConfigFlowResult:
        self.config_entry.async_start_reauth(self.hass)
        return self.async_abort(reason="reauth_needed")
