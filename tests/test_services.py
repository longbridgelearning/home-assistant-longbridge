"""Services: trigger_chore and friends, with response data."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.longbridge.const import CONF_BASE_URL, DOMAIN

from .conftest import API, load, setup_integration

ASSIGNMENT = {
    "chore": {"id": 12, "title": "Put away clean clothes", "icon": "👕", "points": 4},
    "date": "2026-12-07",
    "fcfs": False,
    "people": [{"id": "p_ada", "name": "Ada"}],
    "schedule_ids": [88],
    "due_by": "18:00",
    "available_at": None,
    "announcement": "Put away clean clothes is on the chore chart for Ada.",
}


async def test_trigger_chore_returns_assignment(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """trigger_chore takes the chore's title and assign_to, and answers the Assignment."""
    mock_api.post(f"{API}/triggers/7/fire", status=201, json=ASSIGNMENT)
    await setup_integration(hass, config_entry)

    posted = await hass.services.async_call(
        DOMAIN,
        "trigger_chore",
        {"trigger": "put away clean clothes", "assign_to": "Ada", "due_by": "18:00:00"},
        blocking=True,
        return_response=True,
    )
    assert posted["announcement"] == "Put away clean clothes is on the chore chart for Ada."
    assert posted["chore_title"] == "Put away clean clothes"
    assert posted["people_names"] == "Ada"
    assert posted["schedule_ids"] == [88]
    method, url, body, headers = next(c for c in mock_api.mock_calls if c[0] == "POST")
    assert str(url) == f"{API}/triggers/7/fire"
    assert body == {"assign_to": "Ada", "due_by": "18:00"}

    # Without a response variable it still works.
    await hass.services.async_call(DOMAIN, "trigger_chore", {"trigger": "7"}, blocking=True)


async def test_trigger_chore_errors(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """An unknown trigger, or the API's refusal, is a validation error with the reason."""
    mock_api.post(
        f"{API}/triggers/9/fire",
        status=409,
        json={"error": {"code": "already_on_today", "message": "Scoop the litter box is already on today's chart."}},
    )
    await setup_integration(hass, config_entry)

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "trigger_chore", {"trigger": "Mow the moon"}, blocking=True)
    assert err.value.translation_key == "unknown_trigger"

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "trigger_chore", {"trigger": "Scoop the litter box"}, blocking=True)
    assert err.value.translation_placeholders["message"] == "Scoop the litter box is already on today's chart."


async def test_assign_chore(hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry) -> None:
    """assign_chore with two people and fcfs sends people[]."""
    mock_api.post(
        f"{API}/chores/14/assign", status=201, json={**ASSIGNMENT, "people": [{"name": "Ada"}, {"name": "Theo"}]}
    )
    await setup_integration(hass, config_entry)
    posted = await hass.services.async_call(
        DOMAIN,
        "assign_chore",
        {"chore": "Scoop the litter box", "people": ["Ada", "Theo"], "fcfs": True, "date": "2026-12-08"},
        blocking=True,
        return_response=True,
    )
    assert posted["people_names"] == "Ada and Theo"
    body = next(c for c in mock_api.mock_calls if c[0] == "POST")[2]
    assert body == {"people": ["Ada", "Theo"], "fcfs": True, "date": "2026-12-08"}


async def test_approve_all(hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry) -> None:
    """approve_all answers which were approved and which skipped."""
    mock_api.post(f"{API}/approvals/approve-all", json={"approved": [501, 502], "skipped": [503]})
    await setup_integration(hass, config_entry)
    result = await hass.services.async_call(DOMAIN, "approve_all", {}, blocking=True, return_response=True)
    assert result == {"approved": [501, 502], "skipped": [503]}


async def test_complete_and_approve(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """complete_chore, approve_completion and reject_completion call their routes."""
    mock_api.post(
        f"{API}/schedules/88/complete",
        json={"completion_id": 601, "status": "pending", "person_id": "p_ada", "date": "2026-12-07"},
    )
    mock_api.post(f"{API}/approvals/601/approve", json={"completion_id": 601, "status": "approved"})
    mock_api.post(f"{API}/approvals/602/reject", json={"completion_id": 602, "status": "rejected"})
    await setup_integration(hass, config_entry)
    done = await hass.services.async_call(
        DOMAIN, "complete_chore", {"schedule_id": 88, "person": "Ada"}, blocking=True, return_response=True
    )
    assert done["completion_id"] == 601
    await hass.services.async_call(DOMAIN, "approve_completion", {"completion_id": 601}, blocking=True)
    await hass.services.async_call(
        DOMAIN, "reject_completion", {"completion_id": "602", "note": "Socks"}, blocking=True
    )
    posts = [(str(c[1]), c[2]) for c in mock_api.mock_calls if c[0] == "POST"]
    assert posts == [
        (f"{API}/schedules/88/complete", {"person": "Ada"}),
        (f"{API}/approvals/601/approve", {}),
        (f"{API}/approvals/602/reject", {"note": "Socks"}),
    ]


async def test_two_families_need_entry_id(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """With two families, a call must say which."""
    await setup_integration(hass, config_entry)
    staging = "https://api.staging.learning.longbridgelabs.dev"
    family = load("family.json")
    family["family"].update(id="fam_2", name="The Others")
    family["people"] = []
    mock_api.get(f"{staging}/v1/family", json=family)
    mock_api.get(f"{staging}/v1/summary", json={"date": "2026-12-07", "cursor": 5, "children": [], "approvals": {}})
    mock_api.get(f"{staging}/v1/triggers", json=[])
    mock_api.get(f"{staging}/v1/chores", json=[])
    other = MockConfigEntry(
        domain=DOMAIN, title="The Others", unique_id="fam_2", data={**config_entry.data, CONF_BASE_URL: staging}
    )
    await setup_integration(hass, other)
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "approve_all", {}, blocking=True)
    assert err.value.translation_key == "multiple_families"


async def test_dropdowns_list_triggers_by_title(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """The trigger dropdown shows chore titles, valued by trigger id."""
    from homeassistant.helpers.service import async_get_all_descriptions

    await setup_integration(hass, config_entry)
    descriptions = await async_get_all_descriptions(hass)
    trigger = descriptions[DOMAIN]["trigger_chore"]["fields"]["trigger"]["selector"]["select"]
    assert {"label": "Put away clean clothes", "value": "7"} in trigger["options"]
    assert trigger["custom_value"] is True
    people = descriptions[DOMAIN]["trigger_chore"]["fields"]["assign_to"]["selector"]["select"]["options"]
    assert {"label": "Ada", "value": "Ada"} in people


async def test_dropdowns_drop_an_unloaded_family(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Unloading the family takes its triggers and people out of the dropdowns."""
    from homeassistant.helpers.service import async_get_all_descriptions

    await setup_integration(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    descriptions = await async_get_all_descriptions(hass)
    assert descriptions[DOMAIN]["trigger_chore"]["fields"]["trigger"]["selector"]["select"]["options"] == []
    assert descriptions[DOMAIN]["trigger_chore"]["fields"]["assign_to"]["selector"]["select"]["options"] == []
