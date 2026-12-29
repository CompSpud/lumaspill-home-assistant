"""Runs the integration inside a real Home Assistant core, against a stand-in TV.

D:/Python/ha-test/Scripts/python.exe -m pytest tests
Set LUMASPILL_HOST and LUMASPILL_KEY to also read the state of a real TV.
"""

import asyncio
from ipaddress import ip_address
import os
from pathlib import Path
import shutil
import sys

from aiohttp import web
import pytest

from homeassistant import auth, loader
from homeassistant.components.network.network import async_get_network
from homeassistant.config_entries import ConfigEntries, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from homeassistant.helpers import (
    area_registry, category_registry, device_registry, entity, entity_registry,
    floor_registry, frame, issue_registry, label_registry, translation,
)
from homeassistant.setup import async_setup_component

SOURCE = Path(__file__).parent.parent / "custom_components"
KEY = "abcdefgh2345"
ENTITY = "switch.lumaspill"
TV_ID = "0123456789abcdef0123456789abcdef"
TOKEN = "f" * 32


class FakeTv:
    """Answers like Control.kt."""

    def __init__(self):
        self.on = False
        self.works = True
        self.posts = []
        self.key = KEY
        self.id = TV_ID  # None for an app older than pairing
        self.start = 200  # what a new pairing request gets
        self.answer = 202  # what asking for the key gets: 202 until someone answers

    async def pair(self, request):
        if self.id is None:
            return web.json_response({}, status=401)
        header = request.headers.get("X-Lumaspill-Pair")
        if request.method == "POST":
            assert header == "new"
            return web.json_response({"token": TOKEN, "code": "0427"} if self.start == 200 else {}, status=self.start)
        assert header == TOKEN
        return web.json_response({"key": self.key} if self.answer == 200 else {}, status=self.answer)

    async def handle(self, request):
        if request.headers.get("X-Lumaspill-Key") != self.key:
            return web.json_response({}, status=401)
        if request.method == "POST":
            body = await request.text()
            self.posts.append((body, request.headers.get("Content-Length")))
            if self.works:
                self.on = body == "on"
        code = 503 if request.method == "POST" and not self.works else 200
        data = {"on": self.on, "version": "0.9"}
        return web.json_response(data | ({"id": self.id} if self.id else {}), status=code)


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
    hass.auth = await auth.auth_manager_from_config(hass, [], [])
    web_server = {"http": {"server_host": ["127.0.0.1"], "server_port": 18125}}
    assert await async_setup_component(hass, "http", web_server)
    await hass.async_start()
    return hass


async def start_tv(port=8765):
    tv = FakeTv()
    app = web.Application()
    app.router.add_route("*", "/", tv.handle)
    app.router.add_route("*", "/pair", tv.pair)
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


def found(host="127.0.0.1", tv_id=TV_ID, *more):
    addresses = [ip_address(a) for a in (*more, host)]
    return ZeroconfServiceInfo(
        ip_address=addresses[0], ip_addresses=addresses, port=8765, hostname="tv.local.",
        type="_lumaspill._tcp.local.", name="LumaSpill 012345._lumaspill._tcp.local.",
        properties={"id": tv_id, "name": "Bedroom TV"})


async def discover(hass, info):
    return await hass.config_entries.flow.async_init("lumaspill", context={"source": "zeroconf"}, data=info)


async def submit(hass, flow, data=None):
    return await hass.config_entries.flow.async_configure(flow["flow_id"], {} if data is None else data)


async def answered(hass, tv, flow, answer):
    """Answer on the TV, then let Home Assistant notice, as its page does."""
    tv.answer = answer
    await asyncio.sleep(1.2)
    await hass.async_block_till_done()
    if flow["flow_id"] in [f["flow_id"] for f in hass.config_entries.flow.async_progress()]:
        result = await hass.config_entries.flow.async_configure(flow["flow_id"])
        await hass.async_block_till_done()
        return result
    return None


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
        assert entry.data.items() >= {"host": "127.0.0.1", "api_key": KEY}.items()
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


