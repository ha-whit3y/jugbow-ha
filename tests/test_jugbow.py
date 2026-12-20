"""End-to-end tests of the jugbow integration against a real (test) HA core."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.jugbow.const import DOMAIN

COLLAR_DATA = {
    "remote_id": "1A2B3C4D",
    "channel": 1,
    "shock_enabled": False,
    "max_shock": 30,
    "max_hold": 8.0,
}


async def _setup_transmitter(hass: HomeAssistant, esphome_entry, collars: dict[str, dict]):
    """A jugbow transmitter entry with the given collars, set up."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Jugbow Transmitter",
        unique_id=esphome_entry.entry_id,
        data={"esphome_entry_id": esphome_entry.entry_id, "esphome_node": "jugbow_transmitter"},
        subentries_data=[
            {"data": data, "subentry_type": "collar", "title": name, "unique_id": f"{data['remote_id']}_{data['channel']}"}
            for name, data in collars.items()
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _collar_device(hass: HomeAssistant, name: str) -> dr.DeviceEntry:
    return next(d for d in dr.async_get(hass).devices.values() if d.name == name)


async def test_user_flow_creates_transmitter(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"esphome_entry_id": esphome_entry.entry_id}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"esphome_entry_id": esphome_entry.entry_id, "esphome_node": "jugbow_transmitter"}


async def test_add_collar_subentry_validates(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    entry = await _setup_transmitter(hass, esphome_entry, {})
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "collar"), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    bad = {"name": "Rex", "remote_id": "1A2B3C4", "channel": 1, "shock_enabled": False, "max_shock": 30, "max_hold": 8}
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], bad)
    assert result["errors"] == {"remote_id": "invalid_remote_id"}
    good = {**bad, "remote_id": "1a 2b 3c 4d"}
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], good)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    sub = next(iter(entry.subentries.values()))
    assert sub.title == "Rex" and sub.data["remote_id"] == "1A2B3C4D"
    # The reload after adding created the collar's entities.
    assert hass.states.get("number.rex_beep_level") is not None


async def test_press_limits_and_hold(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    await _setup_transmitter(hass, esphome_entry, {"Rex": COLLAR_DATA})
    dev = _collar_device(hass, "Rex")
    assert dev.model == "1A2B3C4D · channel 1"

    # Dial says beep 3 -> press sends beep 3, no hold.
    await hass.services.async_call("number", "set_value", {"entity_id": "number.rex_beep_level", "value": 3}, blocking=True)
    await hass.services.async_call(DOMAIN, "press", {"collar": dev.id, "mode": "beep"}, blocking=True)
    assert fw_calls[-1] == ("send", {"remote_id": "1A2B3C4D", "channel": 1, "mode": "beep", "level": 3, "hold_seconds": 0.0})

    # Held vibrate asking for 40 -> clamped to 16, repeats up to max_hold (8 s).
    await hass.services.async_call(DOMAIN, "press", {"collar": dev.id, "mode": "vibrate", "level": 40, "hold": True}, blocking=True)
    assert fw_calls[-1][1]["level"] == 16 and fw_calls[-1][1]["hold_seconds"] == 8.0

    # Shock is off for this collar -> refused, nothing sent.
    n = len(fw_calls)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "press", {"collar": dev.id, "mode": "shock"}, blocking=True)
    assert len(fw_calls) == n

    # Release and Stop reach the firmware.
    await hass.services.async_call(DOMAIN, "release", {"collar": dev.id}, blocking=True)
    await hass.services.async_call(DOMAIN, "stop", {"collar": dev.id}, blocking=True)
    assert fw_calls[-2][0] == "release"
    assert fw_calls[-1] == ("stop", {"remote_id": "1A2B3C4D", "channel": 1})

    # The card's data sensor.
    st = hass.states.get("sensor.rex_last_command")
    assert st.state == "Stop"
    assert st.attributes["jugbow_collar"] is True
    assert st.attributes["device_id"] == dev.id
    assert st.attributes["level_entities"]["beep"] == "number.rex_beep_level"
    assert st.attributes["levels"]["beep"] == 3


