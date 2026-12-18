"""Diagnostics for Resideo Leak Detectors."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .coordinator import ResideoLeakConfigEntry

TO_REDACT = {
    "access_token",
    "refresh_token",
    "client_secret",
    "consumer_secret",
    "apikey",
    "deviceMac",
    "macID",
    "streetAddress",
    "city",
    "zipcode",
    "geoFences",
    "users",
    "latitude",
    "longitude",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ResideoLeakConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry, with secrets redacted."""
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "detectors": {
            device_id: async_redact_data(detector.raw, TO_REDACT)
            for device_id, detector in (coordinator.data or {}).items()
        },
        "last_update_success": coordinator.last_update_success,
    }
