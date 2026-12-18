"""Honeywell Home / Resideo API client and OAuth2 implementation."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from http import HTTPStatus
import logging
import re
from typing import Any, cast

from aiohttp import (
    ClientError,
    ClientResponseError,
    ClientSession,
    ClientTimeout,
    encode_basic_auth,
)

from homeassistant.components.application_credentials import AuthImplementation
from homeassistant.exceptions import (
    OAuth2TokenRequestConnectionError,
    OAuth2TokenRequestError,
    OAuth2TokenRequestReauthError,
    OAuth2TokenRequestTransientError,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .const import API_BASE, DEVICE_CLASS_LEAK_DETECTOR

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = ClientTimeout(total=30)
_LEAK_ALARM_RE = re.compile(r"leak", re.IGNORECASE)


class ResideoOAuth2Implementation(AuthImplementation):
    """OAuth2 implementation for Resideo.

    Honeywell's token endpoint expects HTTP Basic auth with
    consumerKey:consumerSecret (as HA core's `lyric` integration does).
    """

    @property
    def extra_authorize_data(self) -> dict[str, Any]:
        """Show the Resideo (not First Alert) app selection on sign-in."""
        return {"appSelect": "1"}

    async def _token_request(self, data: dict[str, Any]) -> dict[str, Any]:
        """Make a token request, mapping failures to HA's OAuth2 errors."""
        session = async_get_clientsession(self.hass)
        data["client_id"] = self.client_id
        headers = {
            "Authorization": encode_basic_auth(self.client_id, self.client_secret),
            "Content-Type": "application/x-www-form-urlencoded",
        }
        try:
            resp = await session.post(
                self.token_url, headers=headers, data=data, timeout=REQUEST_TIMEOUT
            )
            if resp.status >= 400:
                # Status only: the body may echo request details.
                _LOGGER.debug("Token request failed with HTTP %s", resp.status)
            resp.raise_for_status()
            return cast(dict[str, Any], await resp.json())
        except ClientResponseError as err:
            kwargs: dict[str, Any] = {
                "request_info": err.request_info,
                "history": err.history,
                "status": err.status,
                "message": err.message,
                "headers": err.headers,
                "domain": self.domain,
            }
            if err.status == HTTPStatus.TOO_MANY_REQUESTS or err.status >= 500:
                raise OAuth2TokenRequestTransientError(**kwargs) from err
            if 400 <= err.status < 500:
                # e.g. 400 invalid_grant: refresh token expired or revoked.
                raise OAuth2TokenRequestReauthError(**kwargs) from err
            raise OAuth2TokenRequestError(**kwargs) from err
        except ClientError as err:
            raise OAuth2TokenRequestConnectionError(domain=self.domain) from err


class ResideoApiError(Exception):
    """Generic API failure."""


class ResideoAuthError(ResideoApiError):
    """The API rejected the access token (HTTP 401/403)."""


class ResideoRateLimitError(ResideoApiError):
    """The API returned HTTP 429."""

    def __init__(self, retry_after: float | None) -> None:
        """Store the server-provided Retry-After, in seconds, if any."""
        super().__init__(f"Rate limited (retry_after={retry_after})")
        self.retry_after = retry_after


def _parse_retry_after(value: str | None) -> float | None:
    """Parse a Retry-After header (seconds or HTTP date)."""
    if not value:
        return None
    try:
        return max(float(value), 0.0)
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except TypeError, ValueError:
        return None
    return max((when - dt_util.utcnow()).total_seconds(), 0.0)


def _as_float(value: Any) -> float | None:
    """Return value as float, or None if it is missing or not numeric."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except TypeError, ValueError:
        return None


@dataclass(frozen=True, slots=True)
class LeakDetector:
    """Normalized state of one leak detector."""

    device_id: str
    location_id: str
    name: str
    water_present: bool
    leak_alarm: bool
    temperature_c: float | None
    humidity: float | None
    battery: float | None
    online: bool
    firmware: str | None
    mac: str | None
    wifi_signal: float | None
    last_checkin: str | None
    alarms: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def leak_detected(self) -> bool:
        """Return True if water is present or a leak alarm is open.

        Some L1 units leave waterPresent false and report the leak as an open
        alarm instead (see homebridge-resideo issue #946).
        """
        return self.water_present or self.leak_alarm

    @classmethod
    def from_api(cls, data: dict[str, Any], location_id: str) -> LeakDetector:
        """Build from a /v2/locations device entry or a device detail response."""
        readings = data.get("currentSensorReadings") or {}
        alarms = [a for a in data.get("currentAlarms") or [] if isinstance(a, dict)]
        leak_alarm = any(
            _LEAK_ALARM_RE.search(str(a.get("type") or a.get("Type") or ""))
            and a.get("resolved", a.get("Resolved")) is None
            for a in alarms
        )
        online = (
            data.get("isDeviceOffline") is not True
            and data.get("isAlive") is not False
            and data.get("hasDeviceCheckedIn") is not False
        )
        name = (
            data.get("userDefinedDeviceName")
            or (data.get("deviceSettings") or {}).get("userDefinedName")
            or data.get("name")
            or data.get("deviceType")
            or "Leak Detector"
        )
        return cls(
            device_id=str(data["deviceID"]),
            location_id=location_id,
            name=str(name),
            water_present=data.get("waterPresent") is True,
            leak_alarm=leak_alarm,
            temperature_c=_as_float(readings.get("temperature")),
            humidity=_as_float(readings.get("humidity")),
            battery=_as_float(data.get("batteryRemaining")),
            online=online,
            firmware=data.get("firmwareVer"),
            mac=data.get("deviceMac") or data.get("macID"),
            wifi_signal=_as_float(data.get("wifiSignalStrength")),
            last_checkin=data.get("lastCheckin"),
            alarms=alarms,
            raw=data,
        )


def is_leak_detector(device: dict[str, Any]) -> bool:
    """Return True if a /v2/locations device entry is a water leak detector."""
    return device.get("deviceClass") == DEVICE_CLASS_LEAK_DETECTOR or (
        str(device.get("deviceType", "")).lower() == "water leak detector"
    )


class ResideoApiClient:
    """Minimal async client for the Honeywell Home v2 API."""

    def __init__(
        self,
        websession: ClientSession,
        api_key: str,
        get_access_token: Callable[[], Awaitable[str]],
        base_url: str = API_BASE,
    ) -> None:
        """Initialize the client.

        get_access_token must return a currently valid access token.
        """
        self._session = websession
        self._api_key = api_key
        self._get_access_token = get_access_token
        self._base_url = base_url

    async def _get(self, path: str, params: dict[str, str] | None = None) -> Any:
        token = await self._get_access_token()
        query = {"apikey": self._api_key, **(params or {})}
        try:
            async with self._session.get(
                f"{self._base_url}{path}",
                params=query,
                headers={"Authorization": f"Bearer {token}"},
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                if resp.status in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
                    raise ResideoAuthError(f"HTTP {resp.status} for {path}")
                if resp.status == HTTPStatus.TOO_MANY_REQUESTS:
                    raise ResideoRateLimitError(
                        _parse_retry_after(resp.headers.get("Retry-After"))
                    )
                if resp.status >= 400:
                    raise ResideoApiError(f"HTTP {resp.status} for {path}")
                return await resp.json(content_type=None)
        except (ClientError, TimeoutError) as err:
            raise ResideoApiError(f"Error requesting {path}: {err}") from err

    async def async_get_locations(self) -> list[dict[str, Any]]:
        """Return all locations, each with its embedded devices."""
        data = await self._get("/v2/locations")
        if not isinstance(data, list):
            raise ResideoApiError("Unexpected /v2/locations response")
        return data

    async def async_get_leak_detector(
        self, location_id: str, device_id: str
    ) -> dict[str, Any]:
        """Return the detail document for one water leak detector."""
        data = await self._get(
            f"/v2/devices/waterLeakDetectors/{device_id}",
            {"locationId": location_id},
        )
        if not isinstance(data, dict):
            raise ResideoApiError("Unexpected waterLeakDetectors response")
        return data
