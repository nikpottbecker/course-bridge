"""Config flow for Course Bridge."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .const import CONF_LOGIN_TOKEN, CONF_PASSWORD, CONF_TOKEN, CONF_URL, CONF_USERNAME, DOMAIN
from .moodle import AuthFailed, CannotConnect, MoodleError, normalize_url, parse_token

SECRET = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
URL = TextSelector(TextSelectorConfig(type=TextSelectorType.URL))


def login_schema(defaults: Mapping[str, Any]) -> dict:
    return {
        vol.Optional(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")): str,
        vol.Optional(CONF_PASSWORD, default=""): SECRET,
        vol.Optional(CONF_TOKEN, default=""): SECRET,
    }


class CourseBridgeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a Moodle account."""

    VERSION = 1

    async def _check(self, data: dict) -> tuple[dict, dict, dict]:
        """Log in once. Returns (data to store, errors, placeholders)."""
        from . import make_client  # pylint: disable=import-outside-toplevel

        errors, info = {}, {}
        try:
            data[CONF_URL] = normalize_url(data.get(CONF_URL, ""))
            data[CONF_TOKEN] = parse_token(data.get(CONF_TOKEN))
            if not data[CONF_TOKEN] and not (data.get(CONF_USERNAME) and data.get(CONF_PASSWORD)):
                return data, {"base": "missing_login"}, {}
            moodle = make_client(self.hass, data)
            info = await moodle.me()
            if not data[CONF_TOKEN]:
                data[CONF_LOGIN_TOKEN] = moodle.token
            data[CONF_URL] = moodle.url
            data["site"], data["userid"] = info.get("sitename") or moodle.url, info.get("userid")
        except AuthFailed as err:
            return data, {"base": "invalid_auth"}, {"message": str(err)}
        except CannotConnect as err:
            return data, {"base": "cannot_connect"}, {"message": str(err)}
        except MoodleError as err:
            return data, {"base": "moodle_error"}, {"message": str(err)}
        return data, errors, {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors, placeholders = {}, {"message": ""}
        if user_input is not None:
            data, errors, extra = await self._check(dict(user_input))
            placeholders |= extra
            if not errors:
                await self.async_set_unique_id(f"{data[CONF_URL]}#{data.pop('userid')}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=str(data.pop("site")), data=data)
        return self.async_show_form(
            step_id="user", errors=errors, description_placeholders=placeholders,
            data_schema=vol.Schema({vol.Required(CONF_URL, default=(user_input or {}).get(CONF_URL, "")): URL,
                                    **login_schema(user_input or {})}))

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors, placeholders = {}, {"message": "", "url": entry.data[CONF_URL]}
        if user_input is not None:
            data = {CONF_URL: entry.data[CONF_URL], **user_input}
            data, errors, extra = await self._check(data)
            placeholders |= extra
            if not errors:
                data.pop("site", None)
                await self.async_set_unique_id(f"{data[CONF_URL]}#{data.pop('userid')}")
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(entry, data=data)
        return self.async_show_form(step_id="reauth_confirm", errors=errors, description_placeholders=placeholders,
                                    data_schema=vol.Schema(login_schema(entry.data)))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the address (for example after the school moved its Moodle) or the way of logging in."""
        entry = self._get_reconfigure_entry()
        errors, placeholders = {}, {"message": ""}
        if user_input is not None:
            data, errors, extra = await self._check(dict(user_input))
            placeholders |= extra
            if not errors:
                data.pop("site", None)
                userid = data.pop("userid")
                # Only the same account may continue under this entry; history and automations stay attached.
                if str(entry.unique_id or "").rpartition("#")[2] != str(userid):
                    return self.async_abort(reason="wrong_account")
                await self.async_set_unique_id(f"{data[CONF_URL]}#{userid}")
                if any(e.unique_id == self.unique_id and e.entry_id != entry.entry_id
                       for e in self._async_current_entries(include_ignore=False)):
                    return self.async_abort(reason="already_configured")
                if not data.get(CONF_TOKEN):
                    data[CONF_TOKEN] = ""
                return self.async_update_reload_and_abort(entry, unique_id=self.unique_id, data=data)
        defaults = user_input or entry.data
        return self.async_show_form(
            step_id="reconfigure", errors=errors, description_placeholders=placeholders,
            data_schema=vol.Schema({vol.Required(CONF_URL, default=defaults.get(CONF_URL, "")): URL,
                                    **login_schema(defaults)}))
