"""Base entity for Resideo Leak Detectors."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import LeakDetector
from .const import DOMAIN, MANUFACTURER, MODEL
from .coordinator import ResideoLeakCoordinator


class ResideoLeakEntity(CoordinatorEntity[ResideoLeakCoordinator]):
    """An entity tied to one leak detector."""

    _attr_has_entity_name = True
    #: False for entities that stay meaningful while the device is offline.
    requires_online: bool = True

    def __init__(
        self,
        coordinator: ResideoLeakCoordinator,
        device_id: str,
        description: EntityDescription,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._device_id = device_id
        self._attr_unique_id = f"{device_id}_{description.key}"
        detector = coordinator.data[device_id]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=detector.name,
            manufacturer=MANUFACTURER,
            model=MODEL,
            sw_version=detector.firmware,
            serial_number=format_serial_number(detector.mac),
        )

    @property
    def detector(self) -> LeakDetector | None:
        """Return the latest data for this detector, if present."""
        return (self.coordinator.data or {}).get(self._device_id)

    @property
    def available(self) -> bool:
        """Unavailable if the API failed, the device is gone, or it is offline."""
        detector = self.detector
        if not super().available or detector is None:
            return False
        return detector.online or not self.requires_online


def format_serial_number(mac: str | None) -> str | None:
    """Return the MAC address as an uppercase, colon-separated serial number."""
    if not mac:
        return None
    return dr.format_mac(mac).upper()


def async_add_new_device_entities(
    coordinator: ResideoLeakCoordinator,
    add_entities: Callable[[Iterable[Entity]], None],
    build: Callable[[str], list[Entity]],
) -> Callable[[], None]:
    """Add entities for current detectors and any that appear later.

    Returns the listener remover, to be registered with entry.async_on_unload.
    """
    known: set[str] = set()
    registry = dr.async_get(coordinator.hass)
    entry_id = coordinator.config_entry.entry_id

    @callback
    def _add_new() -> None:
        # Forget detectors whose device was removed so they can come back.
        removed = {
            device_id
            for device_id in known
            if not registry.async_get_device_by_identifier(
                (DOMAIN, device_id), entry_id
            )
        }
        known.difference_update(removed)
        new_ids = set(coordinator.data or {}) - known
        if not new_ids:
            return
        known.update(new_ids)
        add_entities(
            [entity for device_id in sorted(new_ids) for entity in build(device_id)]
        )

    _add_new()
    return coordinator.async_add_listener(_add_new)
