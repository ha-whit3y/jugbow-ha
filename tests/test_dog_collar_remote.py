"""End-to-end tests of the Dog Collar Remote integration against a real (test) HA core."""

from __future__ import annotations

from pathlib import Path

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.dog_collar_remote import async_remove_config_entry_device
from custom_components.dog_collar_remote.const import DOMAIN
from custom_components.dog_collar_remote.models import MODELS, RemoteModel

COLLAR_DATA = {
    "remote_id": "1A2B3C4D",
    "channel": 1,
    "shock_enabled": False,
    "max_shock": 30,
    "max_hold": 8.0,
}


def _tx_data(es_entry) -> dict:
    return {
        "name": es_entry.title,
        "esphome_entry_id": es_entry.entry_id,
        "esphome_node": es_entry.data["device_name"].replace("-", "_"),
    }


async def _setup(hass: HomeAssistant, txs, collars: dict[str, dict], model: str = "dt612"):
    """Both groups, set up. `collars` have their remote's ID in them, for convenience.

    Item IDs: "tx-<node>", "remote-<remote ID>", "collar-<name>".
    """
    tx = MockConfigEntry(
        domain=DOMAIN, title="Physical transmitters", unique_id="physical", version=2,
        data={"group": "physical", "transmitters": {f"tx-{d['esphome_node']}": d for d in map(_tx_data, txs)}},
    )
    virtual = MockConfigEntry(
        domain=DOMAIN, title="Virtual transmitters", unique_id="virtual", version=2,
        data={
            "group": "virtual",
            "remotes": {
                f"remote-{rid}": {"name": f"Remote {rid}", "model": model, "remote_id": rid}
                for rid in dict.fromkeys(d["remote_id"] for d in collars.values())
            },
            "collars": {
                f"collar-{name}": {
                    "name": name, "remote": f"remote-{d['remote_id']}",
                    **{k: v for k, v in d.items() if k != "remote_id"},
                }
                for name, d in collars.items()
            },
        },
    )
    tx.add_to_hass(hass)
    virtual.add_to_hass(hass)
    assert await hass.config_entries.async_setup(tx.entry_id)       # (sets up both)
    await hass.async_block_till_done()
    return virtual


def _group(hass: HomeAssistant, group: str):
    return next(e for e in hass.config_entries.async_entries(DOMAIN) if e.data.get("group") == group)


def _device(hass: HomeAssistant, name: str):
    """A device of this integration (child devices too), by name."""
    reg = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        for d in [
            *dr.async_entries_for_config_entry(reg, entry.entry_id),
            *dr.async_child_entries_for_config_entry(reg, entry.entry_id),
        ]:
            if name in (d.name, d.name_by_user):
                return d
    raise AssertionError(f"no device {name}")


async def _menu(hass: HomeAssistant, choice: str):
    """"Add", then pick from its menu."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": choice})


async def _call(hass: HomeAssistant, domain: str, service: str, **data) -> None:
    await hass.services.async_call(domain, service, data, blocking=True)


async def test_first_transmitter(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """Nothing set up yet: "Add" goes straight to the first physical transmitter."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "transmitter"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"esphome_entry_id": esphome_entry.entry_id}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Physical transmitters"
    await hass.async_block_till_done()
    (tx,) = result["result"].data["transmitters"].values()
    assert tx == _tx_data(esphome_entry)
    # Its Status sensor: what the card builds the transmitter dropdown from.
    device = _device(hass, "Collar Transmitter")
    attrs = hass.states.get("sensor.collar_transmitter_status").attributes
    assert attrs["collar_transmitter"] is True and attrs["device_id"] == device.id
    # It opens the same ESP32 in the ESPHome integration.
    (es_device,) = dr.async_entries_for_config_entry(dr.async_get(hass), esphome_entry.entry_id)
    assert device.via_device_id == attrs["esphome_device_id"] == es_device.id
    assert device.configuration_url == f"homeassistant://config/devices/device/{es_device.id}"


async def test_add_second_transmitter(hass: HomeAssistant, esphome_entry, esphome_entry2, fw_calls, fw_calls2) -> None:
    await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA})
    result = await _menu(hass, "transmitter")
    # Only the ESPHome device that isn't a transmitter yet is offered.
    options = result["data_schema"].schema["esphome_entry_id"].config["options"]
    assert [o["value"] for o in options] == [esphome_entry2.entry_id]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"esphome_entry_id": esphome_entry2.entry_id}
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "added"
    await hass.async_block_till_done()
    assert hass.states.get("sensor.collar_kitchen_status") is not None
    assert len(hass.config_entries.async_entries(DOMAIN)) == 2            # no third group
    # No third device left to add.
    assert (await _menu(hass, "transmitter"))["reason"] == "no_more_esphome"


