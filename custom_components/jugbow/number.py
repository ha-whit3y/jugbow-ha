"""Per-collar level dials: Beep level, Vibrate level, Shock level.

These are what the card's three dials show and change. Each remembers its
value across restarts (RestoreNumber). The shock dial's top end is the
collar's own Max shock level, so the dial can never go past the limit.
"""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import JugbowConfigEntry
from .const import MODE_BEEP, MODE_SHOCK, MODE_VIBRATE, MODES, SIGNAL_COLLAR_UPDATED
from .entity import CollarEntity
from .hub import Collar, Hub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JugbowConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Three dials per collar, each tied to that collar's sub-entry."""
    hub = entry.runtime_data
    for collar in hub.collars.values():
        async_add_entities(
            [LevelNumber(hub, collar, mode) for mode in MODES],
            config_subentry_id=collar.subentry_id,
        )


class LevelNumber(CollarEntity, RestoreNumber):
    """The level one command (beep / vibrate / shock) will be sent at."""

    _attr_native_min_value = 1
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(self, hub: Hub, collar: Collar, mode: str) -> None:
        self.mode = mode
        self.role = f"{mode}_level"
        super().__init__(hub, collar)
        self._attr_translation_key = f"{mode}_level"
        self._attr_icon = {
            MODE_BEEP: "mdi:volume-high",
            MODE_VIBRATE: "mdi:vibrate",
            MODE_SHOCK: "mdi:flash",
        }[mode]

    @property
    def native_max_value(self) -> float:
        """8 for beep, 16 for vibrate, this collar's Max shock level for shock."""
        return self.collar.level_cap(self.mode)

    @property
    def native_value(self) -> float:
        return self.collar.levels[self.mode]

    async def async_added_to_hass(self) -> None:
        """Bring back the level from before the restart (clamped to today's cap)."""
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last is not None and last.native_value is not None:
            self.collar.levels[self.mode] = int(
                max(1, min(last.native_value, self.native_max_value))
            )

    async def async_set_native_value(self, value: float) -> None:
        """The card (or anyone) turned the dial."""
        self.collar.levels[self.mode] = int(max(1, min(value, self.native_max_value)))
        self.async_write_ha_state()
        # Let the collar's sensor (card data) refresh too.
        async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(self.collar.subentry_id))
