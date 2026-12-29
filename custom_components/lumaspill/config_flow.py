"""Adds a TV: found on the network and allowed with the remote, or by typing its address and key."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from ipaddress import IPv4Address
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_REAUTH, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_KEY, CONF_HOST
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .client import LumaspillAuthError, LumaspillClient, LumaspillError, Pairing, PairingError


class LumaspillConfigFlow(ConfigFlow, domain="lumaspill"):
    """Adds a TV, or changes the address or key of one already added."""

    VERSION = 1

    def __init__(self) -> None:
        self._host = ""
        self._name = "Lumaspill"
        self._pairing: Pairing | None = None
        self._task: asyncio.Task[str] | None = None
        self._tv_id: str | None = None

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """A TV announced itself on the network."""
        tv_id = discovery_info.properties.get("id")
        # IPv4 only, so the saved address does not flip between two that both work.
        host = next((str(ip) for ip in discovery_info.ip_addresses
                     if isinstance(ip, IPv4Address) and not ip.is_link_local), None)
        if not tv_id or not host:
            return self.async_abort(reason="cannot_connect")
        await self.async_set_unique_id(tv_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        # Added by hand and not matched to its ID yet, or reinstalled, which reauth deals with.
        self._async_abort_entries_match({CONF_HOST: host})
        self._host = host
        self._name = discovery_info.properties.get("name") or self._name
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_confirm()

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The TV refused the key, usually because Lumaspill was reinstalled."""
        self._host = entry_data[CONF_HOST]
        self._name = self._get_reauth_entry().title
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask before putting anything on the TV."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._start_pairing()
            if not errors:
                return await self.async_step_pair()
        return self._show_confirm(errors)

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the code while waiting for Allow."""
        assert self._pairing and self._task
        if not self._task.done():
            return self.async_show_progress(
                step_id="pair",
                progress_action="pair",
                description_placeholders={"code": self._pairing.code},
                progress_task=self._task,
            )
        return self.async_show_progress_done(next_step_id="finish")

    async def async_step_finish(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Save the key the TV handed over, or offer another try."""
        assert self._task
        try:
            data = {CONF_HOST: self._host, CONF_API_KEY: self._task.result()}
        except PairingError as err:
            return self._show_confirm({"base": str(err)})
        errors = await self._check(data)
        if errors:
            return self._show_confirm(errors)
        if self.source == SOURCE_REAUTH:
            entry = self._get_reauth_entry()
            return self.async_update_reload_and_abort(
                entry, unique_id=self._tv_id or entry.unique_id, data_updates=data
            )
        return await self._create(data)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Add a TV by its address. Without a key, the TV is asked for it."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _clean(user_input)
            self._async_abort_entries_match({CONF_HOST: data[CONF_HOST]})
            self._host = data[CONF_HOST]
            if data[CONF_API_KEY]:
                errors = await self._check(data)
                if not errors:
                    return await self._create(data)
            else:
                errors = await self._start_pairing()
                if not errors:
                    return await self.async_step_pair()
        return self.async_show_form(
            step_id="user", data_schema=_schema(user_input, vol.Optional), errors=errors
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the address or key, keeping the same entities."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _clean(user_input)
            errors = await self._check(data)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, unique_id=self._tv_id or entry.unique_id, data=data
                )
        return self.async_show_form(
            step_id="reconfigure", data_schema=_schema(user_input or entry.data, vol.Required), errors=errors
        )

    def _show_confirm(self, errors: dict[str, str]) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"name": self._name, "host": self._host},
            errors=errors,
        )

    async def _start_pairing(self) -> dict[str, str]:
        self._pairing = Pairing(async_get_clientsession(self.hass), self._host)
        try:
            await self._pairing.start()
        except PairingError as err:
            return {"base": str(err)}
        self._task = self.hass.async_create_task(self._pairing.wait())
        return {}

    async def _create(self, data: dict[str, str]) -> ConfigFlowResult:
        if self._tv_id:
            await self.async_set_unique_id(self._tv_id, raise_on_progress=False)
            self._abort_if_unique_id_configured(updates=data)
        return self.async_create_entry(title=self._name, data=data)

    async def _check(self, data: dict[str, str]) -> dict[str, str]:
        """Try the key, and remember which TV answered."""
        client = LumaspillClient(async_get_clientsession(self.hass), data[CONF_HOST], data[CONF_API_KEY])
        try:
            self._tv_id = (await client.state()).get("id")
        except LumaspillAuthError:
            return {"base": "invalid_auth"}
        except LumaspillError:
            return {"base": "cannot_connect"}
        return {}


def _clean(user_input: dict[str, Any]) -> dict[str, str]:
    """Accept the address as the TV shows it, with http:// and the port."""
    host = user_input[CONF_HOST].strip().removeprefix("http://").split("/")[0].split(":")[0]
    return {CONF_HOST: host, CONF_API_KEY: user_input.get(CONF_API_KEY, "").strip().lower()}


def _schema(values: Any, key: type[vol.Marker]) -> vol.Schema:
    values = values or {}
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=values.get(CONF_HOST, vol.UNDEFINED)): str,
            key(CONF_API_KEY, default=values.get(CONF_API_KEY, vol.UNDEFINED)): str,
        }
    )
