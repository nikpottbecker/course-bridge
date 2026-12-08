"""The blueprint in the repo is valid and works with the integration's entities."""
from pathlib import Path

from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA, async_validate_config_item
from homeassistant.components.blueprint import models
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml_dict

PATH = Path(__file__).parent.parent / "blueprints/automation/course_bridge/deadline_reminder.yaml"


async def test_deadline_reminder_blueprint_is_valid(hass):
    bp = models.Blueprint(load_yaml_dict(str(PATH)), expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA)
    assert bp.domain == "automation" and set(bp.inputs) == {"due_soon", "notify_action", "at"}
    assert await async_setup_component(hass, "automation", {})
    inst = models.BlueprintInputs(bp, {"use_blueprint": {"path": "x", "input": {
        "due_soon": "binary_sensor.testschule_deadline_within_24_hours", "notify_action": "notify.notify", "at": "17:00:00"}}})
    cfg = inst.async_substitute()
    assert cfg["conditions"][0]["entity_id"] == "binary_sensor.testschule_deadline_within_24_hours"
    assert cfg["actions"][1]["action"] == "notify.notify"
    assert await async_validate_config_item(hass, "test", {"id": "1", **cfg}) is not None


async def test_deadline_reminder_sends_message(hass):
    from pytest_homeassistant_custom_component.common import async_mock_service
    bp = models.Blueprint(load_yaml_dict(str(PATH)), expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA)
    cfg = models.BlueprintInputs(bp, {"use_blueprint": {"path": "x", "input": {
        "due_soon": "binary_sensor.s_due", "notify_action": "notify.phone", "at": "17:00:00"}}}).async_substitute()
    hass.states.async_set("binary_sensor.s_due", "on", {"deadlines": [
        {"what": "Essay", "course": "English", "due": "2026-12-09T10:00:00+00:00", "link": "x"}]})
    calls = async_mock_service(hass, "notify", "phone")
    assert await async_setup_component(hass, "automation", {"automation": [{"id": "r", "alias": "r", **cfg}]})
    await hass.services.async_call("automation", "trigger", {"entity_id": "automation.r", "skip_condition": False}, blocking=True)
    await hass.async_block_till_done()
    assert len(calls) == 1 and "Essay (English) – " in calls[0].data["message"]
    hass.states.async_set("binary_sensor.s_due", "off")
    await hass.services.async_call("automation", "trigger", {"entity_id": "automation.r", "skip_condition": False}, blocking=True)
    await hass.async_block_till_done()
    assert len(calls) == 1  # nothing due: no message
