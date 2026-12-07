"""Base entities for Longbridge."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LongbridgeCoordinator


def family_device(coordinator: LongbridgeCoordinator) -> DeviceInfo:
    """The family's device (family-wide entities)."""
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.family_id)},
        name=coordinator.family_name,
        manufacturer="Longbridge Learning",
        model="Family",
        entry_type=DeviceEntryType.SERVICE,
        configuration_url="https://longbridgelearning.com",
    )


class LongbridgeFamilyEntity(CoordinatorEntity[LongbridgeCoordinator]):
    """An entity for the whole family."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: LongbridgeCoordinator, key: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator)
        self._attr_translation_key = key
        self._attr_unique_id = f"{coordinator.family_id}_{key}"
        self._attr_device_info = family_device(coordinator)


class LongbridgeChildEntity(CoordinatorEntity[LongbridgeCoordinator]):
    """An entity for one child (one device per child)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: LongbridgeCoordinator, person_id: str, key: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator)
        self.person_id = person_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{person_id}_{key}"
        child = coordinator.data.children.get(person_id, {})
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, person_id)},
            name=child.get("name") or person_id,
            manufacturer="Longbridge Learning",
            model="Child",
            entry_type=DeviceEntryType.SERVICE,
        )
        if coordinator.family_device_id:
            self._attr_device_info["via_device_id"] = coordinator.family_device_id

    @property
    def child(self) -> dict[str, Any] | None:
        """This child's part of the latest summary."""
        return self.coordinator.data.children.get(self.person_id) if self.coordinator.data else None

    @property
    def available(self) -> bool:
        """Available while the summary still lists the child."""
        return super().available and self.child is not None
