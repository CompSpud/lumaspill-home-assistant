"""Runs the integration's lamp list inside a real Home Assistant core, with pretend lamps and a stand-in TV.

D:/Python/ha-test/Scripts/python.exe -m pytest tests/test_room.py
"""

import asyncio
from pathlib import Path
import shutil
import sys

import aiohttp
from aiohttp import web
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
import pretend_ha

from homeassistant.helpers import area_registry as ar, entity_registry as er

KEY = "abcdefgh2345"
PORT = 18124


class Tv:
    def __init__(self):
        self.told = []
        self.lamps = []
        self.asked = 0
        self.room = False  # None for an app older than this

    async def state(self, request):
        self.asked += 1
        assert request.headers["X-Lumaspill-Key"] == KEY
        return web.json_response({"on": False, "version": "1.9", "id": "tv"} | ({} if self.room is None else {"room": self.room, "lamps": self.lamps}))

    async def link(self, request):
        assert request.headers["X-Lumaspill-Key"] == KEY
        self.told.append((await request.text()).split("\n"))
        self.room = True
        return web.json_response({})


@pytest.fixture
def event_loop_policy():
    return asyncio.WindowsSelectorEventLoopPolicy() if sys.platform == "win32" else asyncio.DefaultEventLoopPolicy()


async def test_list_colour_and_restore(tmp_path):
    shutil.copytree(Path(__file__).parent.parent / "custom_components", tmp_path / "custom_components",
                    ignore=shutil.ignore_patterns("__pycache__"))
    tv = Tv()
    app = web.Application()
    app.router.add_route("*", "/", tv.state)
    app.router.add_post("/room", tv.link)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 8765).start()
    hass = await pretend_ha.start(tmp_path, "127.0.0.1", PORT, {})

    def look(name):
        s = hass.states.get(f"light.{name}")
        return s.state, s.attributes.get("brightness"), s.attributes.get("rgb_color"), s.attributes.get("color_temp_kelvin")

    async with aiohttp.ClientSession() as http:
        async def ask(*lines, hook=None):
            url = f"http://127.0.0.1:{PORT}/api/webhook/{hook or tv.told[-1][1]}"
            async with http.post(url, data="\n".join(lines)) as r:
                text = await r.text()
            await hass.async_block_till_done()
            return r.status, text

        try:
            flow = await hass.config_entries.flow.async_init("lumaspill", context={"source": "user"})
            made = await hass.config_entries.flow.async_configure(flow["flow_id"], {"host": "127.0.0.1", "api_key": KEY})
            await hass.async_block_till_done()
            entry = made["result"]
            assert len(tv.told) == 1 and tv.told[0][0] == str(PORT)
            await entry.runtime_data.async_refresh()
            assert len(tv.told) == 1  # once is enough
            tv.room = False  # LumaSpill was reinstalled
            await entry.runtime_data.async_refresh()
            assert len(tv.told) == 2 and tv.told[0] == tv.told[1]

            # A lamp that only turns on and off cannot follow anything.
            hass.states.async_set("light.plug", "on", {"supported_color_modes": ["onoff"]})
            hass.states.async_set("light.gone", "unavailable", {"supported_color_modes": ["hs"], "friendly_name": "Gone\tlamp"})
            registry, areas = er.async_get(hass), ar.async_get(hass)
            registry.async_update_entity("light.colour", area_id=areas.async_create("Rick\u2019s  study").id)
            ids = {n: registry.async_get(f"light.{n}").id for n in ("colour", "white", "dimmer")}
            assert await ask("list") == (200, "\n".join([
                "ok", f"{ids['colour']}\tColour\tRick\u2019s study\tcolour", f"{ids['dimmer']}\tDimmer\t\twhite",
                "light.gone\tGone lamp\t\tcolour", f"{ids['white']}\tWhite\t\twhite"]))

            # Only what was picked on the TV, which is asked at once rather than at the next update.
            before = look("colour")
            assert (await ask("start", ids["colour"]))[0] == 403
            assert (await ask("colour", ids["colour"], "0 0 255 90 500"))[0] == 403
            assert (await ask("end", ids["colour"], '{"state": "off", "attributes": {}}'))[0] == 403
            assert look("colour") == before
            tv.lamps = [*ids.values()]
            asked = tv.asked
            saved = (await ask("start", ids["colour"]))[1].split("\n")[1]
            for i in range(5):
                await ask("colour", ids["colour"], f"0 0 255 {90 + i} 500")
            assert tv.asked == asked + 1

            # Put back even if it was removed on the TV, renamed, or Home Assistant restarted meanwhile.
            tv.lamps = []
            await entry.runtime_data.async_refresh()
            registry.async_update_entity("light.colour", new_entity_id="light.renamed")
            await hass.async_block_till_done()
            assert look("renamed")[:3] == ("on", 94, (0, 0, 255))
            assert await ask("end", ids["colour"], saved) == (200, "ok")
            assert look("renamed") == before
            assert (await ask("colour", ids["colour"], "1 2 3 4 5"))[0] == 403
            registry.async_update_entity("light.renamed", new_entity_id="light.colour")
            await hass.async_block_till_done()
            tv.lamps = [*ids.values(), "light.gone", "light.none", "switch.heater", "0" * 32]
            saved = (await ask("start", ids["colour"]))[1].split("\n")[1]
            await ask("colour", ids["colour"], "0 0 255 90 500")
            assert await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            assert await ask("end", ids["colour"], saved) == (200, "ok")
            assert look("colour") == before

            for name in ("colour", "white", "dimmer"):
                before = look(name)
                status, saved = await ask("start", ids[name])
                assert status == 200 and look(name) == before
                assert await ask("colour", ids[name], "0 0 255 90 500") == (200, "ok")
                assert look(name)[:2] == ("on", 90)
                assert (look(name)[2] == (0, 0, 255)) == (name == "colour")
                assert await ask("end", ids[name], saved.split("\n")[1]) == (200, "ok")
                assert look(name) == before, name

            # A lamp that was off goes off again.
            await hass.services.async_call("light", "turn_off", {"entity_id": "light.colour"}, blocking=True)
            saved = (await ask("start", ids["colour"]))[1].split("\n")[1]
            await ask("colour", ids["colour"], "255 0 0 1 1000")
            assert look("colour")[0] == "on"
            await ask("end", ids["colour"], saved)
            assert look("colour")[0] == "off"

            # Nothing but lights, and nothing strange.
            hass.states.async_set("switch.heater", "off")
            for code, *bad in ((403, "start", "switch.heater"), (403, "start"), (404, "colour", "light.none", "1 2 3 4 5"), (404, "start", "0" * 32)):
                assert (await ask(*bad))[0] == code, bad

            # Hundreds of lights with unusual names still arrive whole, one to a line.
            for i in range(300):
                hass.states.async_set(f"light.many_{i}", "on", {"supported_color_modes": ["xy"], "friendly_name": f"<b>\u0644\u0645\u0628\u0629</b> \U0001f4a1 \"{i}\"\n & " + "long " * 20})
            lines = (await ask("list"))[1].split("\n")
            assert [line.split('"')[1] for line in lines if '"' in line] == [str(i) for i in range(300)]
            assert len(lines) == 305 and all(len(line.split("\t")) == 4 for line in lines[1:])
            assert (await ask("start", "light.gone"))[0] == 503
            for bad in (("colour", ids["colour"], "1 2"), ("colour", ids["colour"], "a b c d e"), ("colour", ids["colour"]),
                        ("end", ids["colour"], "nonsense"), ("end", ids["colour"], "[]"), ("end", ids["colour"], '{"state":"off","attributes":[1]}'), ("explode", ids["colour"])):
                assert (await ask(*bad))[0] == 400, bad
            assert look("colour")[0] == "off"
            assert await ask("list", hook="wrong") == (200, "")

            # Removing the TV closes the way in, and changing its details keeps it working.
            old = tv.told[-1][1]
            flow = await hass.config_entries.flow.async_init(
                "lumaspill", context={"source": "reconfigure", "entry_id": entry.entry_id})
            await hass.config_entries.flow.async_configure(flow["flow_id"], {"host": "localhost", "api_key": KEY})
            await hass.async_block_till_done()
            assert (await ask("list"))[1].startswith("ok\n")
            assert tv.told[-1][1] == old or await ask("list", hook=old) == (200, "")
            await hass.config_entries.async_remove(entry.entry_id)
            assert await ask("list") == (200, "")

            # An app from before this is left alone.
            tv.room, tv.told = None, []
            flow = await hass.config_entries.flow.async_init("lumaspill", context={"source": "user"})
            await hass.config_entries.flow.async_configure(flow["flow_id"], {"host": "127.0.0.1", "api_key": KEY})
            await hass.async_block_till_done()
            assert not tv.told
        finally:
            await runner.cleanup()
            await hass.async_stop(force=True)