async def test_discovery_and_pairing(tmp_path):
    hass = await start_hass(tmp_path)
    tv, runner = await start_tv()
    try:
        types = await loader.async_get_zeroconf(hass)
        assert [m["domain"] for m in types["_lumaspill._tcp.local."]] == ["lumaspill"]

        # Nothing reaches the TV until Submit. IPv4 is used even when IPv6 comes first.
        flow = await discover(hass, found("127.0.0.1", TV_ID, "fd00::5"))
        assert flow["step_id"] == "confirm" and flow["description_placeholders"] == {"name": "Bedroom TV", "host": "127.0.0.1"}
        assert (await discover(hass, found()))["reason"] == "already_in_progress"

        # Each problem is explained on a form that lets you try again.
        for tv.start, error in ((409, "open_app"), (429, "pairing_busy"), (500, "cannot_connect")):
            assert (await submit(hass, flow))["errors"] == {"base": error}
        tv.start = 200
        for answer, error in ((403, "pairing_denied"), (410, "pairing_expired")):
            tv.answer = 202
            waiting = await submit(hass, flow)
            assert waiting["type"] == "progress" and waiting["description_placeholders"] == {"code": "0427"}
            result = await answered(hass, tv, flow, answer)
            assert result["step_id"] == "confirm" and result["errors"] == {"base": error}

        # Allow finishes it with nothing typed.
        tv.answer = 202
        await submit(hass, flow)
        await answered(hass, tv, flow, 200)
        entry, = hass.config_entries.async_entries("lumaspill")
        assert entry.state is ConfigEntryState.LOADED and entry.title == "Bedroom TV"
        assert entry.unique_id == TV_ID and entry.data.items() >= {"host": "127.0.0.1", "api_key": KEY}.items()
        assert hass.states.get(ENTITY).state == "off"

        # A new address updates the same entry.
        assert (await discover(hass, found("127.0.0.3")))["reason"] == "already_configured"
        await hass.async_block_till_done()
        assert entry.data.items() >= {"host": "127.0.0.3", "api_key": KEY}.items()
        assert (await discover(hass, found()))["reason"] == "already_configured"
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED

        # Reinstalling Lumaspill changes its key and ID. Home Assistant asks to pair again and keeps the entry.
        tv.key, tv.id, tv.answer = "newkey234567", "e" * 32, 202
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        flow, = hass.config_entries.flow.async_progress()
        assert flow["context"]["source"] == "reauth" and flow["step_id"] == "confirm"
        assert (await discover(hass, found(tv_id=tv.id)))["reason"] == "already_configured"
        await submit(hass, flow)
        await answered(hass, tv, flow, 200)
        assert not hass.config_entries.flow.async_progress()
        assert entry.data["api_key"] == tv.key and entry.unique_id == tv.id
        assert hass.config_entries.async_entries("lumaspill") == [entry]
        assert hass.states.get(ENTITY).state == "off"
    finally:
        await runner.cleanup()
        await hass.async_stop(force=True)


async def test_typed_address(tmp_path):
    hass = await start_hass(tmp_path)
    tv, runner = await start_tv()
    try:
        # An older app cannot pair, but its key still works. The entry gets its ID once the app is updated.
        tv.id = None
        flow = await hass.config_entries.flow.async_init("lumaspill", context={"source": "user"})
        assert (await submit(hass, flow, {"host": "127.0.0.1"}))["errors"] == {"base": "pairing_unsupported"}
        entry = (await submit(hass, flow, {"host": "127.0.0.1", "api_key": KEY}))["result"]
        await hass.async_block_till_done()
        assert entry.unique_id is None and entry.state is ConfigEntryState.LOADED
        tv.id = TV_ID
        assert (await discover(hass, found()))["reason"] == "already_configured"
        await entry.runtime_data.async_refresh()
        assert entry.unique_id == TV_ID
        await hass.config_entries.async_remove(entry.entry_id)

        # An address without a key asks on the TV.
        flow = await hass.config_entries.flow.async_init("lumaspill", context={"source": "user"})
        assert (await submit(hass, flow, {"host": "127.0.0.1"}))["type"] == "progress"
        await answered(hass, tv, flow, 200)
        entry, = hass.config_entries.async_entries("lumaspill")
        assert entry.unique_id == TV_ID and entry.data["api_key"] == KEY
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
