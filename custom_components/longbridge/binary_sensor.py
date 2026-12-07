"""Binary sensors for Longbridge: school done today, all chores done."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LongbridgeConfigEntry, LongbridgeCoordinator, all_chores_done
from .entity import LongbridgeChildEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ChildBinarySensorDescription(BinarySensorEntityDescription):
    """A child binary sensor."""

    value_fn: Callable[[dict[str, Any]], bool | None]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    exists_fn: Callable[[dict[str, Any]], bool] = lambda child: True


CHILD_BINARY_SENSORS: tuple[ChildBinarySensorDescription, ...] = (
    ChildBinarySensorDescription(
        key="school_done",
        translation_key="school_done",
        value_fn=lambda c: bool((c.get("school") or {}).get("done")),
        attrs_fn=lambda c: {
            "minutes": (c.get("school") or {}).get("minutes"),
            "goal_minutes": (c.get("school") or {}).get("goal_minutes"),
        },
        exists_fn=lambda c: c.get("school") is not None,
    ),
    ChildBinarySensorDescription(
        key="all_chores_done",
        translation_key="all_chores_done",
        value_fn=all_chores_done,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LongbridgeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add each child's binary sensors as they appear."""
    coordinator = entry.runtime_data
    known: set[tuple[str, str]] = set()

    @callback
    def add_children() -> None:
        new: list[BinarySensorEntity] = []
        for person_id, child in coordinator.data.children.items():
            for description in CHILD_BINARY_SENSORS:
                if (person_id, description.key) in known or not description.exists_fn(child):
                    continue
                known.add((person_id, description.key))
                new.append(ChildBinarySensor(coordinator, person_id, description))
        if new:
            async_add_entities(new)

    add_children()
    entry.async_on_unload(coordinator.async_add_listener(add_children))


class ChildBinarySensor(LongbridgeChildEntity, BinarySensorEntity):
    """A yes/no from one child's summary."""

    entity_description: ChildBinarySensorDescription

    def __init__(
        self, coordinator: LongbridgeCoordinator, person_id: str, description: ChildBinarySensorDescription
    ) -> None:
        """Set up the binary sensor."""
        super().__init__(coordinator, person_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """The value from the summary."""
        return self.entity_description.value_fn(self.child) if self.child else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Extra numbers, e.g. minutes of school."""
        if self.child and self.entity_description.attrs_fn:
            return self.entity_description.attrs_fn(self.child)
        return None