async def test_migrate_from_3_0(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """One entry with sub-entries -> two groups. Devices and entities keep their IDs."""
    def sub(kind, title, data):
        return {"subentry_type": kind, "title": title, "unique_id": title, "data": data}

    limits = {"shock_enabled": True, "max_shock": 42, "max_hold": 4.0}
    old = MockConfigEntry(
        domain=DOMAIN, title="Dog Collar Remote", unique_id=DOMAIN, version=1, data={},
        subentries_data=[
            sub("transmitter", "Collar Transmitter", {k: v for k, v in _tx_data(esphome_entry).items() if k != "name"}),
            sub("remote", "Jugbow DT-612", {"key": "k1", "model": "dt612", "remote_id": "1A2B3C4D"}),
            sub("collar", "Rex", {"remote": "k1", "channel": 1, **limits}),
            sub("collar", "Bella", {"remote": "k1", "channel": 2, **limits}),
            sub("collar", "Lost", {"remote": "gone", "channel": 1, **limits}),
        ],
    )
    old.add_to_hass(hass)
    sid = {s.title: s.subentry_id for s in old.subentries.values()}
    dev_reg, ent_reg = dr.async_get(hass), er.async_get(hass)
    ids, ents = {}, {}
    for name, platform, role, oid in (
        ("Collar Transmitter", "sensor", "status", "tx_renamed"),
        ("Jugbow DT-612", None, None, None),
        ("Rex", "number", "beep_level", "my_rex_beep"),
        ("Bella", "button", "stop", "bella_stop"),
        ("Lost", "button", "stop", "lost_stop"),
    ):
        device = dev_reg.async_get_or_create(
            config_entry_id=old.entry_id, config_subentry_id=sid[name],
            identifiers={(DOMAIN, sid[name])}, name=name, model="x",
        )
        ids[name] = device.id
        if platform:
            ents[name] = ent_reg.async_get_or_create(
                platform, DOMAIN, f"{sid[name]}_{role}", config_entry=old, config_subentry_id=sid[name],
                device_id=device.id, suggested_object_id=oid, has_entity_name=True,
            ).id
    dev_reg.async_update_device(ids["Bella"], name_by_user="Belle")
    dev_reg._live_device_ids.clear()             # as after the restart an update needs

    assert await hass.config_entries.async_setup(old.entry_id)
    await hass.async_block_till_done()

    physical, virtual = _group(hass, "physical"), _group(hass, "virtual")
    assert virtual is old and not old.subentries and "pending_transmitters" not in old.data
    assert (physical.title, virtual.title) == ("Physical transmitters", "Virtual transmitters")
    for name in ("Collar Transmitter", "Jugbow DT-612", "Rex"):
        assert _device(hass, name).id == ids[name]
    assert _device(hass, "Belle").id == ids["Bella"]
    assert _device(hass, "Collar Transmitter").config_entry_id == physical.entry_id
    for name in ("Rex", "Belle"):
        assert _device(hass, name).parent_device_id == ids["Jugbow DT-612"]
    # The same entities, not new ones.
    assert ent_reg.async_get("sensor.tx_renamed").id == ents["Collar Transmitter"]
    assert ent_reg.async_get("number.my_rex_beep").id == ents["Rex"]
    assert ent_reg.async_get("number.my_rex_beep").device_id == ids["Rex"]
    assert hass.states.get("sensor.tx_renamed").state == "offline"
    assert ent_reg.async_get("button.bella_stop").id == ents["Bella"]
    assert hass.states.get("sensor.belle_last_command").attributes["collar_name"] == "Belle"
    # Nothing left over from the collar that had no remote.
    assert dev_reg.async_get(ids["Lost"]) is None and ent_reg.async_get("button.lost_stop") is None
    # Limits are still enforced.
    await _call(hass, DOMAIN, "press", collar=ids["Rex"], mode="shock", level=99, hold=True)
    assert fw_calls[-1][1]["level"] == 42 and fw_calls[-1][1]["hold_seconds"] == 4.0
    # And it survives a restart.
    for entry in (physical, virtual):
        assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _device(hass, "Rex").id == ids["Rex"] and len(hass.config_entries.async_entries(DOMAIN)) == 2


async def test_any_transmitter_any_collar(hass: HomeAssistant, esphome_entry, esphome_entry2, fw_calls, fw_calls2) -> None:
    """Press through the chosen transmitter; release follows it; stop quiets all."""
    await _setup(hass, [esphome_entry, esphome_entry2], {"Rex": COLLAR_DATA})
    rex = _device(hass, "Rex")
    kitchen = _device(hass, "Collar Kitchen")
    first = _device(hass, "Collar Transmitter")

    # No transmitter given: the first by name ("Collar Kitchen" < "Collar Transmitter").
    await hass.services.async_call(DOMAIN, "press", {"collar": rex.id, "mode": "beep"}, blocking=True)
    assert fw_calls2[-1][0] == "send" and not fw_calls

    # Through a chosen transmitter, held.
    await hass.services.async_call(
        DOMAIN, "press", {"collar": rex.id, "mode": "vibrate", "hold": True, "transmitter": first.id}, blocking=True
    )
    assert fw_calls[-1][0] == "send" and fw_calls[-1][1]["hold_seconds"] == 8.0
    # Switching transmitter released the old one first.
    assert fw_calls2[-1][0] == "release"
    assert hass.states.get("sensor.rex_last_command").attributes["last_transmitter"] == "Collar Transmitter"

    # Release without a transmitter goes to the one that is repeating.
    n1, n2 = len(fw_calls), len(fw_calls2)
    await hass.services.async_call(DOMAIN, "release", {"collar": rex.id}, blocking=True)
    assert fw_calls[n1:] == [("release", {})] and len(fw_calls2) == n2

    # Stop through Kitchen: Beep-1 stop there, release on the other.
    await hass.services.async_call(DOMAIN, "stop", {"collar": rex.id, "transmitter": kitchen.id}, blocking=True)
    assert fw_calls2[-1] == ("stop", {"remote_id": "1A2B3C4D", "channel": 1})
    assert fw_calls[-1] == ("release", {})

    # A collar's device ID is not a transmitter.
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "press", {"collar": rex.id, "mode": "beep", "transmitter": rex.id}, blocking=True
        )


async def test_heard_by_either_transmitter(hass: HomeAssistant, esphome_entry, esphome_entry2, fw_calls, fw_calls2) -> None:
    """Discovery works from every transmitter; the same press twice is offered once."""
    await _setup(hass, [esphome_entry, esphome_entry2], {})
    hass.states.async_set("sensor.collar_kitchen_heard_packet", "4C12A0E7|2|beep|1|1")
    hass.states.async_set("sensor.collar_transmitter_heard_packet", "4C12A0E7|2|beep|1|1")
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert len(flows) == 1