async def test_shock_cap(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    await _setup_transmitter(hass, esphome_entry, {"Rex": {**COLLAR_DATA, "shock_enabled": True, "max_shock": 25}})
    dev = _collar_device(hass, "Rex")
    # The shock dial tops out at the collar's cap.
    assert hass.states.get("number.rex_shock_level").attributes["max"] == 25
    await hass.services.async_call(DOMAIN, "press", {"collar": dev.id, "mode": "shock", "level": 99}, blocking=True)
    assert fw_calls[-1][1]["level"] == 25
    # The plain button sends once at the dial's level.
    await hass.services.async_call("button", "press", {"entity_id": "button.rex_shock"}, blocking=True)
    assert fw_calls[-1][1]["mode"] == "shock" and fw_calls[-1][1]["hold_seconds"] == 0.0


async def test_discovery_adds_collar(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    entry = await _setup_transmitter(hass, esphome_entry, {"Rex": COLLAR_DATA})
    heard = "sensor.jugbow_transmitter_heard_packet"

    # A known collar: nothing offered.
    hass.states.async_set(heard, "1A2B3C4D|1|beep|1|5")
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)

    # A new remote (pressed twice): offered once.
    hass.states.async_set(heard, "4C12A0E7|2|vibrate|3|9")
    hass.states.async_set(heard, "4C12A0E7|2|vibrate|3|10")
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert len(flows) == 1
    assert flows[0]["context"]["title_placeholders"]["name"] == "4C12A0E7 · channel 2"

    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {"name": "Bella", "shock_enabled": False, "max_shock": 20, "max_hold": 5}
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "collar_added"
    await hass.async_block_till_done()
    titles = sorted(s.title for s in entry.subentries.values())
    assert titles == ["Bella", "Rex"]
    assert hass.states.get("number.bella_vibrate_level") is not None


async def test_reconfigure_collar(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    entry = await _setup_transmitter(hass, esphome_entry, {"Rex": COLLAR_DATA})
    sid = next(iter(entry.subentries))
    result = await entry.start_subentry_reconfigure_flow(hass, sid)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Rex", "remote_id": "1A2B3C4D", "channel": 1, "shock_enabled": True, "max_shock": 45, "max_hold": 3},
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.subentries[sid].data["max_shock"] == 45
    assert hass.states.get("number.rex_shock_level").attributes["max"] == 45


async def test_learn_from_remote(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """'Auto-add from remote' waits for a press, then adds a collar sub-entry."""
    entry = await _setup_transmitter(hass, esphome_entry, {"Rex": COLLAR_DATA})
    heard = "sensor.jugbow_transmitter_heard_packet"

    # Open the dialog: it shows the "listening" spinner.
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "learn"), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    assert result["progress_action"] == "listen"

    # A remote that is ALREADY a collar: the dialog says so, nothing added,
    # and no Discovered card appears either.
    hass.states.async_set(heard, "1A2B3C4D|1|beep|1|5")
    await hass.async_block_till_done()
    # (HA moves the flow on by itself once the listen task finishes.)
    result = await hass.config_entries.subentries.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_learned"

    # Again, with a new remote: name + limits form, then a collar sub-entry.
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "learn"), context={"source": SOURCE_USER}
    )
    hass.states.async_set(heard, "4C12A0E7|2|vibrate|3|9")
    await hass.async_block_till_done()
    result = await hass.config_entries.subentries.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "found"
    assert result["description_placeholders"] == {"remote_id": "4C12A0E7", "channel": "2"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Bella", "shock_enabled": False, "max_shock": 20, "max_hold": 5},
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "collar_added"
    await hass.async_block_till_done()

    entry = hass.config_entries.async_get_entry(entry.entry_id)
    bella = next(s for s in entry.subentries.values() if s.title == "Bella")
    assert bella.subentry_type == "collar"
    assert dict(bella.data) == {
        "remote_id": "4C12A0E7", "channel": 2, "shock_enabled": False, "max_shock": 20, "max_hold": 5.0,
    }
    # The press went to the dialog, not to a Discovered card.
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert hass.states.get("number.bella_beep_level") is not None


async def test_learn_times_out(hass: HomeAssistant, esphome_entry, fw_calls, monkeypatch) -> None:
    """Nothing pressed: 'Nothing heard', and Submit listens again."""
    monkeypatch.setattr("custom_components.jugbow.config_flow.LEARN_TIMEOUT", 0.05)
    entry = await _setup_transmitter(hass, esphome_entry, {})
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "learn"), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    await hass.async_block_till_done()
    result = await hass.config_entries.subentries.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "nothing_heard"
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.SHOW_PROGRESS
