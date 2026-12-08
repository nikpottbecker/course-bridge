"""On while a Moodle deadline is due within the next 24 hours: easy to use for reminders."""
from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import CourseBridgeEntity

WINDOW = 24 * 3600


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([DueSoon(entry.runtime_data.coordinator)])


class DueSoon(CourseBridgeEntity, BinarySensorEntity):
    """Deadlines in the next 24 hours. The state is computed from the hourly snapshot each time it is read."""

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "due_soon")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # Re-evaluate every 5 minutes from the stored snapshot (no request to Moodle), so the state switches on time.
        self.async_on_remove(async_track_time_interval(
            self.hass, self._tick, timedelta(minutes=5)))

    @callback
    def _tick(self, _now: datetime) -> None:
        self.async_write_ha_state()

    def _soon(self) -> list[dict]:
        now = dt_util.utcnow().timestamp()
        return [d for d in self.coordinator.data.deadlines if now <= d["ts"] <= now + WINDOW]

    @property
    def is_on(self) -> bool:
        return bool(self._soon())

    @property
    def extra_state_attributes(self) -> dict:
        return {"deadlines": [{"what": d.get("what"), "course": d.get("course"),
                               "due": dt_util.utc_from_timestamp(d["ts"]).isoformat(), "link": d.get("link")}
                              for d in self._soon()[:10]]}
