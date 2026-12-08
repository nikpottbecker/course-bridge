"""Setup, config flow and LLM API inside Home Assistant."""
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import llm

from custom_components.course_bridge.const import DOMAIN

from .fake_moodle import Fake


@pytest.fixture
def f(socket_enabled, enable_custom_integrations):
    fake = Fake()
    yield fake
    fake.close()


def ctx():
    return llm.LLMContext(platform="test", context=Context(), language="en", assistant="conversation", device_id=None)


async def test_config_flow_and_tools(hass, f):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"url": f.url + "/my/", "username": "u", "password": "pw", "token": ""})
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["title"] == "Testschule"
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED and f.logins == 1  # setup reuses the token from the flow

    api = await llm.async_get_api(hass, f"{DOMAIN}-{entry.entry_id}", ctx())
    names = {t.name for t in api.tools}
    assert {"moodle_overview", "moodle_read_file", "moodle_glossary"} <= names
    r = await api.async_call_tool(llm.ToolInput("moodle_courses", {}))
    assert r["result"][0]["name"] == "Bio & EF"
    r = await api.async_call_tool(llm.ToolInput("moodle_course_content", {"course_id": 1, "section": "woche 1"}))
    assert r["result"]["sections"]


async def test_calendar_and_sensors(hass, f, freezer):
    entry = MockConfigEntry(domain=DOMAIN, title="Testschule", unique_id=f"{f.url}#5",
                            data={"url": f.url, "username": "u", "password": "pw", "token": ""})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    states = {s.entity_id: s for s in hass.states.async_all()}
    assert states["sensor.testschule_open_assignments"].state.isdigit()
    assert states["sensor.testschule_unread_notifications"].state.isdigit()
    assert int(states["sensor.testschule_new_materials"].state) >= 1
    assert "sensor.testschule_next_deadline" in states and "calendar.testschule_deadlines" in states
    soon = states["binary_sensor.testschule_deadline_within_24_hours"]
    assert soon.state == "on" and [d["what"] for d in soon.attributes["deadlines"]] == ["Quiz: Zellen"]  # the 25 h one is not soon
    todo = states["todo.testschule_open_assignments"]
    assert todo.state == states["sensor.testschule_open_assignments"].state
    assert todo.attributes.get("supported_features", 0) == 0  # read-only: nothing can be added or ticked off
    items = (await hass.services.async_call("todo", "get_items", target={"entity_id": todo.entity_id},
                                            blocking=True, return_response=True))[todo.entity_id]["items"]
    assert len(items) == int(todo.state) and all(i["status"] == "needs_action" and i["uid"].startswith("assign-") for i in items)
    assert items, "fake Moodle has an open assignment"
    with pytest.raises(Exception):
        await hass.services.async_call("todo", "add_item", {"item": "x"}, target={"entity_id": todo.entity_id}, blocking=True)
    assert set(f.calls) <= __import__("custom_components.course_bridge.moodle", fromlist=["ALLOWED"]).ALLOWED
    r = await hass.services.async_call("calendar", "get_events", {"entity_id": "calendar.testschule_deadlines", "duration": {"days": 60}},
                                       blocking=True, return_response=True)
    assert [e["summary"] for e in r["calendar.testschule_deadlines"]["events"]] == ["Quiz: Zellen", "Abgabe ist fällig"]
    from datetime import timedelta
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed
    freezer.tick(timedelta(hours=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    # two hours later the quiz has closed and the assignment due in 25 h is now due within 24 h
    assert [d["what"] for d in hass.states.get(soon.entity_id).attributes["deadlines"]] == ["Abgabe ist fällig"]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_wrong_password_shows_error(hass, f):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"url": f.url, "username": "u", "password": "falsch1", "token": ""})
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "invalid_auth"}
    assert "Wrong username or password" in result["description_placeholders"]["message"]


async def test_missing_login(hass, f):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"url": f.url, "username": "u"})
    assert result["errors"] == {"base": "missing_login"} and f.logins == 0


async def test_changed_password_starts_reauth_once(hass, f):
    entry = MockConfigEntry(domain=DOMAIN, title="Testschule", unique_id=f"{f.url}#5",
                            data={"url": f.url, "username": "u", "password": "altes-pw", "token": ""})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR and f.logins == 1
    flows = hass.config_entries.flow.async_progress()
    assert flows and flows[0]["context"]["source"] == config_entries.SOURCE_REAUTH
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {"username": "u", "password": "pw", "token": ""})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED and entry.data["password"] == "pw"


async def test_maintenance_retries_later(hass, f):
    f.mode = "wartung"
    entry = MockConfigEntry(domain=DOMAIN, title="Testschule", data={"url": f.url, "username": "u", "password": "pw", "token": ""})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_diagnostics_without_secrets(hass, f, hass_client):
    from pytest_homeassistant_custom_component.components.diagnostics import get_diagnostics_for_config_entry
    entry = MockConfigEntry(domain=DOMAIN, title="Testschule", unique_id=f"{f.url}#5",
                            data={"url": f.url, "username": "geheimname", "password": "pw", "token": ""})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    d = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    text = str(d)
    assert d["moodle_release"] == "4.5" and d["courses"] == 1 and d["counts"]["new_materials_3_days"] >= 1
    for secret in ("geheimname", "'pw'", "good", "127.0.0.1", "Test Kind", "Bio"):
        assert secret not in text


async def test_reconfigure_same_account_only(hass, f):
    entry = MockConfigEntry(domain=DOMAIN, title="Testschule", unique_id=f"{f.url}#5",
                            data={"url": f.url, "username": "u", "password": "pw", "token": ""})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    r = await entry.start_reconfigure_flow(hass)
    assert r["step_id"] == "reconfigure"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"url": f.url, "username": "u", "password": "falsch", "token": ""})
    assert r["errors"] == {"base": "invalid_auth"}
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"url": f.url + "/", "username": "u", "password": "pw", "token": ""})
    assert r["type"] == "abort" and r["reason"] == "reconfigure_successful"
    assert entry.data["password"] == "pw" and entry.unique_id == f"{f.url}#5"
    other = MockConfigEntry(domain=DOMAIN, unique_id=f"{f.url}#99", data=dict(entry.data))
    other.add_to_hass(hass)
    r = await other.start_reconfigure_flow(hass)
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"url": f.url, "username": "u", "password": "pw", "token": ""})
    assert r["type"] == "abort" and r["reason"] == "wrong_account"
