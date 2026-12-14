"""Config flow: add a family with an API key, and re-authenticate."""

from __future__ import annotations

from unittest.mock import patch

import aiohttp
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.longbridge.const import CONF_BASE_URL, DEFAULT_BASE_URL, DOMAIN

from .conftest import API, API_KEY, load

STAGING = "https://api.staging.learning.longbridgelabs.dev"


@pytest.fixture(autouse=True)
def no_setup():
    """Don't set the entry up after the flow."""
    with patch("custom_components.longbridge.async_setup_entry", return_value=True) as mock:
        yield mock


async def _start(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result


async def test_user_flow(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A good key makes an entry named for the family, unique by family id."""
    aioclient_mock.get(f"{STAGING}/v1/family", json=load("family.json"))
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: f" {API_KEY} ", CONF_BASE_URL: f"{STAGING}/v1/"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "The Hollands"
    assert result["data"] == {CONF_API_KEY: API_KEY, CONF_BASE_URL: STAGING}
    assert result["result"].unique_id == "fam_1"
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == f"Bearer {API_KEY}"


async def test_bad_key(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A refused key shows invalid_auth; then a good one works."""
    aioclient_mock.get(
        f"{API}/family",
        status=401,
        json={"error": {"code": "unauthorized", "message": "That key isn't valid."}},
    )
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: API_KEY, CONF_BASE_URL: DEFAULT_BASE_URL}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/family", json=load("family.json"))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: API_KEY, CONF_BASE_URL: DEFAULT_BASE_URL}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_key_format(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A session token (lb1.) or anything else isn't an API key; no request is made."""
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "lb1.session", CONF_BASE_URL: DEFAULT_BASE_URL}
    )
    assert result["errors"] == {CONF_API_KEY: "invalid_key_format"}
    assert aioclient_mock.call_count == 0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"exc": aiohttp.ClientError()},
        {"exc": TimeoutError()},
        {"status": 503, "json": {"error": {"code": "unavailable", "message": "x"}}},
    ],
)
async def test_cannot_connect(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, kwargs) -> None:
    """Network errors and 5xx show cannot_connect."""
    aioclient_mock.get(f"{API}/family", **kwargs)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: API_KEY, CONF_BASE_URL: DEFAULT_BASE_URL}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_already_configured(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """The same family can't be added twice."""
    config_entry.add_to_hass(hass)
    aioclient_mock.get(f"{API}/family", json=load("family.json"))
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "lbk.fam_1.k2.other", CONF_BASE_URL: DEFAULT_BASE_URL}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry) -> None:
    """Reauth asks for a new key, checks it, and stores it."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    aioclient_mock.get(f"{API}/family", status=401, json={"error": {"code": "unauthorized", "message": "no"}})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: "lbk.fam_1.k2.bad"})
    assert result["errors"] == {"base": "invalid_auth"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/family", json=load("family.json"))
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: "lbk.fam_1.k2.new"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_API_KEY] == "lbk.fam_1.k2.new"


async def test_reauth_other_family(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """A key for another family is refused on reauth."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    other = load("family.json")
    other["family"]["id"] = "fam_2"
    aioclient_mock.get(f"{API}/family", json=other)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: "lbk.fam_2.k.x"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_family"
    assert config_entry.data[CONF_API_KEY] == API_KEY


async def test_answer_without_a_family_id(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """An answer with no family id is an error on the form, not an exception."""
    aioclient_mock.get(f"{API}/family", json={"family": {"name": "The Hollands"}, "people": []})
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: API_KEY, CONF_BASE_URL: DEFAULT_BASE_URL}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
