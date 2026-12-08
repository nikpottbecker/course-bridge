"""Course Bridge: read-only Moodle for Home Assistant (calendar, sensors and tools for AI assistants)."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import llm
from homeassistant.helpers.httpx_client import get_async_client
from homeassistant.util import dt as dt_util

from .const import CONF_LOGIN_TOKEN, CONF_PASSWORD, CONF_TOKEN, CONF_URL, CONF_USERNAME, DOMAIN
from .coordinator import CourseBridgeCoordinator
from .llm_api import CourseBridgeAPI
from .moodle import AuthFailed, Moodle, MoodleError
from .tools import CourseTools

PLATFORMS = [Platform.BINARY_SENSOR, Platform.CALENDAR, Platform.SENSOR, Platform.TODO]


@dataclass
class RuntimeData:
    moodle: Moodle
    tools: CourseTools
    coordinator: CourseBridgeCoordinator


type CourseBridgeConfigEntry = ConfigEntry[RuntimeData]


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
    except MoodleError as err:
        raise ConfigEntryNotReady(str(err)) from err

    tools = CourseTools(moodle)
    coordinator = CourseBridgeCoordinator(hass, entry, tools)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = RuntimeData(moodle, tools, coordinator)
    entry.async_on_unload(llm.async_register_api(hass, CourseBridgeAPI(
        hass=hass, id=f"{DOMAIN}-{entry.entry_id}", name=entry.title, entry=entry, tools=tools)))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CourseBridgeConfigEntry) -> bool:
    """Unload."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
