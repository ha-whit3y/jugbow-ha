"""Per-collar buttons: one per command the collar has (send once), Stop, and Pair collar.

These are the plain HA buttons — handy for automations and the device page.
The card does NOT use them for its big round buttons, because a HA button can
only be "pressed", not held: the card calls dog_collar_remote.press / dog_collar_remote.release so
press-and-hold repeats like the real remote.
"""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DogCollarRemoteConfigEntry
from .const import MODE_BEEP, MODE_LIGHT, MODE_SHOCK, MODE_VIBRATE
from .entity import CollarEntity
from .hub import Collar, Hub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DogCollarRemoteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    hub = entry.runtime_data
    for collar in hub.collars.values():
        buttons: list[ButtonEntity] = [SendButton(hub, collar, mode) for mode in collar.modes]
        buttons.append(StopButton(hub, collar))
        buttons.append(PairButton(hub, collar))
        async_add_entities(buttons)


class SendButton(CollarEntity, ButtonEntity):
    """Send one command at the level its dial shows."""

    id_platform = "button"

    def __init__(self, hub: Hub, collar: Collar, mode: str) -> None:
        self.mode = mode
        self.role = mode                         # "beep" / "vibrate" / "shock"
        super().__init__(hub, collar)
        self._attr_translation_key = mode
        self._attr_icon = {
            MODE_BEEP: "mdi:volume-high",
            MODE_VIBRATE: "mdi:vibrate",
            MODE_SHOCK: "mdi:flash",
            MODE_LIGHT: "mdi:lightbulb",
        }[mode]

    async def async_press(self) -> None:
        # All limits (shock on/off, max level) are checked in the hub.
        await self.hub.async_press(self.collar.item_id, self.mode, hold=False)


class StopButton(CollarEntity, ButtonEntity):
    """Interrupt whatever the collar is doing (sends Beep 1)."""

    role = "stop"
    id_platform = "button"
    _attr_translation_key = "stop"
    _attr_icon = "mdi:stop-circle"

    async def async_press(self) -> None:
        await self.hub.async_stop(self.collar.item_id)


class PairButton(CollarEntity, ButtonEntity):
    """Program a real collar to this virtual transmitter and channel.

    Put the collar in pairing mode first, then press this. It sends a few
    seconds of Vibrate; the collar takes the remote ID and channel from it. The
    steps for each model are in models.py; the card and the integration's Add
    menu show them, which is easier than this button.
    """

    role = "pair"
    id_platform = "button"
    id_suffix = "pair_collar"
    _attr_translation_key = "pair"
    _attr_icon = "mdi:link-variant"
    _attr_entity_category = EntityCategory.CONFIG

    async def async_press(self) -> None:
        await self.hub.async_pair(self.collar.item_id)
