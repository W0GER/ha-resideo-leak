"""DataUpdateCoordinator for Resideo Leak Detectors."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, OAuth2TokenRequestBaseError
from homeassistant.helpers import config_entry_oauth2_flow, device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    LeakDetector,
    ResideoApiClient,
    ResideoApiError,
    ResideoAuthError,
    ResideoRateLimitError,
    is_leak_detector,
)
from .const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_RATE_LIMIT_BACKOFF_S,
    DEFAULT_SCAN_INTERVAL_MIN,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

# A device must be missing from this many consecutive successful polls before
# it is removed, so a transient partial response does not delete entities.
MISSING_POLLS_BEFORE_REMOVAL = 3

type ResideoLeakConfigEntry = ConfigEntry[ResideoLeakCoordinator]


class ResideoOAuth2Session(config_entry_oauth2_flow.OAuth2Session):
    """OAuth2Session that can force a refresh after a 401."""

    async def async_force_refresh_token(self) -> None:
        """Refresh the token even if it has not expired yet."""
        new_token = await self.implementation.async_refresh_token(self.token)
        self.hass.config_entries.async_update_entry(
            self.config_entry, data={**self.config_entry.data, "token": new_token}
        )


class ResideoLeakCoordinator(DataUpdateCoordinator[dict[str, LeakDetector]]):
    """Poll all leak detectors for one Resideo account."""

    config_entry: ResideoLeakConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ResideoLeakConfigEntry,
        oauth_session: ResideoOAuth2Session,
        client: ResideoApiClient,
    ) -> None:
        """Initialize the coordinator."""
        minutes = config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MIN
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=float(minutes)),
        )
        self.oauth_session = oauth_session
        self.client = client
        self._missing_counts: dict[str, int] = {}

    async def _async_update_data(self) -> dict[str, LeakDetector]:
        """Fetch all detectors, mapping errors for the coordinator."""
        try:
            try:
                detectors = await self._async_fetch()
            except ResideoAuthError:
                # Honeywell sometimes invalidates tokens early; refresh once.
                _LOGGER.debug("Access token rejected; forcing a token refresh")
                await self.oauth_session.async_force_refresh_token()
                detectors = await self._async_fetch()
        except ResideoAuthError as err:
            raise ConfigEntryAuthFailed(
                "Resideo rejected the access token after a refresh"
            ) from err
        except ConfigEntryAuthFailed:
            # Includes OAuth2TokenRequestReauthError (refresh token rejected).
            raise
        except ResideoRateLimitError as err:
            delay = err.retry_after or DEFAULT_RATE_LIMIT_BACKOFF_S
            _LOGGER.warning(
                "Resideo API rate limit hit (HTTP 429); next poll in %d s. "
                "Consider a longer polling interval in the integration options",
                delay,
            )
            raise UpdateFailed(
                f"Rate limited by the Resideo API; retrying in {delay:.0f} s",
                retry_after=delay,
            ) from err
        except OAuth2TokenRequestBaseError as err:
            raise UpdateFailed(f"Token refresh failed: {err}") from err
        except ResideoApiError as err:
            raise UpdateFailed(str(err)) from err

        self._async_remove_stale_devices(detectors)
        return detectors

    async def _async_fetch(self) -> dict[str, LeakDetector]:
        """Discover detectors from /v2/locations, then fetch each one."""
        await self.oauth_session.async_ensure_token_valid()
        locations = await self.client.async_get_locations()

        embedded: dict[str, tuple[str, dict[str, Any]]] = {}
        for location in locations:
            location_id = str(location.get("locationID"))
            for device in location.get("devices") or []:
                if is_leak_detector(device) and device.get("deviceID"):
                    embedded[str(device["deviceID"])] = (location_id, device)

        results = await asyncio.gather(
            *(
                self.client.async_get_leak_detector(location_id, device_id)
                for device_id, (location_id, _) in embedded.items()
            ),
            return_exceptions=True,
        )

        detectors: dict[str, LeakDetector] = {}
        for (device_id, (location_id, summary)), result in zip(
            embedded.items(), results, strict=True
        ):
            if isinstance(result, (ResideoAuthError, ResideoRateLimitError)):
                raise result
            if isinstance(result, BaseException):
                if not isinstance(result, ResideoApiError):
                    raise result
                # Fall back to the copy embedded in /v2/locations.
                _LOGGER.debug(
                    "Detail request for %s failed (%s); using location data",
                    device_id,
                    result,
                )
                detail: dict[str, Any] = {}
            else:
                detail = result
            detectors[device_id] = LeakDetector.from_api(
                {**summary, **detail}, location_id
            )
        return detectors

    def _async_remove_stale_devices(self, detectors: dict[str, LeakDetector]) -> None:
        """Remove registry devices that stayed missing for several polls."""
        registry = dr.async_get(self.hass)
        for device in dr.async_entries_for_config_entry(
            registry, self.config_entry.entry_id
        ):
            device_id = next(
                (ident for domain, ident in device.identifiers if domain == DOMAIN),
                None,
            )
            if device_id is None:
                continue
            if device_id in detectors:
                self._missing_counts.pop(device_id, None)
                continue
            count = self._missing_counts.get(device_id, 0) + 1
            self._missing_counts[device_id] = count
            if count >= MISSING_POLLS_BEFORE_REMOVAL:
                _LOGGER.info(
                    "Removing leak detector %s; it left the account", device_id
                )
                registry.async_remove_device(device.id)
                self._missing_counts.pop(device_id, None)