@pytest.mark.parametrize("old_version", [1, 2])
async def test_move_over_from_jugbow(hass: HomeAssistant, esphome_entry, fw_calls, old_version) -> None:
    """Adding 3.0 offers to take over an old `jugbow` setup, limits and all.

    version 1 = 2.0-2.2 (the entry is the transmitter), 2 = 2.3 (sub-entries).
    """
    data = {**COLLAR_DATA, "shock_enabled": True, "max_shock": 42}
    collar = {"data": data, "subentry_type": "collar", "title": "Rex", "unique_id": "1A2B3C4D_1"}
    tx = {
        "data": {k: v for k, v in _tx_data(esphome_entry).items() if k != "name"},
        "subentry_type": "transmitter", "title": esphome_entry.title, "unique_id": "x",
    }
    old = MockConfigEntry(
        domain="jugbow",
        title=esphome_entry.title,
        version=old_version,
        data=tx["data"] if old_version == 1 else {},
        subentries_data=[collar] if old_version == 1 else [tx, collar],
    )
    old.add_to_hass(hass)
    # An entity of the old integration that holds the entity ID.
    er.async_get(hass).async_get_or_create(
        "number", "jugbow", "old_beep_level", config_entry=old, suggested_object_id="rex_beep_level"
    )

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "move_over"
    assert result["description_placeholders"] == {
        "transmitters": esphome_entry.title, "remotes": "DT-61(2/3)", "collars": "Rex"
    }
    assert hass.config_entries.async_entries("jugbow")            # nothing happens before "Submit"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    assert not hass.config_entries.async_entries("jugbow")
    virtual = result["result"]
    ((rid, remote),) = virtual.data["remotes"].items()           # the old remote ID, now here
    assert remote == {"name": "DT-61(2/3)", "model": "dt612", "remote_id": "1A2B3C4D"}
    limits = {k: v for k, v in data.items() if k != "remote_id"}
    (rex,) = virtual.data["collars"].values()
    assert rex == {"name": "Rex", "remote": rid, **limits}
    (moved,) = _group(hass, "physical").data["transmitters"].values()
    assert moved == _tx_data(esphome_entry)
    assert hass.states.get("number.rex_beep_level") is not None   # same entity ID as before
    rex = _device(hass, "Rex")
    await hass.services.async_call(DOMAIN, "press", {"collar": rex.id, "mode": "shock", "level": 99}, blocking=True)
    assert fw_calls[-1][1]["level"] == 42                         # and still enforced
    assert fw_calls[-1][1]["remote_id"] == "1A2B3C4D"


async def test_add_remote_then_collar_by_hand(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    await _setup(hass, [esphome_entry], {})
    await hass.config_entries.async_remove(_group(hass, "virtual").entry_id)     # as after a fresh start
    configure = hass.config_entries.flow.async_configure
    result = await _menu(hass, "remote")
    result = await configure(result["flow_id"], {"model": "smartpet_ot9", "remote_id": "1A2B3C4"})
    assert result["errors"] == {"remote_id": "invalid_remote_id"}
    result = await configure(result["flow_id"], {"model": "smartpet_ot9", "remote_id": "1a 2b 3c 4d 5e"})
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["title"] == "Virtual transmitters"
    await hass.async_block_till_done()
    ((rid, remote),) = _group(hass, "virtual").data["remotes"].items()
    assert remote["name"] == "BLACKDOG OT9" and remote["remote_id"] == "1A2B3C4D5E"
    # The same remote again is refused.
    result = await _menu(hass, "remote")
    result = await configure(result["flow_id"], {"model": "smartpet_ot9", "remote_id": "1A2B3C4D5E"})
    assert result["errors"] == {"base": "remote_in_use"}

    collar = {"name": "Rex", "remote": rid, "channel": 1,
              "shock_enabled": False, "max_shock": 30, "max_hold": 8}
    result = await _menu(hass, "collar")
    result = await configure(result["flow_id"], collar)
    assert result["step_id"] == "collar_added"                  # program one now?
    result = await configure(result["flow_id"], {"next_step_id": "collar_done"})
    assert result["reason"] == "added" and result["description_placeholders"]["name"] == "Rex"
    await hass.async_block_till_done()
    assert hass.states.get("number.rex_beep_level") is not None
    # Its channel is taken now.
    result = await _menu(hass, "collar")
    result = await configure(result["flow_id"], {**collar, "name": "Bella"})
    assert result["errors"] == {"base": "collar_in_use"}


async def test_devices_and_groups(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """Collars are children of their virtual transmitter, and nothing is listed twice."""
    virtual = await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA, "Bella": {**COLLAR_DATA, "channel": 2}})
    remote = _device(hass, "Remote 1A2B3C4D")
    assert (remote.manufacturer, remote.model, remote.serial_number) == (
        "Jugbow / HapTop", "DT-61(2/3)", "1A2B3C4D"
    )
    for name in ("Rex", "Bella"):
        assert _device(hass, name).parent_device_id == remote.id
    assert dr.async_entries_for_config_entry(dr.async_get(hass), virtual.entry_id) == [remote]
    for entry in hass.config_entries.async_entries(DOMAIN):
        assert not entry.subentries and not entry.supported_subentry_types


