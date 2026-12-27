"""Talks to the Lumaspill app on the TV."""

from __future__ import annotations

import asyncio

import aiohttp

PORT = 8765


class LumaspillError(Exception):
    """The TV did not answer, or could not do what was asked."""


class LumaspillAuthError(LumaspillError):
    """The TV refused the key."""


class LumaspillClient:
    """One TV, reached over the local network."""

    def __init__(self, session: aiohttp.ClientSession, host: str, key: str) -> None:
        self._session = session
        self._url = f"http://{host}:{PORT}/"
        self._headers = {"X-Lumaspill-Key": key}

    async def state(self) -> dict:
        """Read the state, such as {"on": true, "version": "0.9"}."""
        return await self._request("GET", None)

    async def switch(self, on: bool) -> dict:
        """Turn the lights on or off. The TV answers once it is done."""
        return await self._request("POST", "on" if on else "off")

    async def _request(self, method: str, body: str | None) -> dict:
        try:
            async with (
                asyncio.timeout(10),
                self._session.request(method, self._url, headers=self._headers, data=body) as reply,
            ):
                if reply.status == 401:
                    raise LumaspillAuthError("The TV refused the key")
                if reply.status != 200:
                    raise LumaspillError(f"The TV could not do that (error {reply.status})")
                data = await reply.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise LumaspillError("The TV did not answer") from err
        if not isinstance(data, dict) or not isinstance(data.get("on"), bool):
            raise LumaspillError("The TV sent an unexpected answer")
        return data
