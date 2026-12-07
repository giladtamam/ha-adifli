"""Adifli: a household's shopping lists and their prices in Home Assistant."""

from __future__ import annotations

import contextlib

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import AdifliClient, AdifliError
from .const import CONF_LIST_ID, CONF_LISTS, DOMAIN
from .coordinator import AdifliCoordinator

PLATFORMS = [Platform.SENSOR, Platform.TODO]

type AdifliConfigEntry = ConfigEntry[AdifliCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: AdifliConfigEntry) -> bool:
    client = AdifliClient(async_get_clientsession(hass), entry.data[CONF_TOKEN])
    coordinator = AdifliCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    # A list taken out by Reconfigure leaves with its entities.
    selected = {(DOMAIN, chosen[CONF_LIST_ID]) for chosen in entry.data[CONF_LISTS]}
    devices = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
        if not device.identifiers & selected:
            devices.async_update_device(
                device.id, remove_config_entry_id=entry.entry_id
            )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AdifliConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: AdifliConfigEntry) -> None:
    """End the connection, so it leaves the list in the Adifli app.

    Removal never waits on this: a connection left behind ends by itself
    after 30 days without use.
    """
    client = AdifliClient(async_get_clientsession(hass), entry.data[CONF_TOKEN])
    with contextlib.suppress(AdifliError):
        await client.logout()
