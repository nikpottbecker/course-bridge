"""Open Moodle assignments as a read-only to-do list.

Nothing can be added, ticked off or deleted here: an assignment is done when it is submitted in Moodle.
"""
from __future__ import annotations

import re
from datetime import datetime

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import CourseBridgeEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([AssignmentList(entry.runtime_data.coordinator)])


def to_item(a: dict) -> TodoItem:
    m = re.search(r"[?&]id=(\d+)", a.get("link") or "")
    due = None
    if a.get("due"):
        try:
            due = datetime.strptime(a["due"], "%Y-%m-%d %H:%M").replace(tzinfo=dt_util.get_default_time_zone())
        except ValueError:
            due = None
    text = "\n".join(x for x in (a.get("course"), a.get("link")) if x)
    return TodoItem(summary=a.get("name") or "?", uid=f"assign-{m[1]}" if m else a.get("name"),
                    status=TodoItemStatus.NEEDS_ACTION, due=due, description=text or None)


class AssignmentList(CourseBridgeEntity, TodoListEntity):
    """Open assignments. No supported features, so Home Assistant shows it read-only."""

    _attr_supported_features = 0

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "assignments")

    @property
    def todo_items(self) -> list[TodoItem]:
        return [to_item(a) for a in self.coordinator.data.open_assignments]
