"""Sensors that the dashboard card reads.

1. Per COLLAR: "Last command" — and the card's source of collar data.

State: the last command sent to this collar, e.g. "Vibrate 5" or "Stop".

Attributes: everything the dashboard card needs to draw this collar, so the
card can find every collar by itself (it looks for `dog_collar: true`):
name, model, remote ID, channel, commands, its limits, current levels, the IDs of its level
dials, and its device ID (what the dog_collar_remote.press / release / stop services take).
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DogCollarRemoteConfigEntry
from .const import (
    CONF_CHANNEL,
    CONF_GROUP,
    CONF_MAX_HOLD,
    CONF_MAX_SHOCK,
    CONF_SHOCK_ENABLED,
    DOMAIN,
    GROUP_PHYSICAL,
    MODE_SHOCK,
    SIGNAL_TRANSMITTER_UPDATED,
)
from .entity import CollarEntity
from .hub import Hub, Transmitter
from .models import pair_picture


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DogCollarRemoteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Each group brings its own."""
    hub = entry.runtime_data
    if entry.data[CONF_GROUP] == GROUP_PHYSICAL:
        async_add_entities(TransmitterSensor(hub, tx) for tx in hub.transmitters.values())
    else:
        async_add_entities(CollarSensor(hub, c) for c in hub.collars.values())


class CollarSensor(CollarEntity, SensorEntity):
    """What was sent last, plus the collar's details for the card."""

    role = "info"
    id_platform = "sensor"
    id_suffix = "last_command"
    _attr_translation_key = "last_command"
    _attr_icon = "mdi:dog-service"

    @property
    def native_value(self) -> str | None:
        return self.collar.last_sent

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.collar
        return {
            "dog_collar": True,                     # the card's marker
            "collar_name": c.name,
            # Its virtual transmitter: name, model and every brand that sells it.
            "remote_name": c.remote.name,
            "remote_model": c.remote.model.name,
            "brands": list(c.remote.model.brands),
            "remote_id": c.remote_id,
            "channel": c.channel,
            # For the card's pairing screen.
            "pair_steps": list(c.remote.model.pair_steps),
            "pair_tip": c.remote.model.pair_tip,
            "pair_picture": pair_picture(c.remote.model),
            # Device ID: what dog_collar_remote.press / release / stop take as `collar`.
            "device_id": c.device_id,
            # Its virtual transmitter's device (for the card's settings panel).
            "remote_device_id": c.remote.device_id,
            # Name of the transmitter the last command went out through.
            "last_transmitter": (
                self.hub.transmitters[c.last_transmitter].name
                if c.last_transmitter in self.hub.transmitters
                else None
            ),
            # What this collar can do; the card shows only these.
            "modes": list(c.modes),
            # Its settings: the values, and the entities that change them.
            "setting_entities": {
                role: c.entity_ids[role]
                for role in (CONF_SHOCK_ENABLED, CONF_MAX_SHOCK, CONF_MAX_HOLD, CONF_CHANNEL)
                if role in c.entity_ids
            },
            "shock_enabled": c.shock_enabled and MODE_SHOCK in c.modes,
            "max_shock": c.level_cap(MODE_SHOCK) if MODE_SHOCK in c.modes else 0,
            "max_hold": c.max_hold,
            # Dials (only commands with a level): current level, top of the range, and the entity to set.
            "levels": dict(c.levels),
            "level_max": {m: c.level_cap(m) for m in c.remote.model.dials},
            "protocol_max": dict(c.remote.model.levels),
            "level_entities": {m: c.entity_ids.get(f"{m}_level") for m in c.remote.model.dials},
            "last_sent_at": c.last_sent_at.isoformat() if c.last_sent_at else None,
        }


class TransmitterSensor(SensorEntity):
    """Is this physical transmitter's firmware online? Plus its details for the card."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "transmitter_status"
    _attr_icon = "mdi:radio-tower"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["online", "offline"]

    def __init__(self, hub: Hub, tx: Transmitter) -> None:
        self.hub = hub
        self.tx = tx
        self._attr_unique_id = f"{tx.item_id}_status"
        # Same identifiers as the device __init__.py creates, so this joins it.
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, tx.item_id)})

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_TRANSMITTER_UPDATED.format(self.tx.item_id),
                self._updated,
            )
        )

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        return "online" if self.tx.online else "offline"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "collar_transmitter": True,                # the card's marker
            "transmitter_name": self.tx.name,
            # Device ID: what dog_collar_remote.press / release / stop take as `transmitter`.
            "device_id": self.tx.device_id,
            # The same ESP32 in the ESPHome integration.
            "esphome_device_id": self.tx.esphome_device_id,
            "radio": self.tx.radio_chip,
            "esphome_node": self.tx.node,
            "can_hear": self.tx.heard_entity is not None,
        }