async def test_settings_on_the_collar(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """All of a collar's settings are entities of its own device, and are stored."""
    virtual = await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA, "Bella": {**COLLAR_DATA, "channel": 2}})
    rex = _device(hass, "Rex")
    stored = lambda: virtual.data["collars"]["collar-Rex"]
    attrs = lambda: hass.states.get("sensor.rex_last_command").attributes
    assert attrs()["setting_entities"] == {
        "shock_enabled": "switch.rex_allow_shock", "max_shock": "number.rex_max_shock",
        "max_hold": "number.rex_longest_hold", "channel": "select.rex_channel",
    }
    assert attrs()["remote_device_id"] == rex.parent_device_id

    await _call(hass, "switch", "turn_on", entity_id="switch.rex_allow_shock")
    await _call(hass, "number", "set_value", entity_id="number.rex_shock_level", value=30)
    # A lower limit pulls the dial down with it, and ends a shock being held.
    await _call(hass, DOMAIN, "press", collar=rex.id, mode="shock", hold=True)
    assert fw_calls[-1][1]["level"] == 30
    await _call(hass, "number", "set_value", entity_id="number.rex_max_shock", value=12)
    assert fw_calls[-1][0] == "release"
    dial = hass.states.get("number.rex_shock_level")
    assert (dial.state, dial.attributes["max"]) == ("12", 12)
    await _call(hass, DOMAIN, "press", collar=rex.id, mode="shock", level=99, hold=True)
    assert fw_calls[-1][1]["level"] == 12
    # So does turning shock off; after that it's refused.
    await _call(hass, "switch", "turn_off", entity_id="switch.rex_allow_shock")
    assert fw_calls[-1][0] == "release"
    with pytest.raises(ServiceValidationError):
        await _call(hass, DOMAIN, "press", collar=rex.id, mode="shock")
    await _call(hass, "number", "set_value", entity_id="number.rex_longest_hold", value=2.5)
    await _call(hass, DOMAIN, "press", collar=rex.id, mode="beep", hold=True)
    assert fw_calls[-1][1]["hold_seconds"] == 2.5
    # The channel: not one that another collar has.
    with pytest.raises(ServiceValidationError, match="Bella"):
        await _call(hass, "select", "select_option", entity_id="select.rex_channel", option="2")
    await _call(hass, "select", "select_option", entity_id="select.rex_channel", option="3")
    await _call(hass, DOMAIN, "press", collar=rex.id, mode="beep")
    assert fw_calls[-1][1]["channel"] == 3
    assert stored() == {"name": "Rex", "remote": "remote-1A2B3C4D", "channel": 3,
                        "shock_enabled": False, "max_shock": 12, "max_hold": 2.5}


async def test_edit_remote_id_keeps_collars(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    virtual = await _setup(
        hass, [esphome_entry], {"Rex": COLLAR_DATA, "Bella": {**COLLAR_DATA, "remote_id": "4C12A0E7"}}
    )
    (text,) = [e.entity_id for e in er.async_entries_for_device(er.async_get(hass), _device(hass, "Remote 1A2B3C4D").id)]
    for bad in ("123", "4c12a0e7"):                       # wrong length; Bella's remote
        with pytest.raises(ServiceValidationError):
            await _call(hass, "text", "set_value", entity_id=text, value=bad)
    await _call(hass, "text", "set_value", entity_id=text, value="aa bb cc 01")
    assert hass.states.get(text).state == "AABBCC01"
    assert _device(hass, "Remote 1A2B3C4D").serial_number == "AABBCC01"
    assert virtual.data["remotes"]["remote-1A2B3C4D"]["remote_id"] == "AABBCC01"
    await _call(hass, DOMAIN, "press", collar=_device(hass, "Rex").id, mode="beep")
    assert fw_calls[-1][1]["remote_id"] == "AABBCC01"


async def test_rename_and_delete(hass: HomeAssistant, esphome_entry, esphome_entry2, fw_calls, fw_calls2) -> None:
    virtual = await _setup(hass, [esphome_entry, esphome_entry2], {"Rex": COLLAR_DATA})
    reg = dr.async_get(hass)
    rex, remote = _device(hass, "Rex"), _device(hass, "Remote 1A2B3C4D")
    # Renaming a device (the pencil) renames it on the card too.
    reg.async_update_child_device(rex.id, name_by_user="Max")
    reg.async_update_device(remote.id, name_by_user="Blue remote")
    await hass.async_block_till_done()
    attrs = hass.states.get("sensor.rex_last_command").attributes
    assert (attrs["collar_name"], attrs["remote_name"]) == ("Max", "Blue remote")
    assert virtual.data["collars"]["collar-Rex"]["name"] == "Max"

    # A remote with collars can't be deleted; a collar can, and is released first.
    with pytest.raises(HomeAssistantError, match="Max"):
        await async_remove_config_entry_device(hass, virtual, remote)
    await _call(hass, DOMAIN, "press", collar=rex.id, mode="beep", hold=True)
    assert await async_remove_config_entry_device(hass, virtual, rex)
    reg.async_remove_device(rex.id)
    await hass.async_block_till_done()
    assert [*fw_calls, *fw_calls2][-1][0] == "release"
    assert virtual.data["collars"] == {} and hass.states.get("sensor.rex_last_command") is None
    assert await async_remove_config_entry_device(hass, virtual, remote)
    assert virtual.data["remotes"] == {}
    physical = _group(hass, "physical")
    kitchen = _device(hass, "Collar Kitchen")
    assert await async_remove_config_entry_device(hass, physical, kitchen)
    assert list(physical.data["transmitters"]) == ["tx-collar_transmitter"]
    assert kitchen.id not in [t.device_id for t in physical.runtime_data.transmitters.values()]


async def test_reload_ends_a_hold(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    virtual = await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA})
    await _call(hass, DOMAIN, "press", collar=_device(hass, "Rex").id, mode="vibrate", hold=True)
    await hass.config_entries.async_reload(virtual.entry_id)
    assert fw_calls[-1][0] == "release"


