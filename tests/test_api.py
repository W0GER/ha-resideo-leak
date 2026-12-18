"""Tests for response parsing and the API client."""

from __future__ import annotations

from http import HTTPStatus

import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.resideo_leak.api import (
    LeakDetector,
    ResideoApiClient,
    ResideoApiError,
    ResideoAuthError,
    ResideoRateLimitError,
    _parse_retry_after,
    is_leak_detector,
)
from custom_components.resideo_leak.entity import format_serial_number
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .conftest import (
    BASEMENT_ID,
    LOCATION_ID,
    LOCATIONS_URL,
    detector_url,
    load_fixture,
)


def test_parse_detail() -> None:
    """A full detail response maps onto LeakDetector."""
    detector = LeakDetector.from_api(load_fixture("detector_basement.json"), "1")
    assert detector.device_id == BASEMENT_ID
    assert detector.name == "Basement"
    assert detector.water_present is False
    assert detector.leak_detected is False
    assert detector.temperature_c == 20.5
    assert detector.humidity == 45.0
    assert detector.battery == 90.0
    assert detector.online is True
    assert detector.firmware == "1.2.3"
    assert detector.wifi_signal == -45.0


def test_leak_reported_only_as_alarm() -> None:
    """Some L1 units keep waterPresent false and raise an open leak alarm."""
    data = load_fixture("detector_basement.json")
    data["currentAlarms"] = [{"type": "WaterLeak", "created": "2026-12-18T10:00:00"}]
    detector = LeakDetector.from_api(data, "1")
    assert detector.water_present is False
    assert detector.leak_alarm is True
    assert detector.leak_detected is True


def test_resolved_leak_alarm_is_ignored() -> None:
    """A resolved leak alarm does not count as a leak."""
    data = load_fixture("detector_basement.json")
    data["currentAlarms"] = [
        {"type": "WaterLeak", "created": "x", "resolved": "2026-12-18T11:00:00"}
    ]
    assert LeakDetector.from_api(data, "1").leak_detected is False


@pytest.mark.parametrize(
    ("changes", "online"),
    [
        ({"isDeviceOffline": True}, False),
        ({"hasDeviceCheckedIn": False}, False),
        ({"isAlive": False}, False),
        ({}, True),
    ],
)
def test_online_flags(changes: dict[str, bool], online: bool) -> None:
    """Any offline indicator marks the detector offline."""
    data = {**load_fixture("detector_basement.json"), **changes}
    assert LeakDetector.from_api(data, "1").online is online


def test_missing_optional_fields() -> None:
    """Missing readings become None instead of failing."""
    detector = LeakDetector.from_api(
        {"deviceID": "x", "deviceClass": "LeakDetector"}, "1"
    )
    assert detector.temperature_c is None
    assert detector.humidity is None
    assert detector.battery is None
    assert detector.online is True
    assert detector.name == "Leak Detector"


def test_is_leak_detector() -> None:
    """Only leak detectors are picked from /v2/locations."""
    devices = load_fixture("locations.json")[0]["devices"]
    assert [is_leak_detector(d) for d in devices] == [False, True, True]


def test_parse_retry_after() -> None:
    """Retry-After accepts seconds; junk is ignored."""
    assert _parse_retry_after("120") == 120.0
    assert _parse_retry_after(None) is None
    assert _parse_retry_after("soon") is None
    assert _parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0


async def _token() -> str:
    return "tok"


async def test_client_sends_apikey_and_bearer(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Every request carries the apikey query param and Bearer token."""
    aioclient_mock.get(
        detector_url(BASEMENT_ID), json=load_fixture("detector_basement.json")
    )
    client = ResideoApiClient(async_get_clientsession(hass), "key123", _token)
    data = await client.async_get_leak_detector(LOCATION_ID, BASEMENT_ID)
    assert data["deviceID"] == BASEMENT_ID

    _, url, _, headers = aioclient_mock.mock_calls[-1]
    assert url.query["apikey"] == "key123"
    assert url.query["locationId"] == LOCATION_ID
    assert headers["Authorization"] == "Bearer tok"


@pytest.mark.parametrize(
    ("status", "headers", "error"),
    [
        (HTTPStatus.UNAUTHORIZED, None, ResideoAuthError),
        (HTTPStatus.FORBIDDEN, None, ResideoAuthError),
        (HTTPStatus.TOO_MANY_REQUESTS, {"Retry-After": "60"}, ResideoRateLimitError),
        (HTTPStatus.INTERNAL_SERVER_ERROR, None, ResideoApiError),
    ],
)
async def test_client_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    status: HTTPStatus,
    headers: dict[str, str] | None,
    error: type[Exception],
) -> None:
    """HTTP errors map to client exceptions."""
    aioclient_mock.get(LOCATIONS_URL, status=status, headers=headers)
    client = ResideoApiClient(async_get_clientsession(hass), "key", _token)
    with pytest.raises(error) as exc_info:
        await client.async_get_locations()
    if isinstance(exc_info.value, ResideoRateLimitError):
        assert exc_info.value.retry_after == 60.0


@pytest.mark.parametrize(
    ("mac", "expected"),
    [
        ("00D02D000001", "00:D0:2D:00:00:01"),
        ("00:d0:2d:00:00:01", "00:D0:2D:00:00:01"),
        ("00-D0-2D-00-00-01", "00:D0:2D:00:00:01"),
        ("odd", "ODD"),
        ("", None),
        (None, None),
    ],
)
def test_format_serial_number(mac: str | None, expected: str | None) -> None:
    """MAC addresses are normalized for the serial number."""
    assert format_serial_number(mac) == expected
