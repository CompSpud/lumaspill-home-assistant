"""The on/off switch."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import LumaspillCoordinator
from .client import LumaspillError


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the switch."""
    async_add_entities([LumaspillSwitch(entry.runtime_data, entry.entry_id)])


class LumaspillSwitch(CoordinatorEntity[LumaspillCoordinator], SwitchEntity):
    """Turns the TV lights on and off."""

    _attr_has_entity_name = True
    _attr_name = None  # use the device name
    _attr_icon = "mdi:television-ambient-light"

    def __init__(self, coordinator: LumaspillCoordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={("lumaspill", entry_id)},
            name="Lumaspill",
            manufacturer="Lumaspill",
            model="Fire TV app",
            sw_version=coordinator.data.get("version"),
        )

    @property
    def is_on(self) -> bool:
        """Whether the lights follow the screen."""
        return self.coordinator.data["on"]

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start following the screen."""
        await self._switch(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Hand the lights back to WLED."""
        await self._switch(False)

    async def _switch(self, on: bool) -> None:
        try:
            data = await self.coordinator.client.switch(on)
        except LumaspillError as err:
            raise HomeAssistantError(str(err)) from err
        self.coordinator.async_set_updated_data(data)
