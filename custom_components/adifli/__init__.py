"""Adifli: a household's shopping lists and their prices in Home Assistant."""

from __future__ import annotations

import contextlib

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import AdifliClient, AdifliError
from .card import async_setup_card
from .const import CONF_LIST_ID, CONF_LISTS, DOMAIN
from .coordinator import AdifliCoordinator
from .habits import Habits, habits_store_of
from .images import Images, images_store_of
from .news import News, store_of

PLATFORMS = [Platform.EVENT, Platform.SENSOR, Platform.TODO]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type AdifliConfigEntry = ConfigEntry[AdifliCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    await async_setup_card(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AdifliConfigEntry) -> bool:
    client = AdifliClient(async_get_clientsession(hass), entry.data[CONF_TOKEN])
    coordinator = AdifliCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    coordinator.news = News(hass, entry, coordinator)
    await coordinator.news.async_load()
    coordinator.habits = Habits(hass, entry, coordinator)
    await coordinator.habits.async_load()
    coordinator.images = Images(hass, entry, coordinator)
    await coordinator.images.async_load()
    entry.runtime_data = coordinator
    # A list taken out by Reconfigure leaves with its entities. The
    # connection's own device (the price alerts) stays.
    selected = {(DOMAIN, chosen[CONF_LIST_ID]) for chosen in entry.data[CONF_LISTS]}
    selected.add((DOMAIN, entry.entry_id))
    devices = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
        if not device.identifiers & selected:
            devices.async_update_device(
                device.id, remove_config_entry_id=entry.entry_id
            )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # From here the events have their entities: after every poll, and once
    # now for the first read.
    entry.async_on_unload(coordinator.async_add_listener(coordinator.news.announce))
    coordinator.news.announce()
    entry.async_on_unload(coordinator.async_add_listener(coordinator.images.after_poll))
    entry.async_on_unload(coordinator.async_add_listener(coordinator.habits.after_poll))
    coordinator.habits.after_poll()
    coordinator.images.after_poll()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AdifliConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        for ended in list(entry.runtime_data.card_ended):
            ended()
        entry.runtime_data.card_ended.clear()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: AdifliConfigEntry) -> None:
    """End the connection, so it leaves the list in the Adifli app.

    Removal never waits on this: a connection left behind ends by itself
    after 30 days without use.
    """
    client = AdifliClient(async_get_clientsession(hass), entry.data[CONF_TOKEN])
    with contextlib.suppress(AdifliError):
        await client.logout()
    await store_of(hass, entry).async_remove()
    await images_store_of(hass, entry).async_remove()
    await habits_store_of(hass, entry).async_remove()
