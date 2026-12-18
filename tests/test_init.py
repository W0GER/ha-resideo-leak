"""Tests for setup, the coordinator, entities and diagnostics."""

from __future__ import annotations

from http import HTTPStatus
import time
from typing import Any

from aiohttp import encode_basic_auth
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.resideo_leak.const import (
    CONF_FREEZE_THRESHOLD,
    DEFAULT_RATE_LIMIT_BACKOFF_S,
    DOMAIN,
    OAUTH2_TOKEN,
)
from custom_components.resideo_leak.coordinator import MISSING_POLLS_BEFORE_REMOVAL
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from .conftest import (
    BASEMENT_ID,
    CLIENT_ID,
    CLIENT_SECRET,
    GARAGE_ID,
    LOCATIONS_URL,
    detector_url,
    load_fixture,
    mock_api,
    setup_integration,
)

pytestmark = pytest.mark.usefixtures("setup_credentials")


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, f"{entity_id} missing"
    return state.state


@pytest.mark.usefixtures("api_responses")
async def test_setup_creates_entities(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Both detectors get devices and correct entity states."""
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED

    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, BASEMENT_ID), mock_config_entry.entry_id
    )
    assert device is not None
    assert device.manufacturer == "Resideo"
    assert device.model == "L1 WiFi Water Leak and Freeze Detector"
    assert device.name == "Basement"
    assert device.sw_version == "1.2.3"
    # deviceMac "00D02D000001" is reported as the serial number.
    assert device.serial_number == "00:D0:2D:00:00:01"

    # Basement: dry, 20.5 °C, 45 %, battery 90 %.
    assert _state(hass, "binary_sensor.basement_water_leak") == STATE_OFF
    assert _state(hass, "sensor.basement_temperature") == "20.5"
    assert _state(hass, "sensor.basement_humidity") == "45.0"
    assert _state(hass, "sensor.basement_battery") == "90.0"
    assert _state(hass, "binary_sensor.basement_freeze_risk") == STATE_OFF
    assert _state(hass, "binary_sensor.basement_battery") == STATE_OFF
    assert _state(hass, "binary_sensor.basement_connectivity") == STATE_ON

    # Garage: wet, 3 °C (37.4 °F <= 40 °F), battery 10 %.
    assert _state(hass, "binary_sensor.garage_water_leak") == STATE_ON
    assert _state(hass, "binary_sensor.garage_freeze_risk") == STATE_ON
    assert _state(hass, "binary_sensor.garage_battery") == STATE_ON

    # The thermostat in the same location is ignored.
    assert (
        len(
            dr.async_entries_for_config_entry(
                device_registry, mock_config_entry.entry_id
            )
        )
        == 2
    )


@pytest.mark.usefixtures("api_responses")
async def test_temperature_unit_conversion(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """The Celsius reading is shown in °F on an imperial system."""
    hass.config.units = US_CUSTOMARY_SYSTEM
    await setup_integration(hass, mock_config_entry)
    state = hass.states.get("sensor.basement_temperature")
    assert state is not None
    assert float(state.state) == pytest.approx(68.9)
    assert state.attributes["unit_of_measurement"] == "°F"


@pytest.mark.usefixtures("api_responses")
async def test_wifi_sensor_disabled_by_default(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """The Wi-Fi signal diagnostic sensor starts disabled."""
    await setup_integration(hass, mock_config_entry)
    entry = entity_registry.async_get("sensor.basement_wi_fi_signal")
    assert entry is not None
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert entry.unique_id == f"{BASEMENT_ID}_wifi_signal"


async def test_freeze_threshold_option(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The freeze sensor uses the configured threshold."""
    mock_api(aioclient_mock)
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry, options={CONF_FREEZE_THRESHOLD: 35}
    )
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    # 3 °C is 37.4 °F, above 35 °F.
    assert _state(hass, "binary_sensor.garage_freeze_risk") == STATE_OFF
    state = hass.states.get("binary_sensor.garage_freeze_risk")
    assert state is not None
    assert state.attributes["threshold_f"] == 35