async def test_stop_releases_others_even_if_it_fails(hass: HomeAssistant, esphome_entry, esphome_entry2, fw_calls, fw_calls2) -> None:
    await _setup(hass, [esphome_entry, esphome_entry2], {"Rex": COLLAR_DATA})
    rex = _device(hass, "Rex").id
    await _call(hass, DOMAIN, "press", collar=rex, mode="beep", hold=True)       # through Kitchen
    hass.services.async_remove("esphome", "collar_transmitter_stop")
    # ...and then sends the stop itself.
    await _call(hass, DOMAIN, "stop", collar=rex, transmitter=_device(hass, "Collar Transmitter").id)
    assert [c[0] for c in fw_calls2[-2:]] == ["release", "stop"]
    assert hass.states.get("sensor.rex_last_command").attributes["last_transmitter"] == "Collar Kitchen"


async def test_failed_send_is_shown(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """The radio couldn't send: say so, every time."""
    await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA})
    last = lambda: hass.states.get("sensor.rex_last_command").state
    for _ in range(2):                                     # the same failure twice
        await _call(hass, DOMAIN, "press", collar=_device(hass, "Rex").id, mode="beep")
        assert last() == "Beep 1"
        hass.states.async_set("sensor.collar_transmitter_last_sent", "TX FAILED (x)")
        await hass.async_block_till_done()
        assert last() == "NOT SENT: TX FAILED (x)"
    hass.services.async_remove("esphome", "collar_transmitter_send")      # offline
    with pytest.raises(HomeAssistantError):
        await _call(hass, DOMAIN, "press", collar=_device(hass, "Rex").id, mode="vibrate")
    assert last().startswith("NOT SENT")                   # not "Vibrate 1"


async def test_reconnect_is_not_a_press(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """ESPHome repeats the last "Heard packet" when it comes back online."""
    await _setup(hass, [esphome_entry], {})
    heard = "sensor.collar_transmitter_heard_packet"
    hass.states.async_set(heard, "unavailable")
    hass.states.async_set(heard, "4C12A0E7|2|beep|1|1")
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_esphome_device_renamed(hass: HomeAssistant, esphome_entry, fw_calls, fw_calls2) -> None:
    """Renaming the ESPHome device changes its action names; we follow."""
    await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA})
    hass.config_entries.async_update_entry(
        esphome_entry, data={**esphome_entry.data, "device_name": "collar-kitchen"}
    )
    await _call(hass, DOMAIN, "press", collar=_device(hass, "Rex").id, mode="beep")
    assert fw_calls2 and not fw_calls


async def test_model_without_shock(hass: HomeAssistant, esphome_entry, fw_calls, monkeypatch) -> None:
    """A collar only gets what its model can do."""
    beeper = RemoteModel("dt612", "Beeper", ("Test",), 2, {"beep": 4, "vibrate": 10})
    monkeypatch.setitem(MODELS, "dt612", beeper)
    await _setup(hass, [esphome_entry], {"Rex": {**COLLAR_DATA, "shock_enabled": True}})
    assert hass.states.get("number.rex_beep_level").attributes["max"] == 4
    assert hass.states.get("number.rex_shock_level") is None
    assert hass.states.get("button.rex_shock") is None
    attrs = hass.states.get("sensor.rex_last_command").attributes
    assert attrs["modes"] == ["beep", "vibrate"] and attrs["shock_enabled"] is False
    rex = _device(hass, "Rex")
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "press", {"collar": rex.id, "mode": "shock"}, blocking=True)
    assert not fw_calls


SLOPE = {"remote_id": "1A2B", "channel": 2, "shock_enabled": True, "max_shock": 25, "max_hold": 5.0}


async def _setup_slopehill(hass: HomeAssistant, esphome_entry):
    """A SLOPEHILL 880 collar (other protocol, 4-digit ID, light)."""
    return await _setup(hass, [esphome_entry], {"Rex": SLOPE}, model="caixianlin880")


async def test_slopehill_commands(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """Goes out through `transmit`, with its own levels, and with this collar's limits."""
    await _setup_slopehill(hass, esphome_entry)
    rex = _device(hass, "Rex")
    attrs = hass.states.get("sensor.rex_last_command").attributes
    assert attrs["modes"] == ["beep", "vibrate", "light", "shock"]
    assert attrs["level_max"] == {"vibrate": 99, "shock": 25}        # beep and light have no level
    assert hass.states.get("number.rex_beep_level") is None
    press = lambda **kw: hass.services.async_call(DOMAIN, "press", {"collar": rex.id, **kw}, blocking=True)
    base = {"protocol": "caixianlin", "remote_id": "1A2B", "channel": 2}
    await press(mode="beep")
    assert fw_calls[-1] == ("transmit", {**base, "mode": "beep", "level": 0, "hold_seconds": 0.0})
    await press(mode="shock", level=99, hold=True)
    assert fw_calls[-1] == ("transmit", {**base, "mode": "shock", "level": 25, "hold_seconds": 5.0})
    await press(mode="light")
    assert fw_calls[-1][1]["mode"] == "light"
    assert hass.states.get("sensor.rex_last_command").state == "Light"
    await hass.services.async_call(DOMAIN, "stop", {"collar": rex.id}, blocking=True)
    assert fw_calls[-1] == ("transmit", {**base, "mode": "stop", "level": 0, "hold_seconds": 0.0})
    assert not [c for c in fw_calls if c[0] in ("send", "stop")]


async def test_blackdog(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """Heard, added, and sent to in its own protocol; beep has levels, light doesn't."""
    await _setup(hass, [esphome_entry], {})
    hass.states.async_set("sensor.collar_transmitter_heard_packet", "1A2B3C4D5E|2|shock|7|1|smartpet")
    await hass.async_block_till_done()
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["context"]["title_placeholders"]["name"] == "BLACKDOG OT9 · channel 2 (remote 1A2B3C4D5E)"
    await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"name": "Rex", "shock_enabled": True, "max_shock": 20, "max_hold": 5}
    )
    await hass.async_block_till_done()
    attrs = hass.states.get("sensor.rex_last_command").attributes
    assert attrs["modes"] == ["beep", "vibrate", "light", "shock"]
    assert attrs["level_max"] == {"beep": 8, "vibrate": 16, "shock": 20}
    assert hass.states.get("button.rex_pair_collar") is not None
    rex = _device(hass, "Rex")
    await hass.services.async_call(DOMAIN, "press", {"collar": rex.id, "mode": "shock", "level": 99}, blocking=True)
    assert fw_calls[-1] == ("transmit", {"protocol": "smartpet", "remote_id": "1A2B3C4D5E", "channel": 2,
                                         "mode": "shock", "level": 20, "hold_seconds": 0.0})


