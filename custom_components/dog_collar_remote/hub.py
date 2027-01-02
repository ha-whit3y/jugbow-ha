"""The hub: everything that talks to the ESPHome firmware.

There is one Hub, shared by the integration's two config entries (groups). Each
entry brings its part (async_load_physical / async_load_virtual):

* Transmitter: a PHYSICAL transmitter (ESP32 + radio board);
* Remote:      a VIRTUAL transmitter, the handheld remote being reproduced
               (its model from models.py, and its remote ID);
* Collar:      belongs to one virtual transmitter, on one of its channels.

Any physical transmitter can send for any virtual one (e.g. use the one in the
room the dog is in). Below, plain "transmitter" means the physical one. The Hub:

* knows each transmitter's ESPHome node name, so it can call that
  firmware's API actions (esphome.<node>_send / _release / _stop);
* knows every collar, with its remote, channel and SAFETY LIMITS — the
  limits are enforced here, before anything reaches a radio, whichever
  transmitter sends;
* remembers each collar's three levels (the number entities keep it updated);
* watches every transmitter's "Heard packet" sensor and, when a remote it
  doesn't know yet is pressed near any of them, offers that collar on the
  Integrations page;
* lets the "Auto-add from remote" flow wait for the next remote press
  (async_wait_for_remote), heard by any transmitter.

Which transmitter sends:
* press:   the one asked for (the card's transmitter dropdown), else the
           first one that is online, by name;
* release: the one the collar was last sent through (that's the one
           repeating) and the one asked for, else every transmitter;
* stop:    a Stop (Beep 1) through the collar's last transmitter (or, if that
           is offline, one that isn't), and a
           release on every other one, so nothing keeps repeating anywhere.

Entities and services never call ESPHome directly; they all go through
Hub.async_press / async_release / async_stop, so the rules live in one place.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import SOURCE_INTEGRATION_DISCOVERY, ConfigEntry
from homeassistant.const import CONF_NAME, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CHANNEL,
    CONF_ESPHOME_ENTRY,
    CONF_MAX_HOLD,
    CONF_MAX_SHOCK,
    CONF_MODEL,
    CONF_NODE,
    CONF_REMOTE,
    CONF_REMOTE_ID,
    CONF_SHOCK_ENABLED,
    DEFAULT_MAX_HOLD,
    DEFAULT_MAX_SHOCK,
    DEFAULT_SHOCK_ENABLED,
    DOMAIN,
    EVENT_SENT,
    FW_RELEASE,
    FW_SEND,
    FW_STOP,
    FW_TRANSMIT,
    GROUP_VIRTUAL,
    HEARD_SENSOR_NAME,
    KIND_COLLARS,
    KIND_REMOTES,
    KIND_TRANSMITTERS,
    MODE_SHOCK,
    MODE_VIBRATE,
    MODES,
    PAIR_CHECK_SECONDS,
    RADIO_SENSOR_NAME,
    SIGNAL_COLLAR_UPDATED,
    SIGNAL_REMOTE_UPDATED,
    SENT_FAILED,
    SENT_SENSOR_NAME,
    SIGNAL_TRANSMITTER_UPDATED,
)
from .models import MODELS, RemoteModel, model_for_protocol, offer_id
from .store import collar_on, find_remote, group_entry, heard_collar, update_item

_LOGGER = logging.getLogger(__name__)


# =============================================================================
#  Virtual transmitters (the handheld remotes being reproduced)
# =============================================================================
@dataclass
class Remote:
    """One handheld remote we imitate, built from its stored data."""

    item_id: str
    name: str
    model: RemoteModel                # what it and its collars can do
    remote_id: str                    # the ID it sends, e.g. "1A2B3C4D"
    device_id: str | None = None      # its device in HA (set by __init__.py)


def remote_from_data(item_id: str, data: dict[str, Any]) -> Remote | None:
    """Build a Remote; None if this version doesn't know its model (downgrade)."""
    model = MODELS.get(data[CONF_MODEL])
    if model is None:
        _LOGGER.error("%s: unknown remote model '%s'", data[CONF_NAME], data[CONF_MODEL])
        return None
    return Remote(
        item_id=item_id,
        name=data[CONF_NAME],
        model=model,
        remote_id=str(data[CONF_REMOTE_ID]).upper(),
    )


