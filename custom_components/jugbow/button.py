"""Per-collar buttons: Beep, Vibrate, Shock (send once each) and Stop.

These are the plain HA buttons — handy for automations and the device page.
The card does NOT use them for its big round buttons, because a HA button can
only be "pressed", not held: the card calls jugbow.press / jugbow.release so
press-and-hold repeats like the real remote.
"""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import JugbowConfigEntry
from .const import MODE_BEEP, MODE_SHOCK, MODE_VIBRATE, MODES
from .entity import CollarEntity
from .hub import Collar, Hub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JugbowConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    hub = entry.runtime_data
    for collar in hub.collars.values():
        async_add_entities(
            [*(SendButton(hub, collar, mode) for mode in MODES), StopButton(hub, collar)],
            config_subentry_id=collar.subentry_id,
        )


class SendButton(CollarEntity, ButtonEntity):
    """Send one command at the level its dial shows."""

    def __init__(self, hub: Hub, collar: Collar, mode: str) -> None:
        self.mode = mode
        self.role = mode                         # "beep" / "vibrate" / "shock"
        super().__init__(hub, collar)
        self._attr_translation_key = mode
        self._attr_icon = {
            MODE_BEEP: "mdi:volume-high",
            MODE_VIBRATE: "mdi:vibrate",
            MODE_SHOCK: "mdi:flash",
        }[mode]

    async def async_press(self) -> None:
        # All limits (shock on/off, max level) are checked in the hub.
        await self.hub.async_press(self.collar.subentry_id, self.mode, hold=False)


class StopButton(CollarEntity, ButtonEntity):
    """Interrupt whatever the collar is doing (sends Beep 1)."""

    role = "stop"
    _attr_translation_key = "stop"
    _attr_icon = "mdi:stop-circle"

    async def async_press(self) -> None:
        await self.hub.async_stop(self.collar.subentry_id)
