"""Per-collar "Channel": which of its remote's channels the collar listens on."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DogCollarRemoteConfigEntry
from .const import CONF_CHANNEL
from .entity import CollarEntity
from .hub import Collar, Hub
from .models import MAX_CHANNEL


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DogCollarRemoteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    hub = entry.runtime_data
    async_add_entities(ChannelSelect(hub, c) for c in hub.collars.values())


class ChannelSelect(CollarEntity, SelectEntity):
    """Changes what Home Assistant sends, not the collar: pair that again afterwards."""

    role = CONF_CHANNEL
    id_platform = "select"
    _attr_translation_key = "channel"
    _attr_icon = "mdi:numeric"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hub: Hub, collar: Collar) -> None:
        super().__init__(hub, collar)
        # More than the handheld remote has: a collar can be programmed to those
        # from Home Assistant ("Pair collar").
        self._attr_options = [str(c) for c in range(1, MAX_CHANNEL + 1)]

    @property
    def current_option(self) -> str:
        return str(self.collar.channel)

    async def async_select_option(self, option: str) -> None:
        """Refused if another collar of the same remote has that channel."""
        await self.hub.async_set_channel(self.collar, int(option))
