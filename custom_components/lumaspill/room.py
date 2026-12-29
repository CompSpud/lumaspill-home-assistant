"""Lets the TV colour lamps in Home Assistant, so they follow the picture.

The TV calls a webhook whose ID only it knows, so it needs no access token. Through it, the TV can list the lights, and
change those picked in LumaSpill on the TV, and nothing else. Every answer that worked starts with "ok", as Home Assistant also answers unknown IDs.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import TYPE_CHECKING

from aiohttp import web

from homeassistant.components import webhook
from homeassistant.components.light import (
    ATTR_BRIGHTNESS, ATTR_COLOR_MODE, ATTR_COLOR_TEMP_KELVIN, ATTR_EFFECT, ATTR_HS_COLOR, ATTR_RGB_COLOR,
    ATTR_RGBW_COLOR, ATTR_RGBWW_COLOR, ATTR_SUPPORTED_COLOR_MODES, ATTR_TRANSITION, ATTR_XY_COLOR, ColorMode,
    color_supported,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_ON, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.state import async_reproduce_state

from .client import LumaspillError

if TYPE_CHECKING:
    from . import LumaspillCoordinator

_LOGGER = logging.getLogger(__name__)
CONF_WEBHOOK = "webhook_id"
SECONDS = 4  # the TV gives up after 5
KEPT = (ATTR_BRIGHTNESS, ATTR_COLOR_MODE, ATTR_COLOR_TEMP_KELVIN, ATTR_EFFECT, ATTR_HS_COLOR, ATTR_RGB_COLOR,
        ATTR_RGBW_COLOR, ATTR_RGBWW_COLOR, ATTR_XY_COLOR)


def register(hass: HomeAssistant, entry: ConfigEntry, coordinator: LumaspillCoordinator) -> None:
    """Listen to one TV until the entry is unloaded."""
    if CONF_WEBHOOK not in entry.data:
        data = {**entry.data, CONF_WEBHOOK: webhook.async_generate_id()}
        hass.config_entries.async_update_entry(entry, data=data)
    webhook_id = entry.data[CONF_WEBHOOK]  # changing the address or key drops it from the entry before unloading
    webhook.async_register(hass, "lumaspill", "LumaSpill room lights", webhook_id, Lamps(coordinator).handle,
                           local_only=True, allowed_methods=["POST"])
    entry.async_on_unload(lambda: webhook.async_unregister(hass, webhook_id))


def address(hass: HomeAssistant) -> str | None:
    """The port, as the TV sees our address for itself. With HTTPS the name has to match, so then all of it."""
    api = hass.config.api
    if api is None:
        return None
    if not api.use_ssl:
        return str(api.port)
    try:
        return get_url(hass, require_ssl=True, allow_cloud=False)
    except NoURLAvailableError:
        return None


class Lamps:
    """The lamps one TV may change."""

    def __init__(self, coordinator: LumaspillCoordinator) -> None:
        self._coordinator = coordinator
        self._held: set[str] = set()  # still to be put back, even if removed on the TV meanwhile

    async def _picked(self, lamp: str) -> bool:
        """Ask the TV if the last update did not have it, as it may have been picked since."""
        if lamp in self._held or lamp in ((self._coordinator.data or {}).get("lamps") or []):
            return True
        return lamp in ((await self._coordinator.client.state()).get("lamps") or [])

    async def handle(self, hass: HomeAssistant, webhook_id: str, request: web.Request) -> web.Response:
        """The first line says what to do, the second to which light."""
        what, lamp, *rest = [*(await request.text()).split("\n"), ""]
        if what == "list":
            return web.Response(text="\n".join(["ok", *_list(hass)]))
        try:
            async with asyncio.timeout(SECONDS):
                if not lamp or not await self._picked(lamp):
                    return web.Response(status=403)
        except (LumaspillError, TimeoutError):
            return web.Response(status=503)
        answer = await _change(hass, what, lamp, rest)
        if answer.status == 200 and what == "start":
            self._held.add(lamp)
        elif answer.status == 200 and what == "end":
            self._held.discard(lamp)
        return answer


async def _change(hass: HomeAssistant, what: str, lamp: str, rest: list[str]) -> web.Response:
    registry = er.async_get(hass)
    entity_id = er.async_resolve_entity_id(registry, lamp)
    if entity_id and not entity_id.startswith("light."):
        return web.Response(status=403)
    state = hass.states.get(entity_id) if entity_id else None
    if state is None:
        # Gone for good, or only not loaded yet.
        waiting = not hass.is_running or (entity_id and registry.async_get(entity_id))
        return web.Response(status=503 if waiting else 404)
    try:
        async with asyncio.timeout(SECONDS):
            if what == "start":
                if state.state not in (STATE_ON, STATE_OFF):
                    return web.Response(status=503)
                return web.Response(text="ok\n" + _save(state))
            if what == "colour":
                await _colour(hass, state, *(int(v) for v in rest[0].split()))
            elif what == "end":
                await _restore(hass, state.entity_id, rest[0])
            else:
                return web.Response(status=400)
    except (ValueError, TypeError, IndexError):
        return web.Response(status=400)
    except (HomeAssistantError, TimeoutError) as err:
        _LOGGER.debug("%s did not change: %s", lamp, err)
        return web.Response(status=503)
    return web.Response(text="ok")


def _list(hass: HomeAssistant) -> list[str]:
    """Lights that can dim, as ID, name, room and whether they do colour. The ID is one that outlives renaming if there is one.

    WLED is left out, as the TV reaches it directly and it may be the strip itself.
    """
    registry, devices, areas = er.async_get(hass), dr.async_get(hass), ar.async_get(hass)
    found = []
    for state in hass.states.async_all("light"):
        known = registry.async_get(state.entity_id)
        modes = set(state.attributes.get(ATTR_SUPPORTED_COLOR_MODES) or [])
        if known and (known.hidden or known.platform == "wled") or not modes - {ColorMode.ONOFF, ColorMode.UNKNOWN}:
            continue
        area_id = known and known.area_id
        if known and not area_id and known.device_id and (device := devices.async_get(known.device_id)):
            area_id = device.area_id
        area = areas.async_get_area(area_id) if area_id else None
        found.append((known.id if known else state.entity_id, _line(state.name) or state.entity_id,
                      _line(area.name) if area else "", "colour" if color_supported(modes) else "white"))
    return ["\t".join(f) for f in sorted(found, key=lambda f: _order(f[1]))]


def _order(name: str) -> list:
    """Puts Bulb 5 before Bulb 13."""
    return [int(p) if i % 2 else p for i, p in enumerate(re.split(r"(\d+)", name.casefold()))]


def _line(text: str) -> str:
    return " ".join(text.split())


def _save(state: State) -> str:
    kept = {k: state.attributes[k] for k in KEPT if state.attributes.get(k) is not None}
    return json.dumps({"state": state.state, "attributes": kept})


async def _colour(hass: HomeAssistant, state: State, r: int, g: int, b: int, brightness: int, fade: int) -> None:
    data = {ATTR_ENTITY_ID: state.entity_id, ATTR_BRIGHTNESS: brightness}
    if fade:
        data[ATTR_TRANSITION] = fade / 1000
    if color_supported(state.attributes.get(ATTR_SUPPORTED_COLOR_MODES)):
        data[ATTR_RGB_COLOR] = (r, g, b)
    await hass.services.async_call("light", SERVICE_TURN_ON, data, blocking=True)


async def _restore(hass: HomeAssistant, entity_id: str, saved: str) -> None:
    before = json.loads(saved)
    if not isinstance(before, dict) or before.get("state") not in (STATE_ON, STATE_OFF):
        raise ValueError("not a saved light")
    attributes = {k: v for k, v in dict(before.get("attributes") or {}).items() if k in KEPT}
    # Without a fade, as IKEA bulbs drop the colour if the brightness is to fade too.
    await async_reproduce_state(hass, State(entity_id, before["state"], attributes))