async def test_pair_button(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """Pairing sends Vibrate, at its own level, whatever the dials and limits say."""
    await _setup_slopehill(hass, esphome_entry)
    await _call(hass, "button", "press", entity_id="button.rex_pair_collar")
    sent = ("transmit", {"protocol": "caixianlin", "remote_id": "1A2B", "channel": 2,
                         "mode": "vibrate", "level": 50, "hold_seconds": 3.0})
    assert fw_calls == [sent]
    await _call(hass, DOMAIN, "pair", collar=_device(hass, "Rex").id)          # the card's way
    assert fw_calls == [sent, sent]
    attrs = hass.states.get("sensor.rex_last_command").attributes
    assert len(attrs["pair_steps"]) == 2 and attrs["pair_tip"]


async def test_old_firmware_says_so(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    hass.services.async_remove("esphome", "collar_transmitter_transmit")
    await _setup_slopehill(hass, esphome_entry)
    with pytest.raises(HomeAssistantError, match="newer firmware"):
        await hass.services.async_call(
            DOMAIN, "press", {"collar": _device(hass, "Rex").id, "mode": "beep"}, blocking=True
        )


async def test_new_remote_without_id(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """Empty ID: a new one is made up, where the collars can be paired to it."""
    await _setup(hass, [esphome_entry], {})
    configure = hass.config_entries.flow.async_configure
    result = await _menu(hass, "remote")
    result = await configure(result["flow_id"], {"model": "dt612", "remote_id": "00000000"})
    assert result["errors"] == {"remote_id": "invalid_remote_id"}
    result = await configure(result["flow_id"], {"model": "caixianlin880", "remote_id": "1A2B3C4D"})
    assert result["errors"] == {"remote_id": "invalid_remote_id"}
    result = await configure(result["flow_id"], {"model": "caixianlin880"})
    assert result["reason"] == "added"
    (remote,) = _group(hass, "virtual").data["remotes"].values()
    assert remote["name"] == "SLOPEHILL 880"
    assert len(remote["remote_id"]) == 4 and int(remote["remote_id"], 16) > 0


async def test_press_any_remote_to_identify(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """The system tells from the signal which kind of remote was pressed."""
    await _setup(hass, [esphome_entry], {})
    heard = "sensor.collar_transmitter_heard_packet"
    hass.states.async_set(heard, "1A2B|3|light|7|1|somethingelse")          # unknown kind
    hass.states.async_set(heard, "1A2B3C4D|1|beep|0|2|caixianlin")          # wrong length
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)

    hass.states.async_set(heard, "1A2B|3|vibrate|50|3|caixianlin")
    await hass.async_block_till_done()
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["context"]["title_placeholders"]["name"] == "SLOPEHILL 880 · channel 3 (remote 1A2B)"
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"name": "Bella", "shock_enabled": False, "max_shock": 20, "max_hold": 5}
    )
    assert result["reason"] == "added"
    await hass.async_block_till_done()
    (remote,) = _group(hass, "virtual").data["remotes"].values()
    assert remote["model"] == "caixianlin880" and remote["remote_id"] == "1A2B"
    assert hass.states.get("button.bella_light") is not None
    # Known now: pressing it again offers nothing.
    hass.states.async_set(heard, "1A2B|3|beep|0|4|caixianlin")
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_press_limits_and_hold(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA})
    dev = _device(hass, "Rex")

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
    assert st.attributes["dog_collar"] is True
    assert st.attributes["device_id"] == dev.id
    assert st.attributes["level_entities"]["beep"] == "number.rex_beep_level"
    assert st.attributes["levels"]["beep"] == 3


async def test_shock_cap(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    await _setup(hass, [esphome_entry], {"Rex": {**COLLAR_DATA, "shock_enabled": True, "max_shock": 25}})
    dev = _device(hass, "Rex")
    # The shock dial tops out at the collar's cap.
    assert hass.states.get("number.rex_shock_level").attributes["max"] == 25
    await hass.services.async_call(DOMAIN, "press", {"collar": dev.id, "mode": "shock", "level": 99}, blocking=True)
    assert fw_calls[-1][1]["level"] == 25
    # The plain button sends once at the dial's level.
    await hass.services.async_call("button", "press", {"entity_id": "button.rex_shock"}, blocking=True)
    assert fw_calls[-1][1]["mode"] == "shock" and fw_calls[-1][1]["hold_seconds"] == 0.0


async def test_discovery_adds_collar(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA})
    heard = "sensor.collar_transmitter_heard_packet"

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
    assert flows[0]["context"]["title_placeholders"]["name"] == "DT-61(2/3) · channel 2 (remote 4C12A0E7)"

    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {"name": "Bella", "shock_enabled": False, "max_shock": 20, "max_hold": 5}
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "added"
    await hass.async_block_till_done()
    assert sorted(c["name"] for c in _group(hass, "virtual").data["collars"].values()) == ["Bella", "Rex"]
    assert hass.states.get("number.bella_vibrate_level") is not None


