"""Asks for the TV's address and key."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_KEY, CONF_HOST
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import LumaspillAuthError, LumaspillClient, LumaspillError


class LumaspillConfigFlow(ConfigFlow, domain="lumaspill"):
    """Adds a TV, or changes the address or key of one already added."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Add a TV."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _clean(user_input)
            self._async_abort_entries_match({CONF_HOST: data[CONF_HOST]})
            errors = await self._check(data)
            if not errors:
                return self.async_create_entry(title="Lumaspill", data=data)
        return self.async_show_form(step_id="user", data_schema=_schema(user_input), errors=errors)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the address or key."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            data = _clean(user_input)
            errors = await self._check(data)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=data)
        return self.async_show_form(
            step_id="reconfigure", data_schema=_schema(user_input or entry.data), errors=errors
        )

    async def _check(self, data: dict[str, str]) -> dict[str, str]:
        client = LumaspillClient(async_get_clientsession(self.hass), data[CONF_HOST], data[CONF_API_KEY])
        try:
            await client.state()
        except LumaspillAuthError:
            return {"base": "invalid_auth"}
        except LumaspillError:
            return {"base": "cannot_connect"}
        return {}


def _clean(user_input: dict[str, Any]) -> dict[str, str]:
    """Accept the address as the TV shows it, with http:// and the port."""
    host = user_input[CONF_HOST].strip().removeprefix("http://").split("/")[0].split(":")[0]
    return {CONF_HOST: host, CONF_API_KEY: user_input[CONF_API_KEY].strip().lower()}


def _schema(values: Any) -> vol.Schema:
    values = values or {}
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=values.get(CONF_HOST, vol.UNDEFINED)): str,
            vol.Required(CONF_API_KEY, default=values.get(CONF_API_KEY, vol.UNDEFINED)): str,
        }
    )
