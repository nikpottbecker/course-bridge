"""Course Bridge: read-only Moodle tools for Home Assistant's AI assistants."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import llm
from homeassistant.helpers.httpx_client import get_async_client
from homeassistant.util import dt as dt_util

from .const import CONF_LOGIN_TOKEN, CONF_PASSWORD, CONF_TOKEN, CONF_URL, CONF_USERNAME, DOMAIN
from .llm_api import CourseBridgeAPI
from .moodle import AuthFailed, CannotConnect, Moodle, MoodleError
from .tools import CourseTools

type CourseBridgeConfigEntry = ConfigEntry[Moodle]


def make_client(hass: HomeAssistant, data: dict, on_token=None) -> Moodle:
    fixed = data.get(CONF_TOKEN) or ""
    return Moodle(get_async_client(hass), data[CONF_URL], data.get(CONF_USERNAME, ""), data.get(CONF_PASSWORD, ""),
                  token=fixed or data.get(CONF_LOGIN_TOKEN, ""), fixed_token=bool(fixed),
                  tz=dt_util.get_default_time_zone(), on_token=on_token)


async def async_setup_entry(hass: HomeAssistant, entry: CourseBridgeConfigEntry) -> bool:
    """Set up one Moodle account."""
    @callback
    def save_token(token: str) -> None:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_LOGIN_TOKEN: token})

    moodle = make_client(hass, dict(entry.data), save_token)
    try:
        await moodle.me()
    except AuthFailed as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except CannotConnect as err:
        raise ConfigEntryNotReady(str(err)) from err
    except MoodleError as err:
        raise ConfigEntryNotReady(str(err)) from err

    entry.runtime_data = moodle
    entry.async_on_unload(llm.async_register_api(hass, CourseBridgeAPI(
        hass=hass, id=f"{DOMAIN}-{entry.entry_id}", name=entry.title, entry=entry, tools=CourseTools(moodle))))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CourseBridgeConfigEntry) -> bool:
    """Unload."""
    return True
