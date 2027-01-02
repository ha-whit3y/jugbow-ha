"""Dog Collar Remote — control dog training collars from Home Assistant.

How the pieces fit:

    Two config entries, which are two groups on the integration page:

    Physical transmitters   one device per ESP32 running this project's
                            firmware (with a CC1101 or SX127x radio). Each
                            links to its own device in the ESPHome integration.
    Virtual transmitters    one device per handheld remote being reproduced
                            (its model, models.py, and its remote ID), with its
                            COLLARS as child devices: a channel each, and their
                            own safety limits.
                            ANY physical transmitter can send for ANY virtual one.
    Store        = store.py; what the two entries keep.
    Models       = models.py: what each kind of remote is called and can do.
    Hub          = hub.py; the one place that enforces the limits, picks the
                   transmitter and calls the firmware.
    Card         = frontend/dog-collar-remote-card.js, served by this integration
                   and added to the dashboard as  type: custom:dog-collar-remote-card

Coming from 3.0, or from the old "jugbow" integration (2.3.1 and older)?
migrate.py and legacy.py move the setup over.

This file sets the entries up, registers the
dog_collar_remote.press / release / stop services, and serves the card's JavaScript.
"""

from __future__ import annotations

import logging
from pathlib import Path

import voluptuous as vol
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_COLLAR,
    ATTR_HOLD,
    ATTR_LEVEL,
    ATTR_MODE,
    ATTR_TRANSMITTER,
    CONF_GROUP,
    CONF_REMOTE,
    DOMAIN,
    GROUP_PHYSICAL,
    KIND_COLLARS,
    KIND_REMOTES,
    KIND_TRANSMITTERS,
    MODES,
    STATIC_URL,
    SERVICE_PAIR,
    SERVICE_PRESS,
    SERVICE_RELEASE,
    SERVICE_STOP,
    VERSION,
)
from .hub import Hub
from .migrate import async_clear_subentries, async_migrate, async_start_pending, async_take_over
from .store import remove_item

_LOGGER = logging.getLogger(__name__)

PHYSICAL_PLATFORMS: list[Platform] = [Platform.SENSOR]
VIRTUAL_PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
]

# This integration is set up only from the UI (config entries).
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type DogCollarRemoteConfigEntry = ConfigEntry[Hub]

# Where the card's JavaScript is served from. The ?v= suffix changes with each
# release so browsers fetch the new card instead of a cached old one.
CARD_URL_BASE = STATIC_URL
CARD_FILE = "dog-collar-remote-card.js"
CARD_URL = f"{CARD_URL_BASE}/{CARD_FILE}?v={VERSION}"

# ---- Service schemas ---------------------------------------------------------
# `collar` is the collar's DEVICE ID (each collar shows up as its own device).
# `transmitter` (optional) is a transmitter's DEVICE ID; left out, the hub
# picks one (see hub.py, "Which transmitter sends").
_COLLAR_ONLY = vol.Schema(
    {
        vol.Required(ATTR_COLLAR): cv.string,
        vol.Optional(ATTR_TRANSMITTER): cv.string,
    }
)
_PRESS_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_COLLAR): cv.string,
        vol.Required(ATTR_MODE): vol.In(MODES),
        vol.Optional(ATTR_LEVEL): vol.All(vol.Coerce(int), vol.Range(min=1, max=99)),
        vol.Optional(ATTR_HOLD, default=False): cv.boolean,
        vol.Optional(ATTR_TRANSMITTER): cv.string,
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """One-time setup: the hub, the card and the services."""
    hass.data[DOMAIN] = Hub(hass)          # shared by both groups

    # ---- The card ---------------------------------------------------------
    # Served from this integration's frontend/ folder and loaded on every
    # dashboard, so "type: custom:dog-collar-remote-card" just works — no manual
    # Resources entry. (Skipped only where HA runs without its web UI, e.g.
    # in the unit tests.)
    if getattr(hass, "http", None) is not None:
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    CARD_URL_BASE,
                    str(Path(__file__).parent / "frontend"),
                    cache_headers=False,
                )
            ]
        )
    if "frontend" in hass.config.components:
        add_extra_js_url(hass, CARD_URL)

    # ---- Services ---------------------------------------------------------
    async def _press(call: ServiceCall) -> None:
        hub, item_id = _resolve_collar(hass, call.data[ATTR_COLLAR])
        await hub.async_press(
            item_id,
            call.data[ATTR_MODE],
            call.data.get(ATTR_LEVEL),
            call.data[ATTR_HOLD],
            transmitter_id=_resolve_transmitter(hub, call.data.get(ATTR_TRANSMITTER)),
        )

    async def _release(call: ServiceCall) -> None:
        hub, item_id = _resolve_collar(hass, call.data[ATTR_COLLAR])
        await hub.async_release(
            item_id, _resolve_transmitter(hub, call.data.get(ATTR_TRANSMITTER))
        )

    async def _stop(call: ServiceCall) -> None:
        hub, item_id = _resolve_collar(hass, call.data[ATTR_COLLAR])
        await hub.async_stop(
            item_id, _resolve_transmitter(hub, call.data.get(ATTR_TRANSMITTER))
        )

    hass.services.async_register(DOMAIN, SERVICE_PRESS, _press, schema=_PRESS_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_RELEASE, _release, schema=_COLLAR_ONLY)
    async def _pair(call: ServiceCall) -> None:
        hub, item_id = _resolve_collar(hass, call.data[ATTR_COLLAR])
        await hub.async_pair(
            item_id, _resolve_transmitter(hub, call.data.get(ATTR_TRANSMITTER))
        )

    hass.services.async_register(DOMAIN, SERVICE_STOP, _stop, schema=_COLLAR_ONLY)
    hass.services.async_register(DOMAIN, SERVICE_PAIR, _pair, schema=_COLLAR_ONLY)
    return True


