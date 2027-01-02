"""Config flow: every way to add something.

There are up to two config entries (groups): "Physical transmitters" and
"Virtual transmitters" (store.py). Each is made when the first thing goes into
it. After that, adding something puts it into the existing group, and the dialog
ends with a message instead of a new entry.

The "Add device" button (async_step_user) opens a menu:

  Auto-add from remote   (learn)  the easy way: listens on every physical
                         transmitter for up to a minute while you press a button
                         on the collar's remote, then asks for a name and limits.
                         Adds the collar, and its virtual transmitter if new.
  Physical transmitter   pick an ESPHome device running our firmware
  Virtual transmitter    choose the model of the remote and type its remote ID.
                         Left empty, a new ID is made up; collars can then be
                         programmed to it.
  Collar                 choose its virtual transmitter (or make a new one, with
                         any ID), channel, name and limits; then, if you like,
                         program a physical collar to it
  Pair                   program a physical collar to a collar that is already
                         set up, to its current ID and channel or to others

With nothing set up yet it goes straight to the first physical transmitter, or,
if the old "jugbow" integration is there, offers to move that over.

Discovered (async_step_integration_discovery): the same as auto-add, when a
remote we don't know is heard at any other time.

Changing things afterwards is done on each device's page (entities, rename,
delete), not here.
"""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass, field
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_IMPORT,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import selector

from .const import (
    CONF_CHANNEL,
    CONF_ESPHOME_ENTRY,
    CONF_GROUP,
    CONF_MAX_HOLD,
    CONF_MAX_SHOCK,
    CONF_MODEL,
    CONF_NODE,
    CONF_PENDING,
    CONF_REMOTE,
    CONF_REMOTE_ID,
    CONF_SHOCK_ENABLED,
    DEFAULT_MAX_HOLD,
    DEFAULT_MAX_SHOCK,
    DEFAULT_SHOCK_ENABLED,
    DOMAIN,
    FW_SEND,
    GROUP_PHYSICAL,
    GROUP_TITLES,
    GROUP_VIRTUAL,
    HOLD_LIMIT_CEILING,
    KIND_COLLARS,
    KIND_REMOTES,
    KIND_TRANSMITTERS,
    LEARN_TIMEOUT,
    SHOCK_CEILING,
)
from .legacy import async_remove_legacy, legacy_items
from .models import (
    MAX_CHANNEL,
    MODELS,
    RemoteModel,
    normalize_remote_id,
    offer_id,
    pair_picture,
    random_remote_id,
)
from .store import (
    add_items,
    async_remove_item_device,
    collar_on,
    find_remote,
    group_entry,
    heard_collar,
    items,
    remove_item,
)

# ESPHome stores the device's node name under this key in its config entry.
_ESPHOME_DEVICE_NAME = "device_name"


# =============================================================================
#  Helpers
# =============================================================================
@callback
def esphome_candidates(hass: HomeAssistant) -> dict[str, tuple[str, str, bool]]:
    """Every loaded ESPHome device that isn't a transmitter yet.

    entry_id -> (title, node name with "_", firmware has our send action)
    """
    used = {d.get(CONF_ESPHOME_ENTRY) for d in items(hass, KIND_TRANSMITTERS).values()}
    out: dict[str, tuple[str, str, bool]] = {}
    for es_entry in hass.config_entries.async_entries("esphome"):
        raw = es_entry.data.get(_ESPHOME_DEVICE_NAME)
        if not raw or es_entry.state is not ConfigEntryState.LOADED or es_entry.entry_id in used:
            continue
        node = str(raw).replace("-", "_")
        has_fw = hass.services.has_service("esphome", f"{node}_{FW_SEND}")
        out[es_entry.entry_id] = (es_entry.title, node, has_fw)
    return out


def esphome_picker_schema(candidates: dict[str, tuple[str, str, bool]]) -> vol.Schema:
    """A list to pick the transmitter's ESPHome device from.

    Order: devices that already run our firmware first, then ones with
    "collar" or "jugbow" in their name (likely a transmitter before its firmware update),
    then the rest alphabetically. The first is preselected.
    """
    ordered = sorted(
        candidates.items(),
        key=lambda kv: (
            not kv[1][2],
            not any(w in f"{kv[1][0]} {kv[1][1]}".lower() for w in ("collar", "jugbow")),
            kv[1][0].lower(),
        ),
    )
    options = [
        selector.SelectOptionDict(
            value=eid,
            label=title if has_fw else f"{title} (no Dog Collar Remote firmware yet)",
        )
        for eid, (title, _node, has_fw) in ordered
    ]
    return vol.Schema(
        {
            vol.Required(CONF_ESPHOME_ENTRY, default=ordered[0][0]): selector.SelectSelector(
                selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.LIST)
            )
        }
    )