# =============================================================================
#  Collars
# =============================================================================
@dataclass
class Collar:
    """One collar, built from its stored data plus live state.

    Stored (store.py): name, virtual transmitter, channel and limits.
    Everything else here is runtime state.
    """

    item_id: str
    name: str
    remote: Remote                    # the virtual transmitter it belongs to
    channel: int
    shock_enabled: bool
    max_shock: int
    max_hold: float
    # Current level per mode. The number entities restore and update these.
    levels: dict[str, int] = field(default_factory=dict)
    # "Beep 3" style text and time of the last command sent to THIS collar.
    last_sent: str | None = None
    last_sent_at: Any = None
    # Item ID of the transmitter that last sent to this collar (the one that
    # may still be repeating a held command).
    last_transmitter: str | None = None
    # The command being held (repeated) right now, as far as we know.
    holding: str | None = None
    device_id: str | None = None      # its device in HA (set by __init__.py)
    # Entity IDs of this collar's entities, keyed by a short role name
    # ("beep_level", "beep", "stop", ...). Filled in as entities are added, and
    # published to the card through the collar sensor's attributes.
    entity_ids: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.levels = {mode: 1 for mode in self.remote.model.dials} | self.levels

    @property
    def remote_id(self) -> str:
        return self.remote.remote_id

    @property
    def modes(self) -> tuple[str, ...]:
        """The commands this collar has (from its remote's model)."""
        return self.remote.model.modes

    def level_cap(self, mode: str) -> int:
        """Highest level this collar may receive for `mode`.

        Beep and vibrate are limited only by what the model accepts; shock is
        limited by this collar's own Max shock level as well.
        """
        top = self.remote.model.levels[mode]
        if mode == MODE_SHOCK:
            return max(1, min(self.max_shock, top))
        return top


def collar_from_data(item_id: str, data: dict[str, Any], remote: Remote) -> Collar:
    """Build a Collar from its stored data, filling defaults for old data."""
    return Collar(
        item_id=item_id,
        name=data[CONF_NAME],
        remote=remote,
        channel=int(data[CONF_CHANNEL]),
        shock_enabled=bool(data.get(CONF_SHOCK_ENABLED, DEFAULT_SHOCK_ENABLED)),
        max_shock=int(data.get(CONF_MAX_SHOCK, DEFAULT_MAX_SHOCK)),
        max_hold=float(data.get(CONF_MAX_HOLD, DEFAULT_MAX_HOLD)),
    )


# =============================================================================
#  Physical transmitters
# =============================================================================
@dataclass
class Transmitter:
    """One ESP32 + radio running the Dog Collar Remote firmware, built from its stored data."""

    item_id: str
    name: str
    node: str                         # ESPHome node name when added, "-" -> "_"
    esphome_entry_id: str | None      # its config entry in the ESPHome integration
    # Found at start-up among the ESPHome device's entities:
    heard_entity: str | None = None   # "Heard packet" (learn-mode feed)
    radio_entity: str | None = None   # "Radio" (firmware 3.0+: the chip name)
    esphome_device_id: str | None = None   # its device in the ESPHome integration
    sent_entity: str | None = None    # its "Last sent" sensor
    radio_chip: str | None = None     # e.g. "SX127x", once the firmware reports it
    device_id: str | None = None      # its device in HA (set by __init__.py)
    online: bool = False              # its firmware entities are available
    unsubs: list[Callable[[], None]] = field(default_factory=list)

    @property
    def status_entity(self) -> str | None:
        """An entity whose availability tells whether the firmware is online."""
        return self.radio_entity or self.heard_entity


def transmitter_from_data(item_id: str, data: dict[str, Any]) -> Transmitter:
    return Transmitter(
        item_id=item_id,
        name=data[CONF_NAME],
        node=str(data[CONF_NODE]),
        esphome_entry_id=data.get(CONF_ESPHOME_ENTRY),
    )


