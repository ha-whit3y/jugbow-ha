"""Base class shared by every collar entity (numbers, buttons, sensor).

Each collar is its own DEVICE in Home Assistant, named after the collar, with
the remote ID and channel as its model line, hanging off the transmitter
device. All of a collar's entities share that device.
"""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_COLLAR_UPDATED, VERSION
from .hub import Collar, Hub


class CollarEntity(Entity):
    """Something that belongs to one collar."""

    _attr_has_entity_name = True     # entity name = "<collar name> <entity name>"
    _attr_should_poll = False        # we push updates; nothing to poll

    # A short role name ("beep_level", "beep", "stop", "info", ...). Used for
    # the unique ID and so the card can find this entity (see Collar.entity_ids).
    role: str = ""

    def __init__(self, hub: Hub, collar: Collar) -> None:
        self.hub = hub
        self.collar = collar
        # Unique per collar + role; survives renames and restarts.
        self._attr_unique_id = f"{collar.subentry_id}_{self.role}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, collar.subentry_id)},
            name=collar.name,
            manufacturer="Jugbow",
            # Second line on the device page: the remote ID and channel.
            model=f"{collar.remote_id} · channel {collar.channel}",
            sw_version=VERSION,
            via_device=(DOMAIN, hub.entry.entry_id),
        )

    async def async_added_to_hass(self) -> None:
        """Register with the collar and follow its updates."""
        await super().async_added_to_hass()
        # Let the collar (and through it, the card) know our entity ID.
        self.collar.entity_ids[self.role] = self.entity_id
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_COLLAR_UPDATED.format(self.collar.subentry_id),
                self._handle_collar_update,
            )
        )
        # Tell the collar's sensor, which publishes entity IDs to the card.
        async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(self.collar.subentry_id))

    @callback
    def _handle_collar_update(self) -> None:
        """Something about this collar changed; redraw. Subclasses may extend."""
        self.async_write_ha_state()