def new_id() -> str:
    """ID of a new item (see store.py)."""
    return secrets.token_hex(8)


@callback
def remote_name(hass: HomeAssistant, model: RemoteModel, remote_id: str) -> str:
    """A new remote is called after its model; a second one of it gets its ID too."""
    taken = {d[CONF_NAME] for d in items(hass, KIND_REMOTES).values()}
    return f"{model.name} ({remote_id})" if model.name in taken else model.name


def _limits_schema(defaults: dict[str, Any]) -> dict:
    """The three safety-limit fields, with `defaults` pre-filled."""
    return {
        vol.Required(
            CONF_SHOCK_ENABLED,
            default=defaults.get(CONF_SHOCK_ENABLED, DEFAULT_SHOCK_ENABLED),
        ): selector.BooleanSelector(),
        vol.Required(
            CONF_MAX_SHOCK, default=defaults.get(CONF_MAX_SHOCK, DEFAULT_MAX_SHOCK)
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=1, max=SHOCK_CEILING, step=1,
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
        vol.Required(
            CONF_MAX_HOLD, default=defaults.get(CONF_MAX_HOLD, DEFAULT_MAX_HOLD)
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0, max=HOLD_LIMIT_CEILING, step=0.5,
                unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX,
            )
        ),
    }


def _collar_data(user_input: dict[str, Any], remote: str, channel: int) -> dict[str, Any]:
    """A collar's stored data, with proper types (the number selector returns floats)."""
    return {
        CONF_NAME: user_input[CONF_NAME].strip() or f"Collar {channel}",
        CONF_REMOTE: remote,
        CONF_CHANNEL: channel,
        CONF_SHOCK_ENABLED: bool(user_input[CONF_SHOCK_ENABLED]),
        CONF_MAX_SHOCK: int(user_input[CONF_MAX_SHOCK]),
        CONF_MAX_HOLD: float(user_input[CONF_MAX_HOLD]),
    }


def _name_and_limits_schema(channel: int, values: dict[str, Any] | None = None) -> vol.Schema:
    """Name (pre-filled "Collar <channel>") + the safety limits, defaults."""
    return vol.Schema(
        {vol.Required(CONF_NAME, default=f"Collar {channel}"): selector.TextSelector()}
        | _limits_schema(values or {})
    )


# In the lists of virtual transmitters: "new:<model key>" = make a new one.
_NEW = "new:"
# Form fields that aren't stored.
_COLLAR = "collar"
_TRANSMITTER = "transmitter"


@dataclass
class _Target:
    """The collar being programmed, and to what."""

    collar: str                 # item ID
    name: str
    model: RemoteModel
    remote: str                 # item ID of the virtual transmitter
    remote_id: str
    channel: int
    transmitter: str | None = None            # item ID: the one that sends
    reprogram: bool = False                   # change an existing collar afterwards
    new_items: dict[str, Any] = field(default_factory=dict)   # to store then

    def placeholders(self) -> dict[str, str]:
        steps = ("Take the collar off the dog and keep it near the transmitter.", *self.model.pair_steps)
        return {
            "name": self.name,
            "model": self.model.full_name,
            "remote_id": self.remote_id,
            "channel": str(self.channel),
            # A Markdown picture: an animation of the steps below it.
            "picture": f"![Animation of the steps below]({pair_picture(self.model)})",
            "steps": "\n".join(f"{n}. {step}" for n, step in enumerate(steps, 1)),
            "last_step": str(len(steps) + 1),
            "tip": self.model.pair_tip,
            "max": str(self.model.channels),
        }


class DogCollarRemoteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Adds transmitters, remotes and collars."""

    VERSION = 2          # 1 = one entry with sub-entries (3.0); see migrate.py

    def __init__(self) -> None:
        self._moving: dict[str, Any] | None = None
        # The remote that was heard: (model key, remote ID, channel), and where.
        self._heard: tuple[str, str, int] | None = None
        self._heard_by = ""
        self._target: _Target | None = None         # the collar being programmed
        self._listen_task: asyncio.Task[tuple[str, str, int] | None] | None = None

    # ------------------------------------------------------------------------
    #  Putting things into their group
    # ------------------------------------------------------------------------
    async def _async_add(
        self, group: str, new: dict[str, dict[str, Any]], name: str
    ) -> ConfigFlowResult:
        """Put items into their group; make the group if this is its first."""
        entry = group_entry(self.hass, group)
        if entry is not None:
            if entry.disabled_by:
                return self.async_abort(
                    reason="group_disabled", description_placeholders={"group": entry.title}
                )
            add_items(self.hass, entry, new)
            return self.async_abort(reason="added", description_placeholders={"name": name})
        # Not `raise_on_progress`: another dialog being open is no reason to stop.
        await self.async_set_unique_id(group, raise_on_progress=False)
        return self.async_create_entry(title=GROUP_TITLES[group], data={CONF_GROUP: group, **new})

    async def _async_add_heard(self, user_input: dict[str, Any]) -> ConfigFlowResult:
        """Add the collar whose remote was heard (and that remote, if it's new)."""
        model_key, remote_id, channel = self._heard
        model = MODELS[model_key]
        new: dict[str, dict[str, Any]] = {}
        remote = find_remote(self.hass, model_key, remote_id)
        if remote is None:
            remote = new_id()
            new[KIND_REMOTES] = {
                remote: {
                    CONF_NAME: remote_name(self.hass, model, remote_id),
                    CONF_MODEL: model_key,
                    CONF_REMOTE_ID: remote_id,
                }
            }
        collar = _collar_data(user_input, remote, channel)
        new[KIND_COLLARS] = {new_id(): collar}
        self._close_offer(model, remote_id, channel)
        return await self._async_add(GROUP_VIRTUAL, new, collar[CONF_NAME])

    @callback
    def _close_offer(self, model: RemoteModel, remote_id: str, channel: int) -> None:
        """This collar is being added: take its Discovered card away, if it has one."""
        offer = offer_id(model, remote_id, channel)
        for flow in self.hass.config_entries.flow.async_progress_by_handler(DOMAIN):
            if flow["flow_id"] != self.flow_id and flow["context"].get("unique_id") == offer:
                self.hass.config_entries.flow.async_abort(flow["flow_id"])

    def _heard_name(self) -> str | None:
        """Name of the collar that the heard remote already belongs to, if any."""
        item_id = heard_collar(self.hass, *self._heard)
        return items(self.hass, KIND_COLLARS)[item_id][CONF_NAME] if item_id else None

    # ------------------------------------------------------------------------
    #  "Add"
    # ------------------------------------------------------------------------
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if group_entry(self.hass, GROUP_PHYSICAL) or group_entry(self.hass, GROUP_VIRTUAL):
            return self.async_show_menu(
                step_id="user", menu_options=["learn", "collar", "pair", "remote", "transmitter"]
            )
        if legacy_items(self.hass):
            return await self.async_step_move_over()
        return await self.async_step_transmitter()

    # ---- ...a physical transmitter ------------------------------------------
    async def async_step_transmitter(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the ESPHome device that is the transmitter."""
        candidates = esphome_candidates(self.hass)
        if not candidates:
            return self.async_abort(
                reason="no_more_esphome" if items(self.hass, KIND_TRANSMITTERS) else "no_esphome_devices"
            )
        # (It may have been added in another dialog meanwhile: ask again.)
        if user_input is not None and user_input[CONF_ESPHOME_ENTRY] in candidates:
            es_entry_id = user_input[CONF_ESPHOME_ENTRY]
            title, node, _ = candidates[es_entry_id]
            data = {CONF_NAME: title, CONF_ESPHOME_ENTRY: es_entry_id, CONF_NODE: node}
            return await self._async_add(
                GROUP_PHYSICAL, {KIND_TRANSMITTERS: {new_id(): data}}, title
            )
        return self.async_show_form(
            step_id="transmitter", data_schema=esphome_picker_schema(candidates)
        )

    # ---- ...a virtual transmitter --------------------------------------------
    async def async_step_remote(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the model of the handheld remote and type its ID."""
        errors: dict[str, str] = {}
        values = user_input or {}
        if user_input is not None:
            model = MODELS[user_input[CONF_MODEL]]
            typed = str(user_input.get(CONF_REMOTE_ID) or "").strip()
            if typed:
                remote_id = normalize_remote_id(typed, model.id_digits)
            else:
                # A remote that exists only here: collars are then programmed to it.
                remote_id = random_remote_id(model)
            if remote_id is None:
                errors[CONF_REMOTE_ID] = "invalid_remote_id"
            elif find_remote(self.hass, model.key, remote_id):
                errors["base"] = "remote_in_use"
            else:
                name = str(user_input.get(CONF_NAME) or "").strip() or remote_name(
                    self.hass, model, remote_id
                )
                data = {CONF_NAME: name, CONF_MODEL: model.key, CONF_REMOTE_ID: remote_id}
                return await self._async_add(GROUP_VIRTUAL, {KIND_REMOTES: {new_id(): data}}, name)

        models = [
            # With every brand it's sold under, so people find theirs.
            selector.SelectOptionDict(value=m.key, label=m.full_name)
            for m in MODELS.values()
        ]
        schema = {
            vol.Required(
                CONF_MODEL, default=values.get(CONF_MODEL, models[0]["value"])
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=models, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_REMOTE_ID, description={"suggested_value": values.get(CONF_REMOTE_ID, "")}
            ): selector.TextSelector(),
            vol.Optional(
                CONF_NAME, description={"suggested_value": values.get(CONF_NAME, "")}
            ): selector.TextSelector(),
        }
        return self.async_show_form(step_id="remote", data_schema=vol.Schema(schema), errors=errors)

    # ---- ...a collar -----------------------------------------------------------
    def _remote_field(
        self, values: dict[str, Any], default: str | None, only: RemoteModel | None = None
    ) -> dict:
        """Choose a virtual transmitter, or a new one; `only` those of one model."""
        options = [
            selector.SelectOptionDict(value=i, label=f"{d[CONF_NAME]} · {d[CONF_REMOTE_ID]}")
            for i, d in sorted(
                items(self.hass, KIND_REMOTES).items(), key=lambda kv: kv[1][CONF_NAME].lower()
            )
            if only is None or d[CONF_MODEL] == only.key
        ]
        options += [
            selector.SelectOptionDict(value=f"{_NEW}{m.key}", label=f"New: {m.full_name}")
            for m in MODELS.values()
            if only is None or m is only
        ]
        known = [o["value"] for o in options]
        chosen = values.get(CONF_REMOTE, default)
        return {
            vol.Required(
                CONF_REMOTE, default=chosen if chosen in known else known[0]
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=options, mode=selector.SelectSelectorMode.DROPDOWN
                )
            ),
            vol.Optional(
                CONF_REMOTE_ID, description={"suggested_value": values.get(CONF_REMOTE_ID, "")}
            ): selector.TextSelector(),
        }

    def _chosen_remote(
        self, user_input: dict[str, Any], errors: dict[str, str]
    ) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
        """What was chosen in _remote_field: (item ID, its data, what has to be stored).

        The last one is empty if it exists already. None (and an error) if it can't be.
        """
        choice = user_input[CONF_REMOTE]
        remotes = items(self.hass, KIND_REMOTES)
        typed = str(user_input.get(CONF_REMOTE_ID) or "").strip()
        if not choice.startswith(_NEW):
            if choice not in remotes:
                errors[CONF_REMOTE] = "remote_gone"
                return None
            if typed and typed.upper() != remotes[choice][CONF_REMOTE_ID]:
                # An ID was typed, but "New: ..." wasn't chosen: don't ignore it.
                errors[CONF_REMOTE_ID] = "id_only_for_new"
                return None
            return choice, remotes[choice], {}
        model = MODELS[choice.removeprefix(_NEW)]
        remote_id = normalize_remote_id(typed, model.id_digits) if typed else random_remote_id(model)
        if remote_id is None:
            errors[CONF_REMOTE_ID] = "invalid_remote_id"
            return None
        if same := find_remote(self.hass, model.key, remote_id):
            return same, remotes[same], {}              # it was there already
        data = {
            CONF_NAME: remote_name(self.hass, model, remote_id),
            CONF_MODEL: model.key,
            CONF_REMOTE_ID: remote_id,
        }
        item_id = new_id()
        return item_id, data, {KIND_REMOTES: {item_id: data}}

    async def _async_store(self, new: dict[str, dict[str, Any]]) -> ConfigFlowResult | None:
        """Put items into the virtual group and carry on with this dialog.

        Returns a result only if that isn't possible. (The group itself can only
        be made by a dialog that then ends, so that is done by another one.)
        """
        if group_entry(self.hass, GROUP_VIRTUAL) is None:
            await self.hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_IMPORT}, data={CONF_GROUP: GROUP_VIRTUAL}
            )
        entry = group_entry(self.hass, GROUP_VIRTUAL)
        if entry is None or entry.disabled_by:
            return self.async_abort(
                reason="group_disabled",
                description_placeholders={"group": GROUP_TITLES[GROUP_VIRTUAL]},
            )
        add_items(self.hass, entry, new)
        return None

    def _channel_field(self, default: int) -> dict:
        return {
            vol.Required(CONF_CHANNEL, default=default): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=MAX_CHANNEL, step=1, mode=selector.NumberSelectorMode.BOX
                )
            )
        }

    async def async_step_collar(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A collar filled in by hand, on an existing or a new virtual transmitter."""
        def free(item_id: str) -> int | None:
            """Its first channel without a collar, of those its real remote has."""
            model = MODELS.get(items(self.hass, KIND_REMOTES)[item_id][CONF_MODEL])
            for c in range(1, (model.channels if model else 1) + 1):
                if not collar_on(self.hass, item_id, c):
                    return c
            return None

        errors: dict[str, str] = {}
        values = user_input or {}
        if user_input is not None and (chosen := self._chosen_remote(user_input, errors)):
            remote_item, remote, new = chosen
            channel = int(user_input[CONF_CHANNEL])
            if collar_on(self.hass, remote_item, channel):
                errors["base"] = "collar_in_use"
            else:
                collar = _collar_data(user_input, remote_item, channel)
                collar_item = new_id()
                if stop := await self._async_store({**new, KIND_COLLARS: {collar_item: collar}}):
                    return stop
                model = MODELS[remote[CONF_MODEL]]
                self._close_offer(model, remote[CONF_REMOTE_ID], channel)
                self._target = _Target(
                    collar_item, collar[CONF_NAME], model, remote_item, remote[CONF_REMOTE_ID], channel
                )
                return await self.async_step_collar_added()

        # Suggest a virtual transmitter that still has a free channel.
        suggest = next((i for i in items(self.hass, KIND_REMOTES) if free(i)), None)
        schema = (
            {vol.Required(CONF_NAME, default=values.get(CONF_NAME, "")): selector.TextSelector()}
            | self._remote_field(values, suggest)
            | self._channel_field(
                int(values.get(CONF_CHANNEL) or (free(suggest) if suggest else None) or 1)
            )
            | _limits_schema(values)
        )
        return self.async_show_form(step_id="collar", data_schema=vol.Schema(schema), errors=errors)

    async def async_step_collar_added(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """It's in the list. Program a physical collar to it now?"""
        return self.async_show_menu(
            step_id="collar_added",
            menu_options=["pair_send", "collar_done"],
            description_placeholders=self._target.placeholders(),
        )

    async def async_step_collar_done(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_abort(
            reason="added", description_placeholders={"name": self._target.name}
        )

    # ---- Programming ("pairing") a physical collar ------------------------------
    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Which of the collars that are set up?"""
        collars = items(self.hass, KIND_COLLARS)
        remotes = items(self.hass, KIND_REMOTES)
        usable = {
            i: c for i, c in collars.items()
            if remotes.get(c[CONF_REMOTE], {}).get(CONF_MODEL) in MODELS
        }
        if not usable:
            return self.async_abort(reason="no_collars")
        if user_input is not None and user_input[_COLLAR] in usable:
            item_id = user_input[_COLLAR]
            collar = usable[item_id]
            remote = remotes[collar[CONF_REMOTE]]
            self._target = _Target(
                item_id, collar[CONF_NAME], MODELS[remote[CONF_MODEL]],
                collar[CONF_REMOTE], remote[CONF_REMOTE_ID], collar[CONF_CHANNEL],
            )
            return await self.async_step_pair_target()
        options = [
            selector.SelectOptionDict(
                value=i, label=f"{c[CONF_NAME]} · {remotes[c[CONF_REMOTE]][CONF_NAME]}"
            )
            for i, c in sorted(usable.items(), key=lambda kv: kv[1][CONF_NAME].lower())
        ]
        return self.async_show_form(
            step_id="pair",
            data_schema=vol.Schema(
                {
                    vol.Required(_COLLAR, default=options[0]["value"]): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options, mode=selector.SelectSelectorMode.LIST
                        )
                    )
                }
            ),
        )

    async def async_step_pair_target(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Program it to what: the same ID and channel (default), or others?"""
        t = self._target
        errors: dict[str, str] = {}
        values = user_input or {}
        if user_input is not None and (chosen := self._chosen_remote(user_input, errors)):
            remote_item, remote, new = chosen
            channel = int(user_input[CONF_CHANNEL])
            if collar_on(self.hass, remote_item, channel, ignore=t.collar):
                errors["base"] = "collar_in_use"
            else:
                # Stored only after the collar has confirmed it.
                t.new_items = new
                t.remote, t.remote_id, t.channel = remote_item, remote[CONF_REMOTE_ID], channel
                t.reprogram = True
                return await self.async_step_pair_send()
        schema = self._remote_field(values, t.remote, t.model) | self._channel_field(
            int(values.get(CONF_CHANNEL) or t.channel)
        )
        return self.async_show_form(
            step_id="pair_target",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders=t.placeholders(),
        )

    async def async_step_pair_send(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The instructions, with a "Pair" button that sends Vibrate."""
        t = self._target
        hub = self.hass.data.get(DOMAIN)
        txs = {i: d[CONF_NAME] for i, d in items(self.hass, KIND_TRANSMITTERS).items()}
        errors: dict[str, str] = {}
        problem = ""
        if user_input is not None and hub is not None:
            t.transmitter = user_input.get(_TRANSMITTER, t.transmitter)
            try:
                await hub.async_send_pairing(
                    t.model, t.remote_id, t.channel,
                    t.transmitter if t.transmitter in hub.transmitters else None,
                )
            except HomeAssistantError as err:
                errors["base"] = "not_sent"
                problem = str(err)
            else:
                return await self.async_step_pair_result()
        schema = {}
        if len(txs) > 1:                                # which ESP32 is nearby?
            schema[
                vol.Required(
                    _TRANSMITTER, default=t.transmitter if t.transmitter in txs else next(iter(txs))
                )
            ] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[selector.SelectOptionDict(value=i, label=n) for i, n in txs.items()],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        return self.async_show_form(
            step_id="pair_send",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders={**t.placeholders(), "problem": problem},
        )

    async def async_step_pair_result(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Only you can tell whether it worked."""
        return self.async_show_menu(
            step_id="pair_result",
            menu_options=["pair_done", "pair_send", "pair_stop"],
            description_placeholders=self._target.placeholders(),
        )

    async def async_step_pair_done(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """It vibrated. From now on HA sends what the collar was programmed to."""
        t = self._target
        if t.reprogram:
            hub = self.hass.data[DOMAIN]
            if t.collar not in hub.collars:
                return self.async_abort(reason="collar_gone")
            if t.new_items and (stop := await self._async_store(t.new_items)):
                return stop
            try:
                await hub.async_reprogram(hub.collars[t.collar], t.remote, t.channel)
            except HomeAssistantError:                  # taken in another dialog meanwhile
                return self.async_abort(reason="channel_taken")
        return self.async_abort(reason="paired", description_placeholders=t.placeholders())

    async def async_step_pair_stop(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        t = self._target
        return self.async_abort(
            reason="not_paired" if t.reprogram else "added_not_paired",
            description_placeholders=t.placeholders(),
        )

    # ---- ...by pressing its remote ("Auto-add from remote") --------------------
    async def async_step_learn(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show a spinner while the hub waits for the next remote press.

        HA calls this step again when the task finishes; then we move on.
        """
        hub = self.hass.data.get(DOMAIN)
        if self._listen_task is None:
            if hub is None or not hub.listening:
                # None, none online, or firmware without the "Heard packet" sensor.
                return self.async_abort(reason="cannot_hear")
            self._listen_task = self.hass.async_create_task(
                hub.async_wait_for_remote(LEARN_TIMEOUT), "dog collar learn from remote"
            )
        if not self._listen_task.done():
            return self.async_show_progress(
                step_id="learn",
                progress_action="listen",
                progress_task=self._listen_task,
                description_placeholders={
                    "transmitter": ", ".join(
                        sorted(t.name for t in hub.listening)
                    ),
                    "seconds": str(LEARN_TIMEOUT),
                },
            )

        # Finished: take the result and clear the task so a retry starts fresh.
        self._heard = self._listen_task.result()
        self._listen_task = None
        return self.async_show_progress_done(
            next_step_id="nothing_heard" if self._heard is None else "found"
        )

    async def async_step_nothing_heard(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Nothing heard in time. Submit = listen again."""
        if user_input is not None:
            return await self.async_step_learn()
        return self.async_show_form(
            step_id="nothing_heard",
            data_schema=vol.Schema({}),
            description_placeholders={"seconds": str(LEARN_TIMEOUT)},
        )

    async def async_step_found(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Heard a remote: name it, set limits, add it as a collar."""
        return await self._async_heard_form("found", user_input)

    async def _async_heard_form(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        model_key, remote_id, channel = self._heard
        placeholders = {
            "model": MODELS[model_key].full_name,
            "remote_id": remote_id,
            "channel": str(channel),
            "transmitter": self._heard_by,
        }
        if existing := self._heard_name():
            return self.async_abort(
                reason="already_learned", description_placeholders={**placeholders, "name": existing}
            )
        if user_input is not None:
            return await self._async_add_heard(user_input)
        return self.async_show_form(
            step_id=step_id,
            data_schema=_name_and_limits_schema(channel),
            description_placeholders=placeholders,
        )

    # ------------------------------------------------------------------------
    #  Discovered: a transmitter heard a remote we don't know
    # ------------------------------------------------------------------------
    async def async_step_integration_discovery(
        self, discovery_info: dict[str, Any]
    ) -> ConfigFlowResult:
        """hub.py heard it: offer it as a new collar."""
        model = MODELS[discovery_info[CONF_MODEL]]
        remote_id = discovery_info[CONF_REMOTE_ID]
        channel = int(discovery_info[CONF_CHANNEL])
        # One offer per remote+channel. If the user pressed Ignore before, HA
        # aborts here and doesn't ask again.
        await self.async_set_unique_id(offer_id(model, remote_id, channel))
        self._abort_if_unique_id_configured()
        self._heard = (model.key, remote_id, channel)
        self._heard_by = discovery_info["heard_by"]
        self.context["title_placeholders"] = {
            "name": f"{model.name} · channel {channel} (remote {remote_id})"
        }
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Name the discovered collar, set its limits, and add it."""
        return await self._async_heard_form("discovery_confirm", user_input)

    # ------------------------------------------------------------------------
    #  Moving an older setup over (migrate.py, legacy.py)
    # ------------------------------------------------------------------------
    async def async_step_move_over(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Found the old "jugbow" integration: show what will be moved, and do it."""
        # The new items' IDs are made here, so build the list only once.
        if self._moving is None:
            self._moving = legacy_items(self.hass)
        if user_input is None:
            def names(kind: str) -> str:
                return ", ".join(sorted(d[CONF_NAME] for d in self._moving[kind].values())) or "-"

            return self.async_show_form(
                step_id="move_over",
                data_schema=vol.Schema({}),
                description_placeholders={
                    "transmitters": names(KIND_TRANSMITTERS),
                    "remotes": names(KIND_REMOTES),
                    "collars": names(KIND_COLLARS),
                },
            )
        await self.async_set_unique_id(GROUP_VIRTUAL, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        # The old entry goes first: it frees the entity IDs for the new entities.
        await async_remove_legacy(self.hass)
        return self.async_create_entry(
            title=GROUP_TITLES[GROUP_VIRTUAL],
            data={
                CONF_GROUP: GROUP_VIRTUAL,
                KIND_REMOTES: self._moving[KIND_REMOTES],
                KIND_COLLARS: self._moving[KIND_COLLARS],
                CONF_PENDING: self._moving[KIND_TRANSMITTERS],
            },
        )

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """The transmitters that were set aside get their own group."""
        if import_data.get(CONF_GROUP) == GROUP_VIRTUAL:
            return await self._async_add(GROUP_VIRTUAL, {}, "")     # (see _async_store)
        # The same ESP32 may have been added by hand meanwhile. Keep the old
        # item: its device and entity are the ones in use.
        again = {d.get(CONF_ESPHOME_ENTRY) for d in import_data[KIND_TRANSMITTERS].values()}
        for item_id, data in items(self.hass, KIND_TRANSMITTERS).items():
            if data.get(CONF_ESPHOME_ENTRY) in again and item_id not in import_data[KIND_TRANSMITTERS]:
                remove_item(self.hass, KIND_TRANSMITTERS, item_id)
                async_remove_item_device(self.hass, item_id)
        return await self._async_add(GROUP_PHYSICAL, import_data, "")
