"""Event polling: new events go on the bus once, old ones never."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from .conftest import API, load, setup_integration

SCHOOL = {
    "id": "evt_101",
    "seq": 101,
    "type": "lessons.goal.met",
    "occurred_at": "2026-12-07T15:01:00Z",
    "person_id": "p_ada",
    "person_name": "Ada",
    "data": {
        "person_id": "p_ada",
        "date": "2026-12-07",
        "subject": "math",
        "goal_kind": "daily",
        "minutes": 17,
        "problems": 12,
    },
}
TRIGGERED = {
    "id": "evt_102",
    "seq": 102,
    "type": "chores.trigger.fired",
    "occurred_at": "2026-12-07T15:02:00Z",
    "person_id": None,
    "person_name": None,
    "data": {
        "trigger_id": 7,
        "chore_id": 12,
        "chore_title": "Put away clean clothes",
        "fcfs": True,
        "person_ids": ["p_ada", "p_theo"],
        "date": "2026-12-07",
        "schedule_ids": [88, 89],
    },
}


def _events_calls(mock: AiohttpClientMocker) -> list[str]:
    return [str(url) for method, url, *_ in mock.mock_calls if url.path == "/v1/events"]


async def test_events_fire_without_replay(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Polling starts at the summary's cursor and moves on; each event fires once."""
    mock_api.get(f"{API}/events?after=100", json={"events": [SCHOOL, TRIGGERED], "cursor": 102})
    mock_api.get(f"{API}/events?after=102", json={"events": [], "cursor": 102})
    all_events = async_capture_events(hass, "longbridge_event")
    school = async_capture_events(hass, "longbridge_school_done")
    triggered = async_capture_events(hass, "longbridge_chore_triggered")

    await setup_integration(hass, config_entry)
    # Nothing at start-up: the events from before aren't replayed.
    assert _events_calls(mock_api) == []
    assert all_events == []
    summaries = sum(1 for _, url, *_ in mock_api.mock_calls if url.path == "/v1/summary")

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()

    assert _events_calls(mock_api) == [f"{API}/events?after=100"]
    assert [e.data["type"] for e in all_events] == ["lessons.goal.met", "chores.trigger.fired"]
    assert len(school) == 1
    assert school[0].data["person_name"] == "Ada"
    assert school[0].data["person_id"] == "p_ada"
    assert school[0].data["config_entry_id"] == config_entry.entry_id
    assert school[0].data["occurred_at"] == "2026-12-07T15:01:00Z"
    assert len(triggered) == 1
    assert triggered[0].data["data"]["chore_title"] == "Put away clean clothes"

    # The event entities: Ada's last was the trigger, Theo got it too.
    assert hass.states.get("event.ada_events").attributes["event_type"] == "chore_triggered"
    theo = hass.states.get("event.theo_events")
    assert theo.attributes["event_type"] == "chore_triggered"
    assert theo.attributes["chore_title"] == "Put away clean clothes"
    # New events refresh the summary.
    assert sum(1 for _, url, *_ in mock_api.mock_calls if url.path == "/v1/summary") > summaries

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=62))
    await hass.async_block_till_done()
    assert _events_calls(mock_api)[-1] == f"{API}/events?after=102"
    assert len(all_events) == 2


async def test_null_cursor_does_not_replay_history(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """A summary without a cursor (the log didn't answer) waits for one instead of starting at 0."""
    summary = load("summary.json")
    mock_api.clear_requests()
    mock_api.get(f"{API}/family", json=load("family.json"))
    mock_api.get(f"{API}/summary", json={**summary, "cursor": None})
    mock_api.get(f"{API}/triggers", json=load("triggers.json"))
    mock_api.get(f"{API}/chores", json=load("chores.json"))
    all_events = async_capture_events(hass, "longbridge_event")

    await setup_integration(hass, config_entry)
    assert config_entry.runtime_data.cursor is None

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    assert _events_calls(mock_api) == []
    assert all_events == []

    # The next summary has a cursor: polling starts there.
    mock_api.clear_requests()
    mock_api.get(f"{API}/summary", json=summary)
    mock_api.get(f"{API}/events?after=100", json={"events": [], "cursor": 100})
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=62))
    await hass.async_block_till_done()
    assert config_entry.runtime_data.cursor == 100
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=93))
    await hass.async_block_till_done()
    calls = _events_calls(mock_api)
    assert calls and set(calls) == {f"{API}/events?after=100"}
    assert all_events == []


async def test_refused_key_asks_for_a_new_one_once_and_stops_polling(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """A 401 on the event poll starts one reauth, and the old key isn't tried every 30 seconds after."""
    mock_api.get(
        f"{API}/events?after=100",
        status=401,
        json={"error": {"code": "unauthorized", "message": "That key isn't valid."}},
    )
    await setup_integration(hass, config_entry)

    for seconds in (31, 62, 93):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
        await hass.async_block_till_done()

    assert _events_calls(mock_api) == [f"{API}/events?after=100"]
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]
