"""The transmitter "hub": everything that talks to the ESPHome firmware.

One Hub exists per transmitter config entry. It:

* knows the transmitter's ESPHome node name, so it can call the firmware's
  API actions (esphome.<node>_send / _release / _stop);
* knows every collar (sub-entry) under that transmitter, with its remote ID,
  channel and SAFETY LIMITS — the limits are enforced here, before anything
  reaches the radio;
* remembers each collar's three levels (the number entities keep it updated);
* watches the firmware's "Heard packet" sensor and, when a remote it doesn't
  know yet is pressed nearby, offers that collar on the Integrations page;
* lets the "Auto-add from remote" flow wait for the next remote press
  (async_wait_for_remote).

Entities and services never call ESPHome directly; they all go through
Hub.async_press / async_release / async_stop, so the rules live in one place.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import SOURCE_INTEGRATION_DISCOVERY, ConfigEntry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CHANNEL,
    CONF_ESPHOME_ENTRY,
    CONF_MAX_HOLD,
    CONF_MAX_SHOCK,
    CONF_NODE,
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
    HEARD_SENSOR_NAME,
    LEVEL_MAX,
    MODE_BEEP,
    MODE_SHOCK,
    MODE_VIBRATE,
    MODES,
    SIGNAL_COLLAR_UPDATED,
    SUBENTRY_COLLAR,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class Collar:
    """One collar, built from its sub-entry plus live state.

    The sub-entry (stored by HA) holds what the user configured: name, remote
    ID, channel and limits. Everything else here is runtime state.
    """

    subentry_id: str
    name: str
    remote_id: str
    channel: int
    shock_enabled: bool
    max_shock: int
    max_hold: float
    # Current level per mode. The number entities restore and update these.
    levels: dict[str, int] = field(
        default_factory=lambda: {MODE_BEEP: 1, MODE_VIBRATE: 1, MODE_SHOCK: 1}
    )
    # "Beep 3" style text and time of the last command sent to THIS collar.
    last_sent: str | None = None
    last_sent_at: Any = None
    # Entity IDs of this collar's entities, keyed by a short role name
    # ("beep_level", "beep", "stop", ...). Filled in as entities are added, and
    # published to the card through the collar sensor's attributes.
    entity_ids: dict[str, str] = field(default_factory=dict)

    def level_cap(self, mode: str) -> int:
        """Highest level this collar may receive for `mode`.

        Beep and vibrate are limited only by what the collar accepts (8 / 16);
        shock is limited by this collar's own Max shock level as well.
        """
        if mode == MODE_SHOCK:
            return max(1, min(self.max_shock, LEVEL_MAX[MODE_SHOCK]))
        return LEVEL_MAX[mode]


def collar_from_subentry(subentry_id: str, title: str, data: dict[str, Any]) -> Collar:
    """Build a Collar from a stored sub-entry, filling defaults for old data."""
    return Collar(
        subentry_id=subentry_id,
        name=title,
        remote_id=str(data[CONF_REMOTE_ID]).upper(),
        channel=int(data[CONF_CHANNEL]),
        shock_enabled=bool(data.get(CONF_SHOCK_ENABLED, DEFAULT_SHOCK_ENABLED)),
        max_shock=int(data.get(CONF_MAX_SHOCK, DEFAULT_MAX_SHOCK)),
        max_hold=float(data.get(CONF_MAX_HOLD, DEFAULT_MAX_HOLD)),
    )


class Hub:
    """One transmitter and the collars under it."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.node: str = entry.data[CONF_NODE]
        self.esphome_entry_id: str | None = entry.data.get(CONF_ESPHOME_ENTRY)
        self.heard_entity: str | None = None     # found in async_start()
        # subentry_id -> Collar
        self.collars: dict[str, Collar] = {
            sid: collar_from_subentry(sid, sub.title, dict(sub.data))
            for sid, sub in entry.subentries.items()
            if sub.subentry_type == SUBENTRY_COLLAR
        }
        # The collar that was sent to most recently, for "Stop" with no target.
        self.last_collar_id: str | None = None
        self._unsub_heard = None
        # "Auto-add from remote" flows currently listening. Each is a Future that
        # gets (remote_id, channel) from the next packet the firmware hears.
        self._remote_waiters: list[asyncio.Future[tuple[str, int]]] = []

    # ------------------------------------------------------------------------
    #  Lifecycle
    # ------------------------------------------------------------------------
    @callback
    def async_start(self) -> None:
        """Start listening to the firmware's learn-mode feed.

        The "Heard packet" sensor is looked up fresh each time (by its name,
        among the ESPHome device's entities), so it is found even if the
        firmware was updated after this transmitter was added.
        """
        self.heard_entity = self._find_heard_entity()
        if self.heard_entity is None:
            _LOGGER.info(
                "Learn mode is off: no '%s' sensor on the transmitter "
                "(needs jugbow firmware 2.0 or newer)",
                HEARD_SENSOR_NAME,
            )
            return
        if self.heard_entity:
            self._unsub_heard = async_track_state_change_event(
                self.hass, [self.heard_entity], self._async_heard_changed
            )

    @callback
    def _find_heard_entity(self) -> str | None:
        """Entity ID of the firmware's "Heard packet" sensor, if it has one."""
        if not self.esphome_entry_id:
            return None
        for ent in er.async_entries_for_config_entry(
            er.async_get(self.hass), self.esphome_entry_id
        ):
            name = ent.original_name or ""
            if name == HEARD_SENSOR_NAME or ent.unique_id.endswith("heard_packet"):
                return ent.entity_id
        return None

    @callback
    def async_stop_listening(self) -> None:
        """Undo async_start (called when the entry unloads)."""
        if self._unsub_heard:
            self._unsub_heard()
            self._unsub_heard = None

    # ------------------------------------------------------------------------
    #  Talking to the firmware
    # ------------------------------------------------------------------------
    def _fw_service(self, action: str) -> str:
        """Service name HA gave the firmware's API action, e.g. jugbow_transmitter_send."""
        return f"{self.node}_{action}"

    async def _async_call_fw(self, action: str, data: dict[str, Any]) -> None:
        """Call one firmware API action, with a readable error if it's missing."""
        service = self._fw_service(action)
        if not self.hass.services.has_service("esphome", service):
            # Either the transmitter is offline / not set up in ESPHome, or it
            # still runs the old (pre-2.0) firmware without these actions.
            raise HomeAssistantError(
                f"The transmitter isn't reachable (no esphome.{service} action). "
                "Check that it is online and running jugbow firmware 2.0 or newer."
            )
        await self.hass.services.async_call("esphome", service, data, blocking=True)

    # ------------------------------------------------------------------------
    #  The three things the UI can do: press, release, stop
    # ------------------------------------------------------------------------
    def get_collar(self, subentry_id: str) -> Collar:
        """Look a collar up, or explain why it can't be used."""
        collar = self.collars.get(subentry_id)
        if collar is None:
            raise ServiceValidationError("That collar no longer exists.")
        return collar

    async def async_press(
        self,
        subentry_id: str,
        mode: str,
        level: int | None = None,
        hold: bool = False,
    ) -> None:
        """A command button went DOWN.

        Sends the command right away. If `hold` is true the firmware keeps
        re-sending it at the remote's own repeat rate until async_release()
        (button up) — or until this collar's Max hold time runs out, whichever
        comes first. A quick tap = press + release before the first repeat =
        exactly one packet, just like the real remote.
        """
        collar = self.get_collar(subentry_id)
        if mode not in MODES:
            raise ServiceValidationError(f"Unknown mode '{mode}'.")

        # ---- Safety limits: checked HERE, per collar -------------------------
        if mode == MODE_SHOCK and not collar.shock_enabled:
            raise ServiceValidationError(
                f"Shock is turned off for {collar.name}. "
                "Turn it on in the collar's settings on the integration page."
            )
        if level is None:
            level = collar.levels.get(mode, 1)       # the level the dial shows
        level = max(1, min(int(level), collar.level_cap(mode)))
        hold_s = collar.max_hold if hold else 0.0    # 0 = send once, no repeat

        await self._async_call_fw(
            FW_SEND,
            {
                "remote_id": collar.remote_id,
                "channel": collar.channel,
                "mode": mode,
                "level": level,
                "hold_seconds": hold_s,
            },
        )
        self._async_record_sent(collar, f"{mode.capitalize()} {level}")

    async def async_release(self, subentry_id: str | None = None) -> None:
        """A command button went UP: stop repeating (nothing else is sent)."""
        await self._async_call_fw(FW_RELEASE, {})

    async def async_stop(self, subentry_id: str | None = None) -> None:
        """STOP: cancel any repeat and interrupt the collar with a Beep 1.

        The collar drops whatever it's doing when a new packet arrives, so a
        short beep is the quickest way to end a vibrate or shock early.
        """
        target_id = subentry_id or self.last_collar_id
        if target_id is None or target_id not in self.collars:
            # Nothing sent yet: just make sure nothing is repeating.
            await self._async_call_fw(FW_RELEASE, {})
            return
        collar = self.collars[target_id]
        await self._async_call_fw(
            FW_STOP, {"remote_id": collar.remote_id, "channel": collar.channel}
        )
        self._async_record_sent(collar, "Stop")

    @callback
    def _async_record_sent(self, collar: Collar, text: str) -> None:
        """Remember what went out, tell the collar's entities and the bus."""
        collar.last_sent = text
        collar.last_sent_at = dt_util.utcnow()
        self.last_collar_id = collar.subentry_id
        async_dispatcher_send(self.hass, SIGNAL_COLLAR_UPDATED.format(collar.subentry_id))
        self.hass.bus.async_fire(
            EVENT_SENT,
            {"collar": collar.name, "subentry_id": collar.subentry_id, "command": text},
        )

    # ------------------------------------------------------------------------
    #  "Auto-add from remote": wait for the next press
    # ------------------------------------------------------------------------
    @property
    def can_hear(self) -> bool:
        """True if the firmware has a "Heard packet" sensor we are watching."""
        return self._unsub_heard is not None

    async def async_wait_for_remote(self, timeout: float) -> tuple[str, int] | None:
        """Wait up to `timeout` seconds for any remote to be pressed nearby.

        Returns (remote_id, channel) of the first packet heard, or None if
        nothing was heard in time. While a flow is waiting, the automatic
        "Discovered" offer is held back so the same press doesn't show up
        twice (once in the dialog, once as a Discovered card).
        """
        fut: asyncio.Future[tuple[str, int]] = self.hass.loop.create_future()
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
    def _async_heard_changed(self, event: Event[EventStateChangedData]) -> None:
        """The firmware heard a remote. Offer it if it's a collar we don't know.

        The firmware's "Heard packet" sensor reads
            REMOTEID|channel|mode|level|counter     e.g. 1A2B3C4D|1|beep|3|17
        (the counter makes every press a new state, even repeats).
        """
        new_state = event.data["new_state"]
        if new_state is None or new_state.state in ("", "unknown", "unavailable"):
            return
        parts = new_state.state.split("|")
        if len(parts) < 2:
            return
        remote_id = parts[0].strip().upper()
        try:
            channel = int(parts[1])
        except ValueError:
            return
        if len(remote_id) != 8 or any(c not in "0123456789ABCDEF" for c in remote_id):
            return

        # A "Auto-add from remote" dialog is listening: give it this press (known
        # collar or not; the dialog says so) and skip the Discovered offer.
        if self._remote_waiters:
            for fut in self._remote_waiters:
                if not fut.done():
                    fut.set_result((remote_id, channel))
            return

        # Already a collar under ANY transmitter? Then nothing to offer.
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            for sub in entry.subentries.values():
                if (
                    str(sub.data.get(CONF_REMOTE_ID, "")).upper() == remote_id
                    and int(sub.data.get(CONF_CHANNEL, 0)) == channel
                ):
                    return

        # Start (or re-surface) a discovery flow. HA collapses duplicates by the
        # flow's unique ID, and if the user pressed "Ignore" once, it stays
        # ignored.
        _LOGGER.debug("Offering newly heard collar %s ch%s", remote_id, channel)
        self.hass.async_create_task(
            self.hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": SOURCE_INTEGRATION_DISCOVERY},
                data={
                    CONF_REMOTE_ID: remote_id,
                    CONF_CHANNEL: channel,
                    "transmitter_entry_id": self.entry.entry_id,
                },
            )
        )