@pytest.mark.parametrize("token_expires_at", [time.time() - 60])
async def test_expired_token_is_refreshed(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """An expired token is refreshed with Basic auth before polling."""
    aioclient_mock.post(
        OAUTH2_TOKEN,
        json={
            "access_token": "refreshed-token",
            "refresh_token": "rotated-refresh-token",
            "expires_in": "1799",
        },
    )
    mock_api(aioclient_mock)
    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    token = mock_config_entry.data["token"]
    assert token["access_token"] == "refreshed-token"
    # A rotated refresh token is persisted.
    assert token["refresh_token"] == "rotated-refresh-token"
    assert token["expires_at"] > time.time() + 1700

    method, url, data, headers = aioclient_mock.mock_calls[0]
    assert method.lower() == "post"
    assert str(url) == OAUTH2_TOKEN
    assert data["grant_type"] == "refresh_token"
    assert data["refresh_token"] == "mock-refresh-token"
    assert headers["Authorization"] == encode_basic_auth(CLIENT_ID, CLIENT_SECRET)
    # Later API calls use the new token.
    assert aioclient_mock.mock_calls[1][3]["Authorization"] == "Bearer refreshed-token"


@pytest.mark.parametrize("token_expires_at", [time.time() - 60])
async def test_refresh_rejected_starts_reauth(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A rejected refresh token (400 invalid_grant) triggers reauth."""
    aioclient_mock.post(
        OAUTH2_TOKEN, status=HTTPStatus.BAD_REQUEST, json={"error": "invalid_grant"}
    )
    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    assert flows[0]["context"]["source"] == SOURCE_REAUTH


@pytest.mark.parametrize("token_expires_at", [time.time() - 60])
async def test_refresh_server_error_retries(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A 5xx from the token endpoint retries setup instead of reauth."""
    aioclient_mock.post(OAUTH2_TOKEN, status=HTTPStatus.SERVICE_UNAVAILABLE)
    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.config_entries.flow.async_progress()


async def test_401_forces_refresh_then_retries(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A 401 on a valid-looking token forces one refresh and retries."""
    calls = {"n": 0}
    locations = load_fixture("locations.json")

    async def _locations(method: str, url: Any, data: Any) -> Any:
        calls["n"] += 1
        status = HTTPStatus.UNAUTHORIZED if calls["n"] == 1 else HTTPStatus.OK
        return _response(method, url, status, locations)

    aioclient_mock.get(LOCATIONS_URL, side_effect=_locations)
    for device_id, name in (
        (BASEMENT_ID, "detector_basement.json"),
        (GARAGE_ID, "detector_garage.json"),
    ):
        aioclient_mock.get(detector_url(device_id), json=load_fixture(name))
    aioclient_mock.post(
        OAUTH2_TOKEN, json={"access_token": "forced-token", "expires_in": 1799}
    )

    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert mock_config_entry.data["token"]["access_token"] == "forced-token"
    # The refresh token was kept when the response did not rotate it.
    assert mock_config_entry.data["token"]["refresh_token"] == "mock-refresh-token"


async def test_persistent_401_starts_reauth(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A 401 that survives a refresh triggers reauth."""
    aioclient_mock.get(LOCATIONS_URL, status=HTTPStatus.UNAUTHORIZED)
    aioclient_mock.post(
        OAUTH2_TOKEN, json={"access_token": "forced-token", "expires_in": 1799}
    )
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]


async def test_rate_limit_backs_off(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """HTTP 429 marks entities unavailable and delays the next poll."""
    mock_api(aioclient_mock)
    await setup_integration(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data

    aioclient_mock.clear_requests()
    aioclient_mock.get(LOCATIONS_URL, status=HTTPStatus.TOO_MANY_REQUESTS)
    with pytest.raises(UpdateFailed) as exc_info:
        await coordinator._async_update_data()
    assert exc_info.value.retry_after == DEFAULT_RATE_LIMIT_BACKOFF_S
    assert "rate limit hit (HTTP 429)" in caplog.text

    await coordinator.async_refresh()
    assert coordinator.last_update_success is False
    assert _state(hass, "binary_sensor.basement_water_leak") == STATE_UNAVAILABLE


async def test_rate_limit_honors_retry_after(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A Retry-After header sets the backoff."""
    mock_api(aioclient_mock)
    await setup_integration(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data

    aioclient_mock.clear_requests()
    aioclient_mock.get(
        LOCATIONS_URL,
        status=HTTPStatus.TOO_MANY_REQUESTS,
        headers={"Retry-After": "120"},
    )
    with pytest.raises(UpdateFailed) as exc_info:
        await coordinator._async_update_data()
    assert exc_info.value.retry_after == 120


async def test_offline_device_unavailable(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """An offline detector's readings are unavailable; connectivity is off."""
    garage = load_fixture("detector_garage.json")
    garage.update(
        {
            "isDeviceOffline": True,
            "currentSensorReadings": {"temperature": 128.87, "humidity": 99.9},
        }
    )
    mock_api(
        aioclient_mock,
        details={
            BASEMENT_ID: load_fixture("detector_basement.json"),
            GARAGE_ID: garage,
        },
    )
    await setup_integration(hass, mock_config_entry)

    assert _state(hass, "binary_sensor.garage_water_leak") == STATE_UNAVAILABLE
    assert _state(hass, "sensor.garage_temperature") == STATE_UNAVAILABLE
    assert _state(hass, "binary_sensor.garage_connectivity") == STATE_OFF
    assert _state(hass, "binary_sensor.basement_water_leak") == STATE_OFF


async def test_detail_failure_falls_back_to_location_data(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """If one detail call fails, the copy from /v2/locations is used."""
    aioclient_mock.get(LOCATIONS_URL, json=load_fixture("locations.json"))
    aioclient_mock.get(
        detector_url(BASEMENT_ID), json=load_fixture("detector_basement.json")
    )
    aioclient_mock.get(detector_url(GARAGE_ID), status=HTTPStatus.BAD_GATEWAY)
    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    # locations.json has waterPresent false for the garage.
    assert _state(hass, "binary_sensor.garage_water_leak") == STATE_OFF
    assert _state(hass, "sensor.garage_temperature") == "3.0"


async def test_devices_added_and_removed(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """New detectors appear without a restart; gone ones are removed."""
    locations = load_fixture("locations.json")
    garage_entry = locations[0]["devices"].pop(2)
    mock_api(
        aioclient_mock,
        locations=locations,
        details={BASEMENT_ID: load_fixture("detector_basement.json")},
    )
    await setup_integration(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    assert hass.states.get("binary_sensor.garage_water_leak") is None

    # The garage detector is added to the account.
    locations[0]["devices"].append(garage_entry)
    aioclient_mock.clear_requests()
    mock_api(aioclient_mock, locations=locations)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, "binary_sensor.garage_water_leak") == STATE_ON

    # The basement detector leaves the account.
    locations[0]["devices"] = [
        d for d in locations[0]["devices"] if d["deviceID"] != BASEMENT_ID
    ]
    aioclient_mock.clear_requests()
    mock_api(
        aioclient_mock,
        locations=locations,
        details={GARAGE_ID: load_fixture("detector_garage.json")},
    )
    for _ in range(MISSING_POLLS_BEFORE_REMOVAL - 1):
        await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, "binary_sensor.basement_water_leak") == STATE_UNAVAILABLE
    assert device_registry.async_get_device_by_identifier(
        (DOMAIN, BASEMENT_ID), mock_config_entry.entry_id
    )

    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert (
        device_registry.async_get_device_by_identifier(
            (DOMAIN, BASEMENT_ID), mock_config_entry.entry_id
        )
        is None
    )
    assert hass.states.get("binary_sensor.basement_water_leak") is None

    # The basement detector rejoins and gets its entities back.
    aioclient_mock.clear_requests()
    mock_api(aioclient_mock)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, "binary_sensor.basement_water_leak") == STATE_OFF


@pytest.mark.usefixtures("api_responses")
async def test_diagnostics_redacts_secrets(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Diagnostics never include tokens or the MAC address."""
    await setup_integration(hass, mock_config_entry)
    diag = await get_diagnostics_for_config_entry(hass, hass_client, mock_config_entry)
    token = diag["entry"]["data"]["token"]
    assert token["access_token"] == "**REDACTED**"
    assert token["refresh_token"] == "**REDACTED**"
    assert diag["detectors"][BASEMENT_ID]["deviceMac"] == "**REDACTED**"
    assert diag["detectors"][BASEMENT_ID]["waterPresent"] is False
    text = str(diag)
    assert "mock-access-token" not in text
    assert "mock-refresh-token" not in text
    assert CLIENT_SECRET not in text


async def test_unload(
    hass: HomeAssistant,
    api_responses: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The entry unloads cleanly."""
    await setup_integration(hass, mock_config_entry)
    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


def _response(method: str, url: Any, status: int, body: Any) -> Any:
    """Build a mock response for side_effect handlers."""
    return AiohttpClientMockResponse(method, url, status=status, json=body)


async def test_serial_number_absent_without_mac(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """No MAC in the API response leaves the serial number unset."""
    basement = load_fixture("detector_basement.json")
    del basement["deviceMac"]
    mock_api(
        aioclient_mock,
        details={
            BASEMENT_ID: basement,
            GARAGE_ID: load_fixture("detector_garage.json"),
        },
    )
    await setup_integration(hass, mock_config_entry)
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, BASEMENT_ID), mock_config_entry.entry_id
    )
    assert device is not None
    assert device.serial_number is None
