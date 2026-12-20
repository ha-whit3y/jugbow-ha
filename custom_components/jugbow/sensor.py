"""Per-collar "Last command" sensor — and the card's source of collar data.

State: the last command sent to this collar, e.g. "Vibrate 5" or "Stop".

Attributes: everything the dashboard card needs to draw this collar, so the
card can find every collar by itself (it looks for `jugbow_collar: true`):
name, remote ID, channel, its limits, current levels, the IDs of its level
dials, and its device ID (what the jugbow.press / release / stop services take).
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import JugbowConfigEntry
from .const import LEVEL_MAX, MODE_SHOCK, MODES
from .entity import CollarEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JugbowConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    hub = entry.runtime_data
    for collar in hub.collars.values():
        async_add_entities([CollarSensor(hub, collar)], config_subentry_id=collar.subentry_id)


class CollarSensor(CollarEntity, SensorEntity):
    """What was sent last, plus the collar's details for the card."""

    role = "info"
    _attr_translation_key = "last_command"
    _attr_icon = "mdi:dog-service"

    @property
    def native_value(self) -> str | None:
        return self.collar.last_sent

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.collar
        return {
            "jugbow_collar": True,                     # the card's marker
            "collar_name": c.name,
            "remote_id": c.remote_id,
            "channel": c.channel,
            # Device ID: what jugbow.press / release / stop take as `collar`.
            "device_id": self.registry_entry.device_id if self.registry_entry else None,
            "transmitter": self.hub.entry.title,
            # Limits (set on the integration page, per collar).
            "shock_enabled": c.shock_enabled,
            "max_shock": c.level_cap(MODE_SHOCK),
            "max_hold": c.max_hold,
            # Dials: current level, top of the range, and the entity to set.
            "levels": dict(c.levels),
            "level_max": {m: c.level_cap(m) for m in MODES},
            "protocol_max": dict(LEVEL_MAX),
            "level_entities": {m: c.entity_ids.get(f"{m}_level") for m in MODES},
            "last_sent_at": c.last_sent_at.isoformat() if c.last_sent_at else None,
        }