@callback
def _own_identifier(hass: HomeAssistant, device_id: str) -> str | None:
    """A device's identifier in this integration (= the ID of the item it stands for)."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        raise ServiceValidationError(f"No device with ID {device_id}.")
    return next((i[1] for i in device.identifiers if i[0] == DOMAIN), None)


@callback
def _resolve_collar(hass: HomeAssistant, device_id: str) -> tuple[Hub, str]:
    """Turn a collar's device ID into (the Hub, the collar's item ID)."""
    hub: Hub = hass.data[DOMAIN]
    item_id = _own_identifier(hass, device_id)
    if item_id not in hub.collars:
        raise ServiceValidationError("That device is not one of your collars (or it isn't loaded).")
    return hub, item_id


@callback
def _resolve_transmitter(hub: Hub, device_id: str | None) -> str | None:
    """Turn a transmitter's device ID into its item ID (None = let the hub pick)."""
    if not device_id:
        return None
    item_id = _own_identifier(hub.hass, device_id)
    if item_id not in hub.transmitters:
        raise ServiceValidationError("That device is not one of your physical transmitters.")
    return item_id


# =============================================================================
#  Set-up / unload
# =============================================================================
async def async_migrate_entry(hass: HomeAssistant, entry: DogCollarRemoteConfigEntry) -> bool:
    """Bring an entry made by an older version up to date."""
    return await async_migrate(hass, entry)


async def async_setup_entry(hass: HomeAssistant, entry: DogCollarRemoteConfigEntry) -> bool:
    """Set up one of the two groups: its devices, then their entities."""
    hub: Hub = hass.data[DOMAIN]
    entry.runtime_data = hub
    if entry.data[CONF_GROUP] == GROUP_PHYSICAL:
        async_take_over(hass, entry)
        hub.async_load_physical(entry)
        _make_transmitter_devices(hass, entry, hub)
        await hass.config_entries.async_forward_entry_setups(entry, PHYSICAL_PLATFORMS)
        hub.async_start()
    else:
        async_clear_subentries(hass, entry)
        hub.async_load_virtual(entry)
        _make_remote_devices(hass, entry, hub)
        await hass.config_entries.async_forward_entry_setups(entry, VIRTUAL_PLATFORMS)
        async_start_pending(hass, entry)
    return True


