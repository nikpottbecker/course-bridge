"""Sensors: open assignments, next deadline, unread notifications, new materials."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import Snapshot
from .entity import CourseBridgeEntity


@dataclass(frozen=True, kw_only=True)
class Description(SensorEntityDescription):
    value: Callable[[Snapshot], Any]
    attrs: Callable[[Snapshot], dict]


def next_deadline(s: Snapshot) -> dict | None:
    now = dt_util.utcnow().timestamp()
    return next((d for d in s.deadlines if d["ts"] >= now), None)


SENSORS = (
    Description(key="open_assignments", state_class=SensorStateClass.MEASUREMENT, icon="mdi:clipboard-text-clock",
                value=lambda s: len(s.open_assignments),
                attrs=lambda s: {"assignments": [{k: a.get(k) for k in ("name", "course", "due", "link")} for a in s.open_assignments[:10]]}),
    Description(key="next_deadline", device_class=SensorDeviceClass.TIMESTAMP, icon="mdi:calendar-alert",
                value=lambda s: dt_util.utc_from_timestamp(d["ts"]) if (d := next_deadline(s)) else None,
                attrs=lambda s: {k: d.get(k) for k in ("what", "course", "link")} if (d := next_deadline(s)) else {}),
    Description(key="unread_notifications", state_class=SensorStateClass.MEASUREMENT, icon="mdi:bell-badge",
                value=lambda s: len(s.unread),
                attrs=lambda s: {"latest": [{k: n.get(k) for k in ("title", "when", "link")} for n in s.unread[:5]]}),
    Description(key="new_materials", state_class=SensorStateClass.MEASUREMENT, icon="mdi:file-document-plus",
                value=lambda s: len(s.new_materials),
                attrs=lambda s: {"latest": [{k: m.get(k) for k in ("course", "activity", "name")} for m in s.new_materials[:10]]}),
)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities(CourseSensor(coordinator, d) for d in SENSORS)


class CourseSensor(CourseBridgeEntity, SensorEntity):
    """One number from Moodle."""

    entity_description: Description

    def __init__(self, coordinator, description: Description) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict:
        return self.entity_description.attrs(self.coordinator.data)
