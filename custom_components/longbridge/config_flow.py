"""Config flow for Longbridge: an API key (and the API's address)."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_KEY
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
import probatio as vol

from .api import LongbridgeAuthError, LongbridgeClient, LongbridgeConnectionError, LongbridgeError, normalize_base_url
from .const import API_KEY_PREFIX, CONF_BASE_URL, DEFAULT_BASE_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)

KEY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class LongbridgeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a Longbridge family."""

    VERSION = 1
    MINOR_VERSION = 1

    async def _validate(self, api_key: str, base_url: str) -> tuple[dict[str, Any] | None, dict[str, str]]:
        """Return (GET /v1/family's answer, errors)."""
        if not api_key.startswith(API_KEY_PREFIX):
            return None, {CONF_API_KEY: "invalid_key_format"}
        client = LongbridgeClient(async_get_clientsession(self.hass), api_key, base_url)
        try:
            answer = await client.get_family()
            # An answer with no family id can't name an entry: the same as no answer.
            if not str((answer.get("family") or {}).get("id") or ""):
                _LOGGER.error("The Longbridge API's family answer has no family id")
                return None, {"base": "cannot_connect"}
            return answer, {}
        except LongbridgeAuthError:
            return None, {"base": "invalid_auth"}
        except LongbridgeConnectionError:
            return None, {"base": "cannot_connect"}
        except LongbridgeError:
            return None, {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Unexpected error checking the Longbridge API key")
            return None, {"base": "unknown"}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the API key."""
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            base_url = normalize_base_url(user_input.get(CONF_BASE_URL))
            answer, errors = await self._validate(api_key, base_url)
            if answer is not None:
                family = answer.get("family") or {}
                await self.async_set_unique_id(str(family.get("id")))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=family.get("name") or "Longbridge",
                    data={CONF_API_KEY: api_key, CONF_BASE_URL: base_url},
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_API_KEY): KEY_SELECTOR,
                vol.Required(CONF_BASE_URL, default=DEFAULT_BASE_URL): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.URL)
                ),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The key was refused: ask for a new one."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for a new API key for the same family."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            answer, errors = await self._validate(api_key, entry.data.get(CONF_BASE_URL, DEFAULT_BASE_URL))
            if answer is not None:
                await self.async_set_unique_id(str((answer.get("family") or {}).get("id")))
                self._abort_if_unique_id_mismatch(reason="wrong_family")
                return self.async_update_reload_and_abort(entry, data_updates={CONF_API_KEY: api_key})
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): KEY_SELECTOR}),
            description_placeholders={"family": entry.title},
            errors=errors,
        )
