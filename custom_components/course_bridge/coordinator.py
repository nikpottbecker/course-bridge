"""Polls a few numbers from Moodle for the calendar and sensors (read-only)."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .moodle import AuthFailed, MoodleError
from .tools import CourseTools

_LOGGER = logging.getLogger(__name__)
# Every request shows up in Moodle's log like a request of the Moodle app. Once an hour is plenty.
INTERVAL = timedelta(hours=1)


@dataclass
class Snapshot:
    open_assignments: list[dict] = field(default_factory=list)
    deadlines: list[dict] = field(default_factory=list)
    unread: list[dict] = field(default_factory=list)
    new_materials: list[dict] = field(default_factory=list)


class CourseBridgeCoordinator(DataUpdateCoordinator[Snapshot]):
    """One coordinator per Moodle account."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, tools: CourseTools) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=INTERVAL)
        self.tools = tools

    async def _async_update_data(self) -> Snapshot:
        t, now = self.tools, int(time.time())
        try:
            asg = await t.assignments(30, 14)
            deadlines = await t.deadline_events(now, now + 60 * 86400)
            notes = await t.notifications(20)
            new = await t.new_materials(3, 100)
        except AuthFailed as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except MoodleError as err:
            raise UpdateFailed(str(err)) from err
        return Snapshot(
            open_assignments=[a for a in asg["assignments"] if str(a.get("status", "")).startswith("open")],
            deadlines=deadlines,
            unread=[n for n in notes if not n["read"]],
            new_materials=new.get("new", []))
