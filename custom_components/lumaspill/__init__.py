"""Lumaspill: screen-matched TV lights."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import LumaspillClient, LumaspillError

PLATFORMS = [Platform.SWITCH]


class LumaspillCoordinator(DataUpdateCoordinator[dict]):
    """Polls the TV, so changes made with the remote show up too."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            logging.getLogger(__name__),
            config_entry=entry,
            name="Lumaspill",
            update_interval=timedelta(seconds=10),
        )
        self.client = LumaspillClient(
            async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_API_KEY]
        )

    async def _async_update_data(self) -> dict:
        try:
            return await self.client.state()
        except LumaspillError as err:
            raise UpdateFailed(str(err)) from err


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one TV."""
    coordinator = LumaspillCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove one TV."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