async def test_learn_from_remote(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """'Auto-add from remote' waits for a press, then adds the collar."""
    await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA})
    heard = "sensor.collar_transmitter_heard_packet"

    # Open the dialog: it shows the "listening" spinner.
    result = await _menu(hass, "learn")
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    assert result["progress_action"] == "listen"

    # A remote that is ALREADY a collar: the dialog says so, nothing added,
    # and no Discovered card appears either.
    hass.states.async_set(heard, "1A2B3C4D|1|beep|1|5")
    await hass.async_block_till_done()
    # (HA moves the flow on by itself once the listen task finishes.)
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_learned"

    # Again, with a new remote: name + limits form, then the collar.
    result = await _menu(hass, "learn")
    hass.states.async_set(heard, "4C12A0E7|2|vibrate|3|9")
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "found"
    assert result["description_placeholders"] == {
        "model": "Jugbow / HapTop DT-61(2/3)", "remote_id": "4C12A0E7", "channel": "2", "transmitter": ""
    }
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"name": "Bella", "shock_enabled": False, "max_shock": 20, "max_hold": 5},
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "added"
    await hass.async_block_till_done()

    data = _group(hass, "virtual").data
    bella = next(c for c in data["collars"].values() if c["name"] == "Bella")
    # That remote was new, so it was added too.
    rid, remote = next((i, r) for i, r in data["remotes"].items() if r["remote_id"] == "4C12A0E7")
    assert remote["name"] == "DT-61(2/3)"
    assert bella == {
        "name": "Bella", "remote": rid, "channel": 2, "shock_enabled": False, "max_shock": 20, "max_hold": 5.0,
    }
    # The press went to the dialog, not to a Discovered card.
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert hass.states.get("number.bella_beep_level") is not None


async def test_learn_times_out(hass: HomeAssistant, esphome_entry, fw_calls, monkeypatch) -> None:
    """Nothing pressed: 'Nothing heard', and Submit listens again."""
    monkeypatch.setattr("custom_components.dog_collar_remote.config_flow.LEARN_TIMEOUT", 0.05)
    await _setup(hass, [esphome_entry], {})
    result = await _menu(hass, "learn")
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "nothing_heard"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.SHOW_PROGRESS


