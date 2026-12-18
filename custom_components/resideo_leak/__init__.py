"""The Resideo Leak Detectors integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_entry_oauth2_flow, device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import ResideoApiClient, ResideoOAuth2Implementation
from .const import DOMAIN
from .coordinator import (
    ResideoLeakConfigEntry,
    ResideoLeakCoordinator,
    ResideoOAuth2Session,
)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ResideoLeakConfigEntry) -> bool:
    """Set up Resideo Leak Detectors from a config entry."""
    implementation = (
        await config_entry_oauth2_flow.async_get_config_entry_implementation(
            hass, entry
        )
    )
    if not isinstance(implementation, ResideoOAuth2Implementation):
        raise TypeError("Unexpected auth implementation; cannot read consumer key")

    oauth_session = ResideoOAuth2Session(hass, entry, implementation)

    async def _get_access_token() -> str:
        await oauth_session.async_ensure_token_valid()
        return str(oauth_session.token["access_token"])

    client = ResideoApiClient(
        async_get_clientsession(hass),
        api_key=implementation.client_id,
        get_access_token=_get_access_token,
    )
    coordinator = ResideoLeakCoordinator(hass, entry, oauth_session, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: ResideoLeakConfigEntry
) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ResideoLeakConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Allow manual removal of a device that the account no longer reports."""
    detectors = entry.runtime_data.data or {}
    return not any(
        domain == DOMAIN and ident in detectors for domain, ident in device.identifiers
    )
