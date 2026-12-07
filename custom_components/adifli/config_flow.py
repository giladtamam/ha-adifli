"""Connect Adifli with a link code from the Adifli app, then pick the lists."""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_CODE, CONF_TOKEN
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import AdifliClient, AdifliError, AuthExpired, InvalidLinkCode, RateLimited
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
