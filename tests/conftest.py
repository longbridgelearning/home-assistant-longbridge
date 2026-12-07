"""Fixtures for the Longbridge tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.longbridge.const import CONF_BASE_URL, DEFAULT_BASE_URL, DOMAIN

API = f"{DEFAULT_BASE_URL}/v1"
API_KEY = "lbk.fam_1.k1.secret"
FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> Any:
    """A JSON fixture."""
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/longbridge."""


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """A config entry for the Hollands."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="The Hollands",
        unique_id="fam_1",
        data={CONF_API_KEY: API_KEY, CONF_BASE_URL: DEFAULT_BASE_URL},
    )


@pytest.fixture
def mock_api(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """The read routes, answering the fixtures."""
    aioclient_mock.get(f"{API}/family", json=load("family.json"))
    aioclient_mock.get(f"{API}/summary", json=load("summary.json"))
    aioclient_mock.get(f"{API}/triggers", json=load("triggers.json"))
    aioclient_mock.get(f"{API}/chores", json=load("chores.json"))
    return aioclient_mock


async def setup_integration(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add the entry and set it up."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
