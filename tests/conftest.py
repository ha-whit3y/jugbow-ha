"""Test fixtures: a fake ESPHome transmitter for the jugbow integration.

The real firmware is replaced by service handlers registered as
esphome.jugbow_transmitter_send / _release / _stop, which just record what
they were called with, so tests can check exactly what would go on the air.
"""

from __future__ import annotations

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let HA load custom_components/jugbow in every test."""
    yield


@pytest.fixture
def fw_calls(hass: HomeAssistant) -> list[tuple[str, dict]]:
    """Fake firmware: records (action, data) for every call."""
    calls: list[tuple[str, dict]] = []

    async def _handler(call: ServiceCall) -> None:
        calls.append((call.service.removeprefix("jugbow_transmitter_"), dict(call.data)))

    for action in ("send", "release", "stop"):
        hass.services.async_register("esphome", f"jugbow_transmitter_{action}", _handler)
    return calls


@pytest.fixture
def esphome_entry(hass: HomeAssistant):
    """A loaded ESPHome config entry for the transmitter, with a Heard sensor."""
    entry = MockConfigEntry(
        domain="esphome",
        title="Jugbow Transmitter",
        data={"device_name": "jugbow-transmitter", "host": "10.0.0.2", "port": 6053},
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    er.async_get(hass).async_get_or_create(
        "sensor",
        "esphome",
        "AA:BB:CC:DD:EE:FF-text_sensor-heard_packet",
        config_entry=entry,
        original_name="Heard packet",
        suggested_object_id="jugbow_transmitter_heard_packet",
    )
    yield entry
    # Mark it unloaded again so teardown doesn't try to unload the (not
    # installed) real ESPHome integration.
    entry.mock_state(hass, ConfigEntryState.NOT_LOADED)
