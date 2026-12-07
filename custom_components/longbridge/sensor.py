"""Sensors for Longbridge: chores done and left, tokens, pending approvals."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LongbridgeConfigEntry, LongbridgeCoordinator
from .entity import LongbridgeChildEntity, LongbridgeFamilyEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ChildSensorDescription(SensorEntityDescription):
    """A child sensor: its value, attributes, and whether the summary has it."""

    value_fn: Callable[[dict[str, Any]], Any]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    exists_fn: Callable[[dict[str, Any]], bool] = lambda child: True


def _chores(child: dict[str, Any]) -> dict[str, Any]:
    return child.get("chores") or {}


CHILD_SENSORS: tuple[ChildSensorDescription, ...] = (
    ChildSensorDescription(
        key="chores_done",
        translation_key="chores_done",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="chores",
        value_fn=lambda c: _chores(c).get("done"),
        attrs_fn=lambda c: {
            "due": _chores(c).get("due"),
            "pending": _chores(c).get("pending"),
            "left": _chores(c).get("left"),
        },
    ),
    ChildSensorDescription(
        key="chores_left",
        translation_key="chores_left",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="chores",
        value_fn=lambda c: _chores(c).get("left"),
    ),
    ChildSensorDescription(
        key="tokens",
        translation_key="tokens",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="tokens",
        value_fn=lambda c: (c.get("tokens") or {}).get("balance"),
        exists_fn=lambda c: c.get("tokens") is not None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LongbridgeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the family's sensors, and each child's as they appear."""
    coordinator = entry.runtime_data
    async_add_entities([PendingApprovalsSensor(coordinator)])
    known: set[tuple[str, str]] = set()

    @callback
    def add_children() -> None:
        new: list[SensorEntity] = []
        for person_id, child in coordinator.data.children.items():
            for description in CHILD_SENSORS:
                if (person_id, description.key) in known or not description.exists_fn(child):
                    continue
                known.add((person_id, description.key))
                new.append(ChildSensor(coordinator, person_id, description))
        if new:
            async_add_entities(new)

    add_children()
    entry.async_on_unload(coordinator.async_add_listener(add_children))


class ChildSensor(LongbridgeChildEntity, SensorEntity):
    """A number from one child's summary."""

    entity_description: ChildSensorDescription

    def __init__(self, coordinator: LongbridgeCoordinator, person_id: str, description: ChildSensorDescription) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, person_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        """The value from the summary."""
        return self.entity_description.value_fn(self.child) if self.child else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Extra numbers, e.g. due/pending/left."""
        if self.child and self.entity_description.attrs_fn:
            return self.entity_description.attrs_fn(self.child)
        return None


class PendingApprovalsSensor(LongbridgeFamilyEntity, SensorEntity):
    """Completions waiting for a parent."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "chores"

    def __init__(self, coordinator: LongbridgeCoordinator) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, "pending_approvals")

    @property
    def native_value(self) -> int | None:
        """How many completions wait for approval."""
        return (self.coordinator.data.summary.get("approvals") or {}).get("pending")