@callback
def _make_transmitter_devices(hass: HomeAssistant, entry: ConfigEntry, hub: Hub) -> None:
    """A device per physical transmitter, linked to its ESPHome device.

    hub.async_start() adds the radio chip to the model.
    """
    dev_reg = dr.async_get(hass)
    for tx in hub.transmitters.values():
        es_devices = (
            dr.async_entries_for_config_entry(dev_reg, tx.esphome_entry_id)
            if tx.esphome_entry_id
            else []
        )
        # An ESPHome entry's main device (sub-devices hang off it).
        es_device = next((d for d in es_devices if d.via_device_id is None), None)
        tx.esphome_device_id = es_device.id if es_device else None
        device = dev_reg.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, tx.item_id)},
            name=tx.name,
            manufacturer="Dog Collar Remote",
            model=f"ESP32 + {tx.radio_chip} transmitter" if tx.radio_chip else "ESP32 transmitter",
            sw_version=None,          # (3.1 put the integration's version here: misleading)
            # "Visit" on the device page opens the ESPHome device, and so does
            # "Connected via".
            configuration_url=(
                f"homeassistant://config/devices/device/{es_device.id}" if es_device else None
            ),
            via_device_id=es_device.id if es_device else None,
        )
        tx.device_id = device.id
        tx.name = device.name_by_user or tx.name


@callback
def _make_remote_devices(hass: HomeAssistant, entry: ConfigEntry, hub: Hub) -> None:
    """A device per virtual transmitter, and its collars as child devices."""
    dev_reg = dr.async_get(hass)
    for remote in hub.remotes.values():
        device = dev_reg.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, remote.item_id)},
            name=remote.name,
            manufacturer=remote.model.maker,
            model=remote.model.number,
            serial_number=remote.remote_id,
            sw_version=None,
        )
        remote.device_id = device.id
        remote.name = device.name_by_user or remote.name
    existing = {
        next(iter(d.identifiers)): d
        for d in dr.async_child_entries_for_config_entry(dev_reg, entry.entry_id)
        if d.identifiers
    }
    for collar in hub.collars.values():
        # Programmed to another virtual transmitter? HA can't move a child device
        # to another parent, so it is made again. HA gives it its old ID, name
        # and area back, and its entities theirs; labels are put back here.
        old = existing.get((DOMAIN, collar.item_id))
        moved = old is not None and old.parent_device_id != collar.remote.device_id
        if moved:
            dev_reg.async_remove_device(old.id)
        # An existing full device (3.0) is turned into a child, keeping its ID.
        child = dev_reg.async_get_or_create_child(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, collar.item_id)},
            name=collar.name,
            parent_device_id=collar.remote.device_id,
        )
        if moved:
            dev_reg.async_update_child_device(
                child.id, area_id=old.area_id, name_by_user=old.name_by_user, labels=old.labels
            )
            child = dev_reg.async_get(child.id)
        collar.device_id = child.id
        collar.name = child.name_by_user or collar.name


async def async_unload_entry(hass: HomeAssistant, entry: DogCollarRemoteConfigEntry) -> bool:
    """Take one of the two groups down. Anything being held is released first."""
    hub = entry.runtime_data
    physical = entry.data[CONF_GROUP] == GROUP_PHYSICAL
    if not await hass.config_entries.async_unload_platforms(
        entry, PHYSICAL_PLATFORMS if physical else VIRTUAL_PLATFORMS
    ):
        return False
    if physical:
        await hub.async_unload_physical()
    else:
        await hub.async_unload_virtual()
    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: DogCollarRemoteConfigEntry, device: dr.AnyDeviceEntry
) -> bool:
    """"Delete" on a device: a transmitter, a collar, or a remote without collars."""
    hub: Hub = hass.data[DOMAIN]
    for item_id in [i[1] for i in device.identifiers if i[0] == DOMAIN]:
        if item_id in entry.data.get(KIND_REMOTES, {}):
            # (From the stored setup: the group may not be loaded.)
            if names := [
                c[CONF_NAME]
                for c in entry.data.get(KIND_COLLARS, {}).values()
                if c[CONF_REMOTE] == item_id
            ]:
                raise HomeAssistantError(
                    f"This virtual transmitter still has collars ({', '.join(sorted(names))}). "
                    "Delete those first."
                )
            remove_item(hass, KIND_REMOTES, item_id)
            hub.remotes.pop(item_id, None)
        elif item_id in entry.data.get(KIND_COLLARS, {}):
            await hub.async_forget_collar(item_id)
            remove_item(hass, KIND_COLLARS, item_id)
        elif item_id in entry.data.get(KIND_TRANSMITTERS, {}):
            await hub.async_forget_transmitter(item_id)
            remove_item(hass, KIND_TRANSMITTERS, item_id)
    return True
