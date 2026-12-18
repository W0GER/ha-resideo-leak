"""Fixtures for Resideo Leak Detectors tests."""

from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.resideo_leak.const import API_BASE, DOMAIN
from homeassistant.components.application_credentials import (
    ClientCredential,
    async_import_client_credential,
)
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

CLIENT_ID = "test-consumer-key"
CLIENT_SECRET = "test-consumer-secret"
BASEMENT_ID = "aaaaaaaa-1111-2222-3333-444444444444"
GARAGE_ID = "bbbbbbbb-1111-2222-3333-444444444444"
LOCATION_ID = "123456"
FIXTURES = Path(__file__).parent / "fixtures"

LOCATIONS_URL = f"{API_BASE}/v2/locations"


def detector_url(device_id: str) -> str:
    """Return the detail URL for a detector."""
    return f"{API_BASE}/v2/devices/waterLeakDetectors/{device_id}"


def load_fixture(name: str) -> Any:
    """Load a JSON fixture."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable custom integrations in every test."""


@pytest.fixture
async def setup_credentials(hass: HomeAssistant) -> None:
    """Register application credentials for the integration."""
    assert await async_setup_component(hass, "application_credentials", {})
    await async_import_client_credential(
        hass, DOMAIN, ClientCredential(CLIENT_ID, CLIENT_SECRET), DOMAIN
    )


@pytest.fixture
def token_expires_at() -> float:
    """Return the expiry of the stored access token."""
    return time.time() + 3600


@pytest.fixture
def mock_config_entry(token_expires_at: float) -> MockConfigEntry:
    """Return a config entry with a stored OAuth2 token."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Resideo Leak Detectors",
        unique_id=DOMAIN,
        data={
            "auth_implementation": DOMAIN,
            "token": {
                "access_token": "mock-access-token",
                "refresh_token": "mock-refresh-token",
                "expires_at": token_expires_at,
                "token_type": "Bearer",
            },
        },
    )


def mock_api(
    aioclient_mock: AiohttpClientMocker,
    locations: Any | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Register API responses (defaults: two detectors from fixtures)."""
    aioclient_mock.get(
        LOCATIONS_URL,
        json=load_fixture("locations.json") if locations is None else locations,
    )
    if details is None:
        details = {
            BASEMENT_ID: load_fixture("detector_basement.json"),
            GARAGE_ID: load_fixture("detector_garage.json"),
        }
    for device_id, body in details.items():
        aioclient_mock.get(detector_url(device_id), json=body)


@pytest.fixture
def api_responses(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """Register the default API responses."""
    mock_api(aioclient_mock)
    return aioclient_mock


async def setup_integration(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add and set up the config entry."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
