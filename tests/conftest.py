"""Test fixtures: fake ESPHome transmitters for the Dog Collar Remote integration.

The real firmware is replaced by service handlers registered as
esphome.<node>_send / _release / _stop, which just record what they were
called with, so tests can check exactly what would go on the air, and
through which transmitter.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let HA load custom_components/dog_collar_remote in every test."""
    yield


def fake_firmware(hass: HomeAssistant, node: str) -> list[tuple[str, dict]]:
    """Register esphome.<node>_send / _release / _stop; record (action, data)."""
    calls: list[tuple[str, dict]] = []

    async def _handler(call: ServiceCall) -> None:
        calls.append((call.service.removeprefix(f"{node}_"), dict(call.data)))

    for action in ("send", "release", "stop", "transmit"):
        hass.services.async_register("esphome", f"{node}_{action}", _handler)
    return calls


def fake_esphome_entry(hass: HomeAssistant, title: str, device_name: str, mac: str) -> MockConfigEntry:
    """A loaded ESPHome config entry with the firmware's Heard + Radio sensors."""
    node = device_name.replace("-", "_")
    entry = MockConfigEntry(
        domain="esphome",
        title=title,
        data={"device_name": device_name, "host": "10.0.0.2", "port": 6053},
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    reg = er.async_get(hass)
    reg.async_get_or_create(
        "sensor", "esphome", f"{mac}-text_sensor-heard_packet",
        config_entry=entry, original_name="Heard packet",
        suggested_object_id=f"{node}_heard_packet",
    )
    hass.states.async_set(f"sensor.{node}_heard_packet", "unknown")      # online, nothing heard yet
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, connections={("mac", mac.lower())}, name=title
    )
    # Firmware 3.0+: the radio chip it was built for.
    reg.async_get_or_create(
        "sensor", "esphome", f"{mac}-text_sensor-radio",
        config_entry=entry, original_name="Radio",
        suggested_object_id=f"{node}_radio",
    )
    reg.async_get_or_create(
        "sensor", "esphome", f"{mac}-text_sensor-last_sent",
        config_entry=entry, original_name="Last sent",
        suggested_object_id=f"{node}_last_sent",
    )
    return entry


@pytest.fixture(autouse=True)
def _no_pair_wait():
    """Pairing waits a second for the firmware's answer; not in tests."""
    with patch("custom_components.dog_collar_remote.hub.PAIR_CHECK_SECONDS", 0):
        yield


@pytest.fixture
def fw_calls(hass: HomeAssistant) -> list[tuple[str, dict]]:
    """Fake firmware of the first transmitter (collar-transmitter)."""
    return fake_firmware(hass, "collar_transmitter")


@pytest.fixture
def fw_calls2(hass: HomeAssistant) -> list[tuple[str, dict]]:
    """Fake firmware of a second transmitter (collar-kitchen)."""
    return fake_firmware(hass, "collar_kitchen")


@pytest.fixture
def esphome_entry(hass: HomeAssistant):
    """The first transmitter's ESPHome entry."""
    entry = fake_esphome_entry(hass, "Collar Transmitter", "collar-transmitter", "AA:BB:CC:DD:EE:FF")
    yield entry
    # Mark it unloaded again so teardown doesn't try to unload the (not
    # installed) real ESPHome integration.
    entry.mock_state(hass, ConfigEntryState.NOT_LOADED)


@pytest.fixture
def esphome_entry2(hass: HomeAssistant):
    """A second transmitter's ESPHome entry."""
    entry = fake_esphome_entry(hass, "Collar Kitchen", "collar-kitchen", "11:22:33:44:55:66")
    yield entry
    entry.mock_state(hass, ConfigEntryState.NOT_LOADED)