# =============================================================================
#  The hub
# =============================================================================
class Hub:
    """All transmitters and all collars, from both groups."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        # item ID -> Transmitter / Remote / Collar
        self.transmitters: dict[str, Transmitter] = {}
        self.remotes: dict[str, Remote] = {}
        self.collars: dict[str, Collar] = {}
        # The collar that was sent to most recently, for "Stop" with no target.
        self.last_collar_id: str | None = None
        # "Auto-add from remote" flows currently listening. Each is a Future that
        # gets (model key, remote_id, channel) from the next packet any transmitter hears.
        self._remote_waiters: list[asyncio.Future[tuple[str, str, int]]] = []
        # Renaming a device in HA renames the item (card, messages).
        hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._async_device_updated)
        # HA shuts down: nobody is left to release a button that is held.
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self._async_ha_stops)

    async def _async_ha_stops(self, _event: Event) -> None:
        for collar in list(self.collars.values()):
            await self._async_end_hold(collar)

    # ------------------------------------------------------------------------
    #  Loading and unloading the two groups
    # ------------------------------------------------------------------------
    @callback
    def async_load_physical(self, entry: ConfigEntry) -> None:
        self.transmitters = {
            i: transmitter_from_data(i, d) for i, d in entry.data.get(KIND_TRANSMITTERS, {}).items()
        }

    @callback
    def async_load_virtual(self, entry: ConfigEntry) -> None:
        self.remotes = {}
        self.collars = {}
        for item_id, data in entry.data.get(KIND_REMOTES, {}).items():
            if (remote := remote_from_data(item_id, data)) is not None:
                self.remotes[item_id] = remote
        for item_id, data in entry.data.get(KIND_COLLARS, {}).items():
            if (remote := self.remotes.get(data[CONF_REMOTE])) is not None:
                self.collars[item_id] = collar_from_data(item_id, data, remote)

    async def async_unload_physical(self) -> None:
        for item_id in list(self.transmitters):
            await self.async_forget_transmitter(item_id)

    async def async_unload_virtual(self) -> None:
        """Nothing may keep repeating for a collar that is gone."""
        for item_id in list(self.collars):
            await self.async_forget_collar(item_id)
        self.remotes = {}

    async def async_forget_collar(self, item_id: str) -> None:
        if (collar := self.collars.get(item_id)) is not None:
            await self._async_end_hold(collar)
            self.collars.pop(item_id, None)

    async def async_forget_transmitter(self, item_id: str) -> None:
        if (tx := self.transmitters.get(item_id)) is None:
            return
        for collar in list(self.collars.values()):
            if collar.last_transmitter == item_id:
                await self._async_end_hold(collar)
                collar.last_transmitter = None
        for unsub in tx.unsubs:
            unsub()
        tx.unsubs.clear()
        self.transmitters.pop(item_id, None)

    @callback
    def _async_device_updated(self, event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        """A device was renamed in HA? Use that name everywhere."""
        if event.data["action"] != "update" or "name_by_user" not in event.data["changes"]:
            return
        device_id = event.data["device_id"]
        for kind, things in (
            (KIND_TRANSMITTERS, self.transmitters),
            (KIND_REMOTES, self.remotes),
            (KIND_COLLARS, self.collars),
        ):
            for item_id, thing in things.items():
                if thing.device_id != device_id:
                    continue
                device = dr.async_get(self.hass).async_get(device_id)
                if device is None or not (name := device.name_by_user or device.name):
                    return
                thing.name = name
                update_item(self.hass, kind, item_id, **{CONF_NAME: name})
                if kind == KIND_TRANSMITTERS:
                    async_dispatcher_send(self.hass, SIGNAL_TRANSMITTER_UPDATED.format(item_id))
                elif kind == KIND_REMOTES:
                    self._async_remote_changed(thing)
                else:
                    async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(item_id))
                return

    # ------------------------------------------------------------------------
    #  Settings (the entities on the device pages)
    # ------------------------------------------------------------------------
    @callback
    def _async_remote_changed(self, remote: Remote) -> None:
        """Its name or ID changed: it and its collars show it."""
        async_dispatcher_send(self.hass, SIGNAL_REMOTE_UPDATED.format(remote.item_id))
        for collar in self.collars.values():
            if collar.remote is remote:
                async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(collar.item_id))

    async def async_set_shock_enabled(self, collar: Collar, enabled: bool) -> None:
        collar.shock_enabled = enabled
        update_item(self.hass, KIND_COLLARS, collar.item_id, **{CONF_SHOCK_ENABLED: enabled})
        async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(collar.item_id))
        if not enabled and collar.holding == MODE_SHOCK:
            await self._async_end_hold(collar)

    async def async_set_max_shock(self, collar: Collar, level: int) -> None:
        collar.max_shock = level
        # The dial can't stay above the limit.
        if MODE_SHOCK in collar.levels:
            collar.levels[MODE_SHOCK] = min(collar.levels[MODE_SHOCK], collar.level_cap(MODE_SHOCK))
        update_item(self.hass, KIND_COLLARS, collar.item_id, **{CONF_MAX_SHOCK: level})
        async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(collar.item_id))
        if collar.holding == MODE_SHOCK:
            await self._async_end_hold(collar)       # it may be above the new limit

    async def async_set_max_hold(self, collar: Collar, seconds: float) -> None:
        lower = seconds < collar.max_hold
        collar.max_hold = seconds
        update_item(self.hass, KIND_COLLARS, collar.item_id, **{CONF_MAX_HOLD: seconds})
        async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(collar.item_id))
        if lower:
            await self._async_end_hold(collar)       # it was started with the longer one

    async def async_set_channel(self, collar: Collar, channel: int) -> None:
        if other := collar_on(self.hass, collar.remote.item_id, channel, ignore=collar.item_id):
            name = self.collars[other].name if other in self.collars else "Another collar"
            raise ServiceValidationError(
                f"{name} is already on channel {channel} of {collar.remote.name}."
            )
        # (Nothing waits between the check and this, so two can't both get it.)
        collar.channel = channel
        update_item(self.hass, KIND_COLLARS, collar.item_id, **{CONF_CHANNEL: channel})
        async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(collar.item_id))
        self._async_close_known_offers()
        await self._async_end_hold(collar)

    async def async_set_remote_id(self, remote: Remote, remote_id: str) -> None:
        """Change the ID a virtual transmitter sends; its collars stay attached."""
        same = find_remote(self.hass, remote.model.key, remote_id)
        if same is not None and same != remote.item_id:
            raise ServiceValidationError(
                "There is already a virtual transmitter with this model and remote ID."
            )
        for collar in list(self.collars.values()):
            if collar.remote is remote:
                await self._async_end_hold(collar)
        remote.remote_id = remote_id
        update_item(self.hass, KIND_REMOTES, remote.item_id, **{CONF_REMOTE_ID: remote_id})
        if remote.device_id:
            dr.async_get(self.hass).async_update_device(remote.device_id, serial_number=remote_id)
        self._async_remote_changed(remote)
        self._async_close_known_offers()

    @callback
    def _async_close_known_offers(self) -> None:
        """Take away Discovered cards of remotes that now belong to a collar."""
        flows = self.hass.config_entries.flow
        for flow in flows.async_progress_by_handler(DOMAIN):
            offer = flow["context"].get("unique_id")
            for collar in self.collars.values():
                if offer == offer_id(collar.remote.model, collar.remote_id, collar.channel):
                    flows.async_abort(flow["flow_id"])
                    break

    # ------------------------------------------------------------------------
    #  Following the transmitters' firmware
    # ------------------------------------------------------------------------
    @callback
    def async_start(self) -> None:
        """Start following every transmitter's firmware entities.

        They are looked up fresh each time (by name among the ESPHome device's
        entities), so they're found even if the firmware was updated after the
        transmitter was added.
        """
        for tx in self.transmitters.values():
            self._start_transmitter(tx)

    @callback
    def _find_esphome_entity(self, tx: Transmitter, name: str, unique_suffix: str) -> str | None:
        """Entity ID of one of a transmitter's firmware sensors, by name or unique ID."""
        if not tx.esphome_entry_id:
            return None
        for ent in er.async_entries_for_config_entry(er.async_get(self.hass), tx.esphome_entry_id):
            if (ent.original_name or "") == name or ent.unique_id.endswith(unique_suffix):
                return ent.entity_id
        return None

    @callback
    def _refresh_node(self, tx: Transmitter) -> None:
        """Use the ESPHome device's current name, in case it was renamed."""
        es_entry = self.hass.config_entries.async_get_entry(tx.esphome_entry_id or "")
        if es_entry is not None and (name := es_entry.data.get("device_name")):
            tx.node = str(name).replace("-", "_")

    @callback
    def _start_transmitter(self, tx: Transmitter) -> None:
        """Follow one transmitter: learn-mode feed, radio chip, online status."""
        self._refresh_node(tx)
        tx.heard_entity = self._find_esphome_entity(tx, HEARD_SENSOR_NAME, "heard_packet")
        tx.radio_entity = self._find_esphome_entity(tx, RADIO_SENSOR_NAME, "-radio")

        if tx.heard_entity is None:
            _LOGGER.info(
                "Learn mode is off for %s: no '%s' sensor (needs Dog Collar Remote firmware 2.0+)",
                tx.name, HEARD_SENSOR_NAME,
            )
        else:
            @callback
            def _heard(event: Event[EventStateChangedData], tx: Transmitter = tx) -> None:
                self._async_heard_changed(tx, event)

            tx.unsubs.append(async_track_state_change_event(self.hass, [tx.heard_entity], _heard))

        # Did the radio really send it? (The same failure twice in a row is only
        # "reported" by HA, not "changed", so follow both.)
        tx.sent_entity = self._find_esphome_entity(tx, SENT_SENSOR_NAME, "last_sent")
        if sent := tx.sent_entity:
            @callback
            def _sent(event: Event[Any], tx: Transmitter = tx) -> None:
                self._async_firmware_result(tx, event.data["new_state"])

            tx.unsubs.append(async_track_state_change_event(self.hass, [sent], _sent))
            tx.unsubs.append(async_track_state_report_event(self.hass, [sent], _sent))

        watch = [e for e in (tx.radio_entity, tx.heard_entity) if e]
        if watch:
            @callback
            def _status(_event=None, tx: Transmitter = tx) -> None:
                self._async_update_status(tx)

            _status()
            tx.unsubs.append(async_track_state_change_event(self.hass, watch, _status))

    @callback
    def _async_firmware_result(self, tx: Transmitter, state: State | None) -> None:
        """The firmware says a command didn't go out: show that, not the command."""
        if state is None or not state.state.startswith(SENT_FAILED):
            return
        # The collar that this transmitter sent to last.
        collar = max(
            (c for c in self.collars.values() if c.last_transmitter == tx.item_id and c.last_sent_at),
            key=lambda c: c.last_sent_at,
            default=None,
        )
        if (
            collar is None
            or (dt_util.utcnow() - collar.last_sent_at).total_seconds() > 60
        ):
            return                                   # not one of ours, or an old one
        _LOGGER.warning("%s could not send to %s: %s", tx.name, collar.name, state.state)
        collar.last_sent = f"NOT SENT: {state.state}"
        async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(collar.item_id))

    @callback
    def _async_update_status(self, tx: Transmitter) -> None:
        """Online / radio chip from the firmware's sensors; update the device model."""
        state = self.hass.states.get(tx.status_entity) if tx.status_entity else None
        tx.online = state is not None and state.state != "unavailable"
        if tx.radio_entity:
            radio = self.hass.states.get(tx.radio_entity)
            chip = radio.state if radio else ""
            if chip and chip not in ("unknown", "unavailable"):
                tx.radio_chip = chip
                device = dr.async_get(self.hass).async_get(tx.device_id) if tx.device_id else None
                model = f"ESP32 + {chip} transmitter"
                if device and device.model != model:
                    dr.async_get(self.hass).async_update_device(device.id, model=model)
        async_dispatcher_send(self.hass, SIGNAL_TRANSMITTER_UPDATED.format(tx.item_id))

    # ------------------------------------------------------------------------
    #  Talking to a transmitter's firmware
    # ------------------------------------------------------------------------
    def get_transmitter(self, item_id: str | None = None) -> Transmitter:
        """The transmitter asked for, else the first one that's online, by name."""
        if item_id is not None:
            tx = self.transmitters.get(item_id)
            if tx is None:
                raise ServiceValidationError("That transmitter no longer exists.")
            return tx
        if not self.transmitters:
            raise ServiceValidationError(
                "No physical transmitter is set up. Add one on the Dog Collar Remote integration page."
            )
        return min(self.transmitters.values(), key=lambda t: (not t.online, t.name.lower()))

    async def _async_call_fw(self, tx: Transmitter, action: str, data: dict[str, Any]) -> None:
        """Call one firmware API action, with a readable error if it's missing."""
        self._refresh_node(tx)
        service = f"{tx.node}_{action}"
        if not self.hass.services.has_service("esphome", service):
            if action == FW_TRANSMIT and self.hass.services.has_service(
                "esphome", f"{tx.node}_{FW_SEND}"
            ):
                raise HomeAssistantError(
                    f"{tx.name} needs newer firmware for this kind of collar (3.4 or later). "
                    "Install it again from the ESPHome Device Builder."
                )
            # Either the transmitter is offline / not set up in ESPHome, or it
            # still runs old (pre-2.0) firmware without these actions.
            raise HomeAssistantError(
                f"{tx.name} isn't reachable (no esphome.{service} action). "
                "Check that it is online and running Dog Collar Remote firmware 2.0 or newer."
            )
        await self.hass.services.async_call("esphome", service, data, blocking=True)

    async def _async_quiet_release(self, tx: Transmitter) -> None:
        """Release on one transmitter; it's fine if it is offline."""
        try:
            await self._async_call_fw(tx, FW_RELEASE, {})
        except HomeAssistantError as err:
            _LOGGER.debug("Release skipped on %s: %s", tx.name, err)

    async def _async_release_all(self, except_id: str | None = None) -> None:
        """Release on every transmitter (but one), all at the same time."""
        await asyncio.gather(
            *(self._async_quiet_release(t) for t in self.transmitters.values() if t.item_id != except_id)
        )

    async def _async_end_hold(self, collar: Collar) -> None:
        """If a command to this collar is being repeated, stop it."""
        if collar.holding is None:
            return
        collar.holding = None
        if (tx := self.transmitters.get(collar.last_transmitter or "")) is not None:
            await self._async_quiet_release(tx)

    # ------------------------------------------------------------------------
    #  The three things the UI can do: press, release, stop
    # ------------------------------------------------------------------------
    def get_collar(self, item_id: str) -> Collar:
        """Look a collar up, or explain why it can't be used."""
        collar = self.collars.get(item_id)
        if collar is None:
            raise ServiceValidationError("That collar no longer exists.")
        return collar

    async def async_press(
        self,
        item_id: str,
        mode: str,
        level: int | None = None,
        hold: bool = False,
        transmitter_id: str | None = None,
    ) -> None:
        """A command button went DOWN.

        Sends the command right away through `transmitter_id` (or the first
        transmitter). If `hold` is true the firmware keeps re-sending it at the
        remote's own repeat rate until async_release() (button up) — or until
        this collar's Max hold time runs out, whichever comes first. A quick tap
        = press + release before the first repeat = exactly one packet, just
        like the real remote.
        """
        collar = self.get_collar(item_id)
        tx = self.get_transmitter(transmitter_id)
        if mode not in MODES:
            raise ServiceValidationError(f"Unknown mode '{mode}'.")
        if mode not in collar.modes:
            raise ServiceValidationError(
                f"{collar.name} has no {mode} ({collar.remote.model.name})."
            )

        # ---- Safety limits: checked HERE, per collar, whatever the transmitter
        if mode == MODE_SHOCK and not collar.shock_enabled:
            raise ServiceValidationError(
                f"Shock is turned off for {collar.name}. "
                "Turn on Allow shock on the collar's page."
            )
        if mode not in collar.remote.model.dials:
            level = 0                                    # this command has no level
        else:
            if level is None:
                level = collar.levels.get(mode, 1)       # the level the dial shows
            level = max(1, min(int(level), collar.level_cap(mode)))
        hold_s = collar.max_hold if hold else 0.0    # 0 = send once, no repeat

        # A collar switched to another transmitter mid-hold: make sure the old
        # one stops repeating to it. Not waited for: if it is slow to answer, a
        # release meant for THIS press could overtake it, and the hold would
        # then run on with nobody holding the button.
        if collar.last_transmitter and collar.last_transmitter != tx.item_id:
            if (old := self.transmitters.get(collar.last_transmitter)) is not None:
                self.hass.async_create_task(self._async_quiet_release(old))

        # Noted before sending, so a release or a settings change that comes in
        # while the firmware answers knows what to stop.
        # (`held`: still going on if this press fails.)
        held = collar.holding if collar.last_transmitter == tx.item_id else None
        collar.last_transmitter = tx.item_id
        collar.holding = mode if hold_s > 0 else None
        # (Recorded first as well, or it would overwrite the firmware's "failed".)
        before = (collar.last_sent, collar.last_sent_at)
        text = f"{mode.capitalize()} {level}" if level else mode.capitalize()
        self._async_record_sent(collar, tx, text, announce=False)
        try:
            await self._async_send(tx, collar, mode, level, hold_s)
        except HomeAssistantError:
            collar.holding = collar.holding or held
            collar.last_sent, collar.last_sent_at = before
            async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(collar.item_id))
            raise
        self._async_announce(collar, tx, text)

    async def _async_send(
        self, tx: Transmitter, collar: Collar, mode: str, level: int, hold_s: float
    ) -> None:
        """Hand one command to the firmware, in the collar's own protocol."""
        data = {
            "remote_id": collar.remote_id,
            "channel": collar.channel,
            "mode": mode,
            "level": level,
            "hold_seconds": hold_s,
        }
        if protocol := collar.remote.model.protocol:
            await self._async_call_fw(tx, FW_TRANSMIT, {"protocol": protocol, **data})
        else:
            await self._async_call_fw(tx, FW_SEND, data)

    async def async_pair(self, item_id: str, transmitter_id: str | None = None) -> None:
        """Program a collar that is in pairing mode to this collar's remote ID and channel."""
        collar = self.get_collar(item_id)
        tx = self.get_transmitter(transmitter_id)
        if collar.last_transmitter != tx.item_id:
            await self._async_end_hold(collar)       # another one is still repeating
        # (Recorded first: see async_press.)
        self._async_record_sent(collar, tx, "Pair", announce=False)
        collar.holding = MODE_VIBRATE
        await self.async_send_pairing(collar.remote.model, collar.remote_id, collar.channel, tx.item_id)
        self._async_announce(collar, tx, "Pair")

    async def async_send_pairing(
        self, model: RemoteModel, remote_id: str, channel: int, transmitter_id: str | None = None
    ) -> None:
        """Send what programs a collar in pairing mode: a few seconds of Vibrate.

        The collar takes the remote ID and channel from the first packet and
        vibrates on the rest, which is how you know that it worked. Never a
        shock. The ID and channel needn't belong to a collar that is set up.

        Raises if it couldn't be sent, also if the firmware says so afterwards.
        """
        tx = self.get_transmitter(transmitter_id)
        target = Collar(
            item_id="", name="", channel=channel, shock_enabled=False, max_shock=1, max_hold=0.0,
            remote=Remote(item_id="", name="", model=model, remote_id=remote_id),
        )
        failed: list[str] = []

        @callback
        def _result(event: Event[Any]) -> None:
            state = event.data["new_state"]
            if state is not None and state.state.startswith(SENT_FAILED):
                failed.append(state.state)

        unsubs = []
        if tx.sent_entity:
            unsubs = [
                async_track_state_change_event(self.hass, [tx.sent_entity], _result),
                async_track_state_report_event(self.hass, [tx.sent_entity], _result),
            ]
        try:
            await self._async_send(tx, target, MODE_VIBRATE, model.pair_level, model.pair_seconds)
            await asyncio.sleep(PAIR_CHECK_SECONDS if unsubs else 0)
        finally:
            for unsub in unsubs:
                unsub()
        if failed:
            raise HomeAssistantError(f"{tx.name}: {failed[0]}")

    async def async_reprogram(self, collar: Collar, remote: str, channel: int) -> None:
        """The physical collar was programmed to another remote ID or channel: follow it.

        `remote`: item ID of the virtual transmitter, which must be stored already.
        """
        if remote == collar.remote.item_id:
            if channel != collar.channel:
                await self.async_set_channel(collar, channel)
            return
        if collar_on(self.hass, remote, channel, ignore=collar.item_id):
            raise ServiceValidationError("Another collar is already on that channel.")
        await self._async_end_hold(collar)
        update_item(
            self.hass, KIND_COLLARS, collar.item_id, **{CONF_REMOTE: remote, CONF_CHANNEL: channel}
        )
        # Its device moves under the other virtual transmitter (__init__.py).
        self.hass.config_entries.async_schedule_reload(group_entry(self.hass, GROUP_VIRTUAL).entry_id)

    async def async_release(
        self, item_id: str | None = None, transmitter_id: str | None = None
    ) -> None:
        """A command button went UP: stop repeating (nothing else is sent).

        Goes to the transmitter this collar was last sent through and, if
        another one is named, to that one too. Neither known: to all of them.
        """
        collar = self.collars.get(item_id or "")
        targets = {transmitter_id}
        if collar is not None:
            targets.add(collar.last_transmitter)
            collar.holding = None
        found = [self.transmitters[t] for t in targets if t in self.transmitters]
        if not found:
            await self._async_release_all()
            return
        results = await asyncio.gather(
            *(self._async_call_fw(tx, FW_RELEASE, {}) for tx in found), return_exceptions=True
        )
        # Say so only if none of them could be reached.
        errors = [r for r in results if isinstance(r, Exception)]
        if len(errors) == len(found):
            raise errors[0]

    async def async_stop(
        self, item_id: str | None = None, transmitter_id: str | None = None
    ) -> None:
        """STOP: cancel every repeat and interrupt the collar with a Beep 1.

        The collar drops whatever it's doing when a new packet arrives, so a
        short beep is the quickest way to end a vibrate or shock early. The
        beep goes through one transmitter: the one asked for, else the collar's
        last one. If that one can't be reached, another one that is online does
        it. Every other transmitter gets a release, even if the beep fails, so
        nothing keeps repeating anywhere.
        """
        target_id = item_id or self.last_collar_id
        if target_id is None or target_id not in self.collars:
            # Nothing sent yet: just make sure nothing is repeating.
            await self._async_release_all()
            return
        collar = self.collars[target_id]
        collar.holding = None
        wanted = transmitter_id or collar.last_transmitter
        first = self.get_transmitter(wanted if wanted in self.transmitters else None)
        others = self.hass.async_create_task(self._async_release_all(except_id=first.item_id))
        error: HomeAssistantError | None = None
        try:
            rest = sorted((t for t in self.transmitters.values() if t is not first), key=lambda t: not t.online)
            for tx in (first, *rest):
                before = (collar.last_sent, collar.last_sent_at, collar.last_transmitter)
                # (Recorded first: see async_press.)
                self._async_record_sent(collar, tx, "Stop", announce=False)
                try:
                    if collar.remote.model.protocol:
                        await self._async_send(tx, collar, "stop", 0, 0.0)
                    else:
                        await self._async_call_fw(
                            tx, FW_STOP, {"remote_id": collar.remote_id, "channel": collar.channel}
                        )
                except HomeAssistantError as err:
                    error = error or err
                    await others                     # its release first, then its stop
                    collar.last_sent, collar.last_sent_at, collar.last_transmitter = before
                    async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(collar.item_id))
                    continue
                self._async_announce(collar, tx, "Stop")
                return
        finally:
            await others
        raise error

    @callback
    def _async_record_sent(
        self, collar: Collar, tx: Transmitter, text: str, announce: bool = True
    ) -> None:
        """Remember what goes out (and how); tell the collar's entities and, if `announce`, the bus."""
        collar.last_sent = text
        collar.last_sent_at = dt_util.utcnow()
        collar.last_transmitter = tx.item_id
        self.last_collar_id = collar.item_id
        async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(collar.item_id))
        if announce:
            self._async_announce(collar, tx, text)

    @callback
    def _async_announce(self, collar: Collar, tx: Transmitter, text: str) -> None:
        """The event for automations: this was sent."""
        self.hass.bus.async_fire(
            EVENT_SENT,
            {
                "collar": collar.name,
                "collar_device_id": collar.device_id,
                "command": text,
                "remote": collar.remote.name,
                "transmitter": tx.name,
            },
        )

    # ------------------------------------------------------------------------
    #  "Auto-add from remote": wait for the next press
    # ------------------------------------------------------------------------
    @property
    def listening(self) -> list[Transmitter]:
        """The transmitters that can hear remotes right now (online, and with that sensor)."""
        states = self.hass.states
        return [
            tx
            for tx in self.transmitters.values()
            if tx.heard_entity
            and (state := states.get(tx.heard_entity)) is not None
            and state.state != "unavailable"
        ]

    async def async_wait_for_remote(self, timeout: float) -> tuple[str, str, int] | None:
        """Wait up to `timeout` seconds for any remote to be pressed near any transmitter.

        Returns (model key, remote_id, channel) of the first packet heard, or None if
        nothing was heard in time. While a flow is waiting, the automatic
        "Discovered" offer is held back so the same press doesn't show up
        twice (once in the dialog, once as a Discovered card).
        """
        fut: asyncio.Future[tuple[str, str, int]] = self.hass.loop.create_future()
        self._remote_waiters.append(fut)
        try:
            async with asyncio.timeout(timeout):
                return await fut
        except TimeoutError:
            return None
        finally:
            # Always unregister, whether it was answered, timed out or the
            # dialog was closed (the task is cancelled then).
            if fut in self._remote_waiters:
                self._remote_waiters.remove(fut)

    # ------------------------------------------------------------------------
    #  Learn mode -> "New collar found" on the Integrations page
    # ------------------------------------------------------------------------
    @callback
    def _async_heard_changed(self, tx: Transmitter, event: Event[EventStateChangedData]) -> None:
        """A transmitter heard a remote. Offer it if it's a collar we don't know.

        The firmware's "Heard packet" sensor reads
            REMOTEID|channel|mode|level|counter[|protocol]
            e.g. 1A2B3C4D|1|beep|3|17   or   1A2B|1|vibrate|50|3|caixianlin
        (the counter makes every press a new state, even repeats). With two
        transmitters in range, both report the same press; the duplicate is
        harmless (the waiters take the first, discovery collapses by ID).
        """
        new_state = event.data["new_state"]
        old_state = event.data["old_state"]
        if new_state is None or new_state.state in ("", "unknown", "unavailable"):
            return
        # Back online: ESPHome repeats the last value, which is an old press.
        if old_state is None or old_state.state == "unavailable":
            return
        parts = new_state.state.split("|")
        if len(parts) < 2:
            return
        remote_id = parts[0].strip().upper()
        try:
            channel = int(parts[1])
        except ValueError:
            return
        model = model_for_protocol(parts[5].strip() if len(parts) > 5 else "")
        if model is None:
            _LOGGER.debug("Ignoring a remote of an unknown kind: %s", new_state.state)
            return
        if len(remote_id) != model.id_digits or any(c not in "0123456789ABCDEF" for c in remote_id):
            return
        # Radio noise can look like a packet now and then, e.g. with "channel
        # 81"; never offer that as a collar.
        if not 1 <= channel <= model.channels:
            _LOGGER.debug("Ignoring heard packet with impossible channel %s", channel)
            return

        # An "Auto-add from remote" dialog is listening: give it this press
        # (known collar or not; the dialog says so) and skip the Discovered offer.
        if self._remote_waiters:
            for fut in self._remote_waiters:
                if not fut.done():
                    fut.set_result((model.key, remote_id, channel))
            return

        # Already a collar? Then nothing to offer. (Asks the stored setup, so
        # this is right even while the virtual group is still loading.)
        if heard_collar(self.hass, model.key, remote_id, channel):
            return

        # Start (or re-surface) a discovery flow. HA collapses duplicates by the
        # flow's unique ID, and if the user pressed "Ignore" once, it stays
        # ignored.
        _LOGGER.debug("Offering newly heard collar %s ch%s (heard by %s)", remote_id, channel, tx.name)
        self.hass.async_create_task(
            self.hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": SOURCE_INTEGRATION_DISCOVERY},
                data={
                    CONF_MODEL: model.key,
                    CONF_REMOTE_ID: remote_id,
                    CONF_CHANNEL: channel,
                    "heard_by": tx.name,
                },
            )
        )