async def test_noise_channel_not_offered(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """A heard 'packet' with an impossible channel (radio noise) is ignored."""
    await _setup(hass, [esphome_entry], {})
    hass.states.async_set("sensor.collar_transmitter_heard_packet", "FAD218CF|81|beep|1|3")
    hass.states.async_set("sensor.collar_transmitter_heard_packet", "1A2B3C4D5E|3|beep|1|1|smartpet")   # has 2
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_transmitter_model_shows_radio_chip(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """The firmware's "Radio" sensor becomes the transmitter device's model."""
    await _setup(hass, [esphome_entry], {})
    device = _device(hass, "Collar Transmitter")
    assert device.model == "ESP32 transmitter"                 # firmware not connected yet
    assert hass.states.get("sensor.collar_transmitter_status").state == "offline"
    hass.states.async_set("sensor.collar_transmitter_radio", "SX127x")
    await hass.async_block_till_done()
    device = _device(hass, "Collar Transmitter")
    assert device.model == "ESP32 + SX127x transmitter"
    st = hass.states.get("sensor.collar_transmitter_status")
    assert st.state == "online" and st.attributes["radio"] == "SX127x"


async def test_outdated_offer_goes_away(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA})
    hass.states.async_set("sensor.collar_transmitter_heard_packet", "4C12A0E7|1|beep|1|1")
    await hass.async_block_till_done()
    assert len(hass.config_entries.flow.async_progress_by_handler(DOMAIN)) == 1
    (text,) = [e.entity_id for e in er.async_entries_for_device(er.async_get(hass), _device(hass, "Remote 1A2B3C4D").id)]
    await _call(hass, "text", "set_value", entity_id=text, value="4C12A0E7")
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_cannot_listen_while_offline(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    await _setup(hass, [esphome_entry], {})
    hass.states.async_set("sensor.collar_transmitter_heard_packet", "unavailable")
    assert (await _menu(hass, "learn"))["reason"] == "cannot_hear"


# =============================================================================
#  Programming ("pairing") collars
# =============================================================================
LIMITS = {"shock_enabled": False, "max_shock": 30, "max_hold": 8}


@pytest.mark.parametrize("model", ["dt612", "caixianlin880", "smartpet_ot9"])
async def test_manual_collar_from_nothing(hass: HomeAssistant, esphome_entry, fw_calls, model) -> None:
    """A made-up remote, a channel no remote has, and a physical collar programmed to them."""
    await _setup(hass, [esphome_entry], {})
    await hass.config_entries.async_remove(_group(hass, "virtual").entry_id)     # not even the group
    configure = hass.config_entries.flow.async_configure
    result = await _menu(hass, "collar")
    result = await configure(
        result["flow_id"], {"name": "Rex", "remote": f"new:{model}", "channel": 9, **LIMITS}
    )
    assert result["step_id"] == "collar_added"
    await hass.async_block_till_done()
    data = _group(hass, "virtual").data                         # stored already
    (remote,) = data["remotes"].values()
    (collar,) = data["collars"].values()
    assert collar["channel"] == 9 and remote["model"] == model
    result = await configure(result["flow_id"], {"next_step_id": "pair_send"})
    assert result["type"] is FlowResultType.FORM and not fw_calls           # first the steps
    assert "power button" in result["description_placeholders"]["steps"]
    picture = result["description_placeholders"]["picture"]
    assert f"/dog_collar_remote_static/pair-{model}.svg?" in picture
    svg = Path("custom_components/dog_collar_remote/frontend") / f"pair-{model}.svg"
    assert svg.read_text().startswith("<svg")
    result = await configure(result["flow_id"], {})                          # "Pair"
    assert result["step_id"] == "pair_result"
    ((action, sent),) = fw_calls
    assert action == ("send" if model == "dt612" else "transmit")
    assert (sent["remote_id"], sent["channel"], sent["mode"]) == (remote["remote_id"], 9, "vibrate")
    result = await configure(result["flow_id"], {"next_step_id": "pair_send"})       # show it again
    result = await configure(result["flow_id"], {})
    assert len(fw_calls) == 2
    result = await configure(result["flow_id"], {"next_step_id": "pair_done"})
    assert result["reason"] == "paired"
    await _call(hass, DOMAIN, "press", collar=_device(hass, "Rex").id, mode="beep")
    assert fw_calls[-1][1]["channel"] == 9


async def _reprogram(hass: HomeAssistant, collar: str, target: dict, finish: str):
    configure = hass.config_entries.flow.async_configure
    result = await _menu(hass, "pair")
    result = await configure(result["flow_id"], {"collar": f"collar-{collar}"})
    assert result["step_id"] == "pair_target"
    result = await configure(result["flow_id"], target)
    if result.get("errors"):
        return result
    result = await configure(result["flow_id"], {})
    result = await configure(result["flow_id"], {"next_step_id": finish})
    await hass.async_block_till_done()
    return result


async def test_reprogram_channel(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    virtual = await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA, "Bella": {**COLLAR_DATA, "channel": 2}})
    target = {"remote": "remote-1A2B3C4D", "channel": 2}
    assert (await _reprogram(hass, "Rex", target, ""))["errors"] == {"base": "collar_in_use"}
    # It didn't vibrate: nothing is changed here.
    target["channel"] = 15
    assert (await _reprogram(hass, "Rex", target, "pair_stop"))["reason"] == "not_paired"
    assert fw_calls[-1][1]["channel"] == 15
    assert virtual.data["collars"]["collar-Rex"]["channel"] == 1
    assert (await _reprogram(hass, "Rex", target, "pair_done"))["reason"] == "paired"
    assert virtual.data["collars"]["collar-Rex"]["channel"] == 15
    assert hass.states.get("select.rex_channel").state == "15"


async def test_reprogram_to_new_remote(hass: HomeAssistant, esphome_entry, fw_calls) -> None:
    """The collar moves under the new virtual transmitter, and stays the same collar."""
    virtual = await _setup(hass, [esphome_entry], {"Rex": COLLAR_DATA, "Bella": {**COLLAR_DATA, "channel": 2}})
    dev_reg, ent_reg = dr.async_get(hass), er.async_get(hass)
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import label_registry as lr

    area = ar.async_get(hass).async_create("Yard").id
    label = lr.async_get(hass).async_create("Dogs").label_id
    old = _device(hass, "Rex")
    dev_reg.async_update_child_device(old.id, name_by_user="Max", area_id=area, labels={label})
    ent_reg.async_update_entity("number.rex_beep_level", new_entity_id="number.my_beep", name="Peep")
    await _call(hass, "number", "set_value", entity_id="number.rex_vibrate_level", value=7)
    await hass.async_block_till_done()

    target = {"remote": "remote-1A2B3C4D", "remote_id": "AABBCCDD", "channel": 1}
    # An ID without choosing "New" isn't silently ignored.
    assert (await _reprogram(hass, "Rex", target, ""))["errors"] == {"remote_id": "id_only_for_new"}
    target["remote"] = "new:dt612"
    result = await _reprogram(hass, "Rex", target, "pair_stop")
    assert result["reason"] == "not_paired" and len(virtual.data["remotes"]) == 1     # not stored
    result = await _reprogram(hass, "Rex", target, "pair_done")
    assert result["reason"] == "paired"

    rid = next(i for i, d in virtual.data["remotes"].items() if d["remote_id"] == "AABBCCDD")
    assert virtual.data["collars"]["collar-Rex"]["remote"] == rid
    new = _device(hass, "Max")
    parent = dev_reg.async_get(new.parent_device_id)
    assert (DOMAIN, rid) in parent.identifiers
    assert (new.id, new.area_id, new.labels) == (old.id, area, {label})
    beep = ent_reg.async_get("number.my_beep")
    assert beep.name == "Peep" and beep.device_id == new.id
    assert hass.states.get("number.rex_vibrate_level").state == "7"
    await _call(hass, DOMAIN, "press", collar=new.id, mode="beep")
    assert fw_calls[-1][1]["remote_id"] == "AABBCCDD"


async def test_pair_failure_is_shown(hass: HomeAssistant, esphome_entry, esphome_entry2, fw_calls, fw_calls2) -> None:
    await _setup(hass, [esphome_entry, esphome_entry2], {"Rex": COLLAR_DATA})
    configure = hass.config_entries.flow.async_configure
    result = await _menu(hass, "pair")
    result = await configure(result["flow_id"], {"collar": "collar-Rex"})
    result = await configure(result["flow_id"], {"remote": "remote-1A2B3C4D", "channel": 1})

    async def refuse(call) -> None:                    # e.g. older firmware
        hass.states.async_set("sensor.collar_transmitter_last_sent", "Refused: channel must be 1-8")

    hass.services.async_register("esphome", "collar_transmitter_send", refuse)
    result = await configure(result["flow_id"], {"transmitter": "tx-collar_transmitter"})
    assert result["errors"] == {"base": "not_sent"}
    assert "Refused" in result["description_placeholders"]["problem"]
    result = await configure(result["flow_id"], {"transmitter": "tx-collar_kitchen"})     # the other one
    assert result["step_id"] == "pair_result" and fw_calls2
