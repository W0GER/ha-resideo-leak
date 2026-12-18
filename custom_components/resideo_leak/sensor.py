"""Sensors for Resideo Leak Detectors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import LeakDetector
from .coordinator import ResideoLeakConfigEntry, ResideoLeakCoordinator
from .entity import ResideoLeakEntity, async_add_new_device_entities

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ResideoSensorEntityDescription(SensorEntityDescription):
    """Describes a Resideo leak detector sensor."""

    value_fn: Callable[[LeakDetector], float | None]


SENSORS: tuple[ResideoSensorEntityDescription, ...] = (
    ResideoSensorEntityDescription(
        key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        # The API reports Celsius; HA converts to the user's unit system.
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda d: d.temperature_c,
    ),
    ResideoSensorEntityDescription(
        key="humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value_fn=lambda d: d.humidity,
    ),
    ResideoSensorEntityDescription(
        key="battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.battery,
    ),
    ResideoSensorEntityDescription(
        key="wifi_signal",
        translation_key="wifi_signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.wifi_signal,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ResideoLeakConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensors, including for detectors added later."""
    coordinator = entry.runtime_data

    def _build(device_id: str) -> list[Entity]:
        detector = coordinator.data[device_id]
        # Skip sensors whose reading the API does not provide for this device.
        return [
            ResideoSensor(coordinator, device_id, description)
            for description in SENSORS
            if description.value_fn(detector) is not None
        ]

    entry.async_on_unload(
        async_add_new_device_entities(coordinator, async_add_entities, _build)
    )


class ResideoSensor(ResideoLeakEntity, SensorEntity):
    """A numeric reading from a leak detector."""

    entity_description: ResideoSensorEntityDescription

    def __init__(
        self,
        coordinator: ResideoLeakCoordinator,
        device_id: str,
        description: ResideoSensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_id, description)

    @property
    def native_value(self) -> float | None:
        """Return the reading."""
        detector = self.detector
        return None if detector is None else self.entity_description.value_fn(detector)
