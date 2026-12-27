"""Runs the integration inside a real Home Assistant core, against a stand-in TV.

python -m pytest tests
Set LUMASPILL_HOST and LUMASPILL_KEY to also read the state of a real TV.
"""

import asyncio
import os
from pathlib import Path
import shutil
import sys

from aiohttp import web
import pytest

from homeassistant import loader
from homeassistant.components.network.network import async_get_network
from homeassistant.config_entries import ConfigEntries, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    area_registry, category_registry, device_registry, entity, entity_registry,
    floor_registry, frame, issue_registry, label_registry, translation,
)

SOURCE = Path(__file__).parent.parent / "custom_components"
KEY = "abcdefgh2345"
ENTITY = "switch.lumaspill"


class FakeTv:
    """Answers like Control.kt."""

    def __init__(self):
        self.on = False
        self.works = True
        self.posts = []

    async def handle(self, request):
        if request.headers.get("X-Lumaspill-Key") != KEY:
            return web.json_response({}, status=401)
        if request.method == "POST":
            body = await request.text()
            self.posts.append((body, request.headers.get("Content-Length")))
            if self.works:
                self.on = body == "on"
        code = 503 if request.method == "POST" and not self.works else 200
        return web.json_response({"on": self.on, "version": "0.9"}, status=code)


@pytest.fixture
def event_loop_policy():
    return asyncio.WindowsSelectorEventLoopPolicy() if sys.platform == "win32" else asyncio.DefaultEventLoopPolicy()


async def start_hass(tmp_path):
    shutil.copytree(SOURCE, tmp_path / "custom_components", ignore=shutil.ignore_patterns("__pycache__"))
    for name in [n for n in sys.modules if n.split(".")[0] == "custom_components"]:
        del sys.modules[name]
    sys.path.insert(0, str(tmp_path))
    hass = HomeAssistant(str(tmp_path))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    entity.async_setup(hass)
    frame.async_setup(hass)
    translation.async_setup(hass)
    hass.config_entries = ConfigEntries(hass, {})
    device_registry.async_setup(hass)
    registries = (area_registry, category_registry, device_registry, entity_registry,
                  floor_registry, issue_registry, label_registry)
    # These wait for each other, so load them together.
    await asyncio.gather(hass.config_entries.async_initialize(), *(r.async_load(hass) for r in registries))
    await async_get_network(hass)  # a normal start always does this
    await hass.async_start()
    return hass


async def start_tv(port=8765):
    tv = FakeTv()
    app = web.Application()
    app.router.add_route("*", "/", tv.handle)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return tv, runner


async def add(hass, host, key):
    flow = await hass.config_entries.flow.async_init("lumaspill", context={"source": "user"})
    assert flow["type"] == "form" and not flow["errors"]
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"host": host, "api_key": key})
    await hass.async_block_till_done()
    return result


async def press(hass, service):
    await hass.services.async_call("switch", service, {"entity_id": ENTITY}, blocking=True)
    return hass.states.get(ENTITY).state


async def test_everything(tmp_path):
    hass = await start_hass(tmp_path)
    tv, runner = await start_tv()
    try:
        # The form explains problems and lets you try again.
        assert (await add(hass, "127.0.0.1", "wrong"))["errors"] == {"base": "invalid_auth"}
        assert (await add(hass, "127.0.0.2", KEY))["errors"] == {"base": "cannot_connect"}
        # The address works exactly as the TV shows it.
        result = await add(hass, " http://127.0.0.1:8765 ", KEY.upper())
        assert result["type"] == "create_entry", result
        entry = result["result"]
        assert entry.state is ConfigEntryState.LOADED
        assert entry.data == {"host": "127.0.0.1", "api_key": KEY}
        assert (await add(hass, "127.0.0.1", KEY))["reason"] == "already_configured"

        state = hass.states.get(ENTITY)
        assert state.state == "off" and state.name == "Lumaspill"
        device, = device_registry.async_entries_for_config_entry(device_registry.async_get(hass), entry.entry_id)
        assert device.name == "Lumaspill" and device.sw_version == "0.9"

        assert await press(hass, "turn_on") == "on" and tv.on
        assert await press(hass, "turn_off") == "off" and not tv.on
        assert tv.posts == [("on", "2"), ("off", "3")]

        # A change made with the remote shows at the next poll.
        tv.on = True
        await entry.runtime_data.async_refresh()
        assert hass.states.get(ENTITY).state == "on"

        # A refused change is reported and the state stays true.
        tv.works = False
        with pytest.raises(HomeAssistantError, match="could not do that"):
            await press(hass, "turn_off")
        assert hass.states.get(ENTITY).state == "on"
        tv.works = True

        # TV switched off, then back.
        await runner.cleanup()
        await entry.runtime_data.async_refresh()
        assert hass.states.get(ENTITY).state == "unavailable"
        tv, runner = await start_tv()
        await entry.runtime_data.async_refresh()
        assert hass.states.get(ENTITY).state == "off"

        # Reconfigure keeps the same entity.
        flow = await hass.config_entries.flow.async_init(
            "lumaspill", context={"source": "reconfigure", "entry_id": entry.entry_id})
        result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"host": "localhost", "api_key": KEY})
        await hass.async_block_till_done()
        assert result["reason"] == "reconfigure_successful" and entry.data["host"] == "localhost"
        assert hass.states.get(ENTITY).state == "off"

        assert await hass.config_entries.async_unload(entry.entry_id)
    finally:
        await runner.cleanup()
        await hass.async_stop(force=True)


@pytest.mark.skipif("LUMASPILL_HOST" not in os.environ, reason="no real TV given")
async def test_reads_real_tv(tmp_path):
    hass = await start_hass(tmp_path)
    try:
        result = await add(hass, os.environ["LUMASPILL_HOST"], os.environ["LUMASPILL_KEY"])
        assert result["type"] == "create_entry", result
        assert result["result"].state is ConfigEntryState.LOADED
        print("real TV:", hass.states.get(ENTITY).state, result["result"].runtime_data.data)
    finally:
        await hass.async_stop(force=True)
