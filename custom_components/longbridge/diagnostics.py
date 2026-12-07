"""Diagnostics for Longbridge (the API key and names are redacted)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant

from .coordinator import LongbridgeConfigEntry

TO_REDACT = {CONF_API_KEY, "name", "person_name", "chore_title", "title", "avatar", "announcement"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: LongbridgeConfigEntry) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "family": async_redact_data(coordinator.family, TO_REDACT),
        "people": async_redact_data(coordinator.people, TO_REDACT),
        "triggers": len(coordinator.triggers),
        "chores": len(coordinator.chores),
        "cursor": coordinator.cursor,
        "summary": async_redact_data(coordinator.data.summary if coordinator.data else {}, TO_REDACT),
        "last_update_success": coordinator.last_update_success,
    }
