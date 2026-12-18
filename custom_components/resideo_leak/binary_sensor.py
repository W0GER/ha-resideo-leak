"""Binary sensors for Resideo Leak Detectors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util.unit_conversion import TemperatureConverter

from .api import LeakDetector
from .const import (
    CONF_FREEZE_THRESHOLD,
    DEFAULT_FREEZE_THRESHOLD_F,
    LOW_BATTERY_PERCENT,
)
from .coordinator import ResideoLeakConfigEntry, ResideoLeakCoordinator
from .entity import ResideoLeakEntity, async_add_new_device_entities

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ResideoBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describes a Resideo leak detector binary sensor."""

    is_on_fn: Callable[[LeakDetector, float], bool | None]
    requires_online: bool = True
    exists_fn: Callable[[LeakDetector], bool] = lambda _: True


def _freeze_risk(detector: LeakDetector, threshold_f: float) -> bool | None:
    if detector.temperature_c is None:
        return None
    temp_f = TemperatureConverter.convert(
        detector.temperature_c, UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT
    )
    return temp_f <= threshold_f


def _low_battery(detector: LeakDetector, _threshold_f: float) -> bool | None:
    if detector.battery is None:
        return None
    return detector.battery < LOW_BATTERY_PERCENT


BINARY_SENSORS: tuple[ResideoBinarySensorEntityDescription, ...] = (
    ResideoBinarySensorEntityDescription(
        key="leak",
        translation_key="leak",
        device_class=BinarySensorDeviceClass.MOISTURE,
        is_on_fn=lambda d, _: d.leak_detected,
    ),
    ResideoBinarySensorEntityDescription(
        key="freeze_risk",
        translation_key="freeze_risk",
        device_class=BinarySensorDeviceClass.COLD,
        is_on_fn=_freeze_risk,
        exists_fn=lambda d: d.temperature_c is not None,
    ),
    ResideoBinarySensorEntityDescription(
        key="low_battery",
        device_class=BinarySensorDeviceClass.BATTERY,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=_low_battery,
        exists_fn=lambda d: d.battery is not None,
    ),
    ResideoBinarySensorEntityDescription(
        key="connectivity",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda d, _: d.online,
        requires_online=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ResideoLeakConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensors, including for detectors added later."""
    coordinator = entry.runtime_data

    def _build(device_id: str) -> list[Entity]:
        detector = coordinator.data[device_id]
        return [
            ResideoBinarySensor(coordinator, device_id, description)
            for description in BINARY_SENSORS
            if description.exists_fn(detector)
        ]

    entry.async_on_unload(
        async_add_new_device_entities(coordinator, async_add_entities, _build)
    )


class ResideoBinarySensor(ResideoLeakEntity, BinarySensorEntity):
    """A boolean state of a leak detector."""

    entity_description: ResideoBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: ResideoLeakCoordinator,
        device_id: str,
        description: ResideoBinarySensorEntityDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, device_id, description)
        self.requires_online = description.requires_online

    @property
    def _threshold_f(self) -> float:
        return float(
            self.coordinator.config_entry.options.get(
                CONF_FREEZE_THRESHOLD, DEFAULT_FREEZE_THRESHOLD_F
            )
        )

    @property
    def is_on(self) -> bool | None:
        """Return the state."""
        detector = self.detector
        if detector is None:
            return None
        return self.entity_description.is_on_fn(detector, self._threshold_f)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose the inputs behind derived states."""
        detector = self.detector
        if detector is None:
            return None
        key = self.entity_description.key
        if key == "leak":
            return {
                "water_present": detector.water_present,
                "leak_alarm": detector.leak_alarm,
                "alarms": [
                    str(a.get("type") or a.get("Type")) for a in detector.alarms
                ],
            }
        if key == "freeze_risk":
            return {"threshold_f": self._threshold_f}
        if key == "connectivity":
            return {"last_checkin": detector.last_checkin}
        return None
