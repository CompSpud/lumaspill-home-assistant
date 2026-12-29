"""Talks to the Lumaspill app on the TV."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping

import aiohttp

PORT = 8765
KEY_HEADER = "X-Lumaspill-Key"
PAIR_HEADER = "X-Lumaspill-Pair"
POLL_SECONDS = 1
PAIR_SECONDS = 120  # the TV gives up first


class LumaspillError(Exception):
    """The TV did not answer, or could not do what was asked."""


class LumaspillAuthError(LumaspillError):
    """The TV refused the key."""


class PairingError(LumaspillError):
    """The TV did not hand over its key. The text is an error in translations/en.json."""


async def _send(
    session: aiohttp.ClientSession,
    method: str,
    host: str,
    path: str,
    headers: Mapping[str, str],
    body: str | None = None,
) -> tuple[int, dict]:
    """Return the status and the answer, which is empty unless it is a JSON object."""
    try:
        async with (
            asyncio.timeout(10),
            session.request(method, f"http://{host}:{PORT}{path}", headers=headers, data=body) as reply,
        ):
            data = await reply.json(content_type=None)
            return reply.status, data if isinstance(data, dict) else {}
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise LumaspillError("The TV did not answer") from err


class LumaspillClient:
    """One TV, reached over the local network."""

    def __init__(self, session: aiohttp.ClientSession, host: str, key: str) -> None:
        self._session = session
        self._host = host
        self._headers = {KEY_HEADER: key}

    async def state(self) -> dict:
        """Read the state, such as {"on": true, "version": "1.0", "id": "..."}. Older apps send no id."""
        return await self._request("GET", None)

    async def switch(self, on: bool) -> dict:
        """Turn the lights on or off. The TV answers once it is done."""
        return await self._request("POST", "on" if on else "off")

    async def room(self, address: str, webhook_id: str) -> None:
        """Tell the TV how to reach the lamps in Home Assistant."""
        status, _ = await _send(self._session, "POST", self._host, "/room", self._headers, f"{address}\n{webhook_id}")
        if status != 200:
            raise LumaspillError(f"The TV could not do that (error {status})")

    async def _request(self, method: str, body: str | None) -> dict:
        status, data = await _send(self._session, method, self._host, "/", self._headers, body)
        if status == 401:
            raise LumaspillAuthError("The TV refused the key")
        if status != 200:
            raise LumaspillError(f"The TV could not do that (error {status})")
        if not isinstance(data.get("on"), bool):
            raise LumaspillError("The TV sent an unexpected answer")
        return data


class Pairing:
    """One request for the TV's key, which someone has to allow with the remote."""

    def __init__(self, session: aiohttp.ClientSession, host: str) -> None:
        self._session = session
        self._host = host
        self._token = ""
        self.code = ""

    async def start(self) -> None:
        """Make the TV show its prompt. Afterwards, code is what the prompt shows."""
        status, data = await self._send("POST", "new")
        if status == 200 and data.get("token") and data.get("code"):
            self._token = str(data["token"])
            self.code = str(data["code"])
            return
        # An app without pairing asks for a key instead.
        reasons = {401: "pairing_unsupported", 409: "open_app", 429: "pairing_busy"}
        raise PairingError(reasons.get(status, "cannot_connect"))

    async def wait(self) -> str:
        """Return the key once Allow is pressed."""
        try:
            async with asyncio.timeout(PAIR_SECONDS):
                while True:
                    status, data = await self._send("GET", self._token)
                    if status == 200 and data.get("key"):
                        return str(data["key"])
                    if status == 403:
                        raise PairingError("pairing_denied")
                    if status != 202:
                        raise PairingError("pairing_expired")
                    await asyncio.sleep(POLL_SECONDS)
        except TimeoutError as err:
            raise PairingError("pairing_expired") from err

    async def _send(self, method: str, value: str) -> tuple[int, dict]:
        try:
            return await _send(self._session, method, self._host, "/pair", {PAIR_HEADER: value})
        except LumaspillError as err:
            raise PairingError("cannot_connect") from err
