"""Diagnostics download: helps with bug reports, contains no credentials and no personal data."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from homeassistant.core import HomeAssistant

from .moodle import ALLOWED


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry) -> dict[str, Any]:
    data = entry.runtime_data
    info = data.moodle.info or {}
    snap = data.coordinator.data
    return {
        # Only what helps to find a bug. No address, username, password, token, names or course titles.
        "login": "token (SSO)" if data.moodle.fixed else "username and password",
        "https": urlsplit(data.moodle.url).scheme == "https",
        "moodle_release": info.get("release"),
        "moodle_version": info.get("version"),
        "mobile_app_functions_available": sorted(
            f["name"] for f in info.get("functions") or [] if f.get("name") in ALLOWED),
        "courses": len(await data.moodle.courses()),
        "last_update_success": data.coordinator.last_update_success,
        "last_error": type(data.coordinator.last_exception).__name__ if data.coordinator.last_exception else None,
        "counts": {
            "open_assignments": len(snap.open_assignments), "deadlines_60_days": len(snap.deadlines),
            "unread_notifications": len(snap.unread), "new_materials_3_days": len(snap.new_materials),
        } if snap else None,
    }
