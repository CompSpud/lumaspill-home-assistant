"""Lumaspill: screen-matched TV lights."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import room
from .client import LumaspillAuthError, LumaspillClient, LumaspillError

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
        self._told_tv = False
        self.client = LumaspillClient(
            async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_API_KEY]
        )

    async def _async_update_data(self) -> dict:
        try:
            data = await self.client.state()
        except LumaspillAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err  # offers to pair again
        except LumaspillError as err:
            raise UpdateFailed(str(err)) from err
        self._remember_id(data.get("id"))
        await self._share_lamps(data)
        return data

    async def _share_lamps(self, data: dict) -> None:
        """Once per start, as our address may have changed, and again if the TV forgot. Older apps have no "room"."""
        address = room.address(self.hass)
        if "room" not in data or not address or (self._told_tv and data["room"]):
            return
        try:
            await self.client.room(address, self.config_entry.data[room.CONF_WEBHOOK])
            self._told_tv = True
        except LumaspillError as err:
            self.logger.debug("Could not share the lamps: %s", err)  # tried again at the next update

    def _remember_id(self, tv_id: str | None) -> None:
        """Entries added before the TV had an ID get it here, so discovery recognises them."""
        entry = self.config_entry
        entries = self.hass.config_entries
        if tv_id and entry.unique_id is None and not entries.async_entry_for_domain_unique_id("lumaspill", tv_id):
            entries.async_update_entry(entry, unique_id=tv_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one TV."""
    coordinator = LumaspillCoordinator(hass, entry)
    room.register(hass, entry, coordinator)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove one TV."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
