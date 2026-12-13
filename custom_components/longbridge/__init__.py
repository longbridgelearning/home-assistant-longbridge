"""The Longbridge integration: chores, school and tokens from Longbridge Learning."""

from __future__ import annotations

from homeassistant.const import CONF_API_KEY, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import LongbridgeClient
from .const import CONF_BASE_URL, DOMAIN
from .coordinator import LongbridgeConfigEntry, LongbridgeCoordinator
from .entity import family_device
from .services import async_setup_services, async_update_service_options

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.EVENT, Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the services (once, for every family)."""
    await async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LongbridgeConfigEntry) -> bool:
    """Set up one family from a config entry."""
    client = LongbridgeClient(
        async_get_clientsession(hass),
        entry.data[CONF_API_KEY],
        entry.data.get(CONF_BASE_URL),
    )
    coordinator = LongbridgeCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    # The family's device first: each child's device links to it.
    coordinator.family_device_id = (
        dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, **family_device(coordinator)).id
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.async_start_event_polling()
    async_update_service_options(hass)
    entry.async_on_unload(coordinator.async_add_listener(lambda: async_update_service_options(hass)))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LongbridgeConfigEntry) -> bool:
    """Unload a config entry, and take its triggers, chores and people out of the services' dropdowns."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        # The entry is UNLOAD_IN_PROGRESS now, so the dropdowns list only the families still loaded.
        async_update_service_options(hass)
    return unloaded
