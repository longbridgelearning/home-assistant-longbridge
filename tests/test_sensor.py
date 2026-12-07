"""Entities from the summary."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.longbridge.const import DOMAIN

from .conftest import API, setup_integration


async def test_entities(hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry) -> None:
    """Each child gets chores, school and tokens entities; the family pending approvals."""
    await setup_integration(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED

    done = hass.states.get("sensor.ada_chores_done")
    assert done.state == "3"
    assert done.attributes["due"] == 5
    assert done.attributes["pending"] == 1
    assert done.attributes["left"] == 1
    assert hass.states.get("sensor.ada_chores_left").state == "1"
    assert hass.states.get("sensor.ada_tokens").state == "42"
    school = hass.states.get("binary_sensor.ada_school_done_today")
    assert school.state == STATE_ON
    assert school.attributes["minutes"] == 17
    assert hass.states.get("binary_sensor.ada_all_chores_done").state == STATE_OFF
    assert hass.states.get("event.ada_events") is not None

    # Theo has no Lessons and no Jar: no school or tokens entities.
    assert hass.states.get("sensor.theo_chores_done").state == "2"
    assert hass.states.get("binary_sensor.theo_all_chores_done").state == STATE_ON
    assert hass.states.get("sensor.theo_tokens") is None
    assert hass.states.get("binary_sensor.theo_school_done_today") is None

    assert hass.states.get("sensor.the_hollands_pending_approvals").state == "2"

    devices = dr.async_get(hass)
    ada = devices.async_get_device_by_identifier((DOMAIN, "p_ada"), config_entry.entry_id)
    family = devices.async_get_device_by_identifier((DOMAIN, "fam_1"), config_entry.entry_id)
    assert ada.name == "Ada"
    assert family.name == "The Hollands"
    assert ada.via_device_id == family.id


async def test_auth_failure_starts_reauth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """A 401 at start-up asks for a new key."""
    aioclient_mock.get(f"{API}/family", status=401, json={"error": {"code": "unauthorized", "message": "no"}})
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]


async def test_diagnostics_redact(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Diagnostics leave out the key and names."""
    from custom_components.longbridge.diagnostics import async_get_config_entry_diagnostics

    await setup_integration(hass, config_entry)
    diag = await async_get_config_entry_diagnostics(hass, config_entry)
    text = str(diag)
    assert "secret" not in text
    assert "Ada" not in text
    assert diag["summary"]["children"][0]["chores"]["done"] == 3
