"""Calendar with all Moodle deadlines and quiz closing times."""
from __future__ import annotations

from datetime import datetime

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import CourseBridgeEntity
from .moodle import MoodleError


def to_event(d: dict) -> CalendarEvent:
    when = dt_util.utc_from_timestamp(d["ts"])
    return CalendarEvent(start=when, end=when, summary=d["what"], description=d.get("course"),
                         location=d.get("link"), uid=d.get("uid"))


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([DeadlineCalendar(entry.runtime_data.coordinator)])


class DeadlineCalendar(CourseBridgeEntity, CalendarEntity):
    """Moodle deadlines."""

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "deadlines")

    @property
    def event(self) -> CalendarEvent | None:
        now = dt_util.utcnow().timestamp()
        nxt = next((d for d in self.coordinator.data.deadlines if d["ts"] >= now), None)
        return to_event(nxt) if nxt else None

    async def async_get_events(self, hass: HomeAssistant, start_date: datetime, end_date: datetime) -> list[CalendarEvent]:
        start, end = int(start_date.timestamp()), int(end_date.timestamp())
        end = min(end, start + 366 * 86400)
        try:
            return [to_event(d) for d in await self.coordinator.tools.deadline_events(start, end)]
        except MoodleError:
            return []
