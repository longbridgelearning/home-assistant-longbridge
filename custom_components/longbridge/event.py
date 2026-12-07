"""Event entities for Longbridge: one per child."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CHILD_EVENT_TYPES, SIGNAL_CHILD_EVENT
from .coordinator import LongbridgeConfigEntry, LongbridgeCoordinator
from .entity import LongbridgeChildEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LongbridgeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add an event entity for each child as they appear."""
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_children() -> None:
        new = [ChildEvents(coordinator, pid) for pid in coordinator.data.children if pid not in known]
        known.update(e.person_id for e in new)
        if new:
            async_add_entities(new)

    add_children()
    entry.async_on_unload(coordinator.async_add_listener(add_children))


class ChildEvents(LongbridgeChildEntity, EventEntity):
    """School done, chores completed, approved, triggered, all done."""

    _attr_event_types = CHILD_EVENT_TYPES

    def __init__(self, coordinator: LongbridgeCoordinator, person_id: str) -> None:
        """Set up the event entity."""
        super().__init__(coordinator, person_id, "events")

    async def async_added_to_hass(self) -> None:
        """Listen for this child's events."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_CHILD_EVENT.format(self.coordinator.config_entry.entry_id),
                self._handle_event,
            )
        )

    @callback
    def _handle_event(self, person_id: str, event_type: str, payload: dict[str, Any]) -> None:
        if person_id != self.person_id or event_type not in CHILD_EVENT_TYPES:
            return
        data = payload.get("data") or {}
        attributes = {
            "occurred_at": payload.get("occurred_at"),
            "longbridge_type": payload.get("type"),
        }
        for key in ("chore_title", "title", "chore_id", "minutes"):
            if key in data:
                attributes[key] = data[key]
        self._trigger_event(event_type, attributes)
        self.async_write_ha_state()
