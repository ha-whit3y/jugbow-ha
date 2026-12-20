"""Jugbow Dog Collar Remote — control Jugbow DT-612 training collars from Home Assistant.

How the pieces fit:

    Transmitter  = this integration's config entry. It points at the ESPHome
                   device ("Jugbow Transmitter") that owns the CC1101 radio.
    Collar       = a sub-entry under the transmitter: a name, the remote ID
                   and channel the collar obeys, and its own safety limits.
    Hub          = hub.py; the one place that enforces the limits and calls
                   the firmware.
    Card         = frontend/jugbow-remote-card.js, served by this integration
                   and added to the dashboard as  type: custom:jugbow-remote-card

This file sets an entry up, registers the jugbow.press / release / stop
services, and serves the card's JavaScript.
"""

from __future__ import annotations

import logging
from pathlib import Path

import voluptuous as vol
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_COLLAR,
    ATTR_HOLD,
    ATTR_LEVEL,
    ATTR_MODE,
    DOMAIN,
    MODES,
    SERVICE_PRESS,
    SERVICE_RELEASE,
    SERVICE_STOP,
    VERSION,
)
from .hub import Hub

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BUTTON, Platform.NUMBER, Platform.SENSOR]

# This integration is set up only from the UI (config entries).
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type JugbowConfigEntry = ConfigEntry[Hub]

# Where the card's JavaScript is served from. The ?v= suffix changes with each
# release so browsers fetch the new card instead of a cached old one.
CARD_URL_BASE = f"/{DOMAIN}_static"
CARD_FILE = "jugbow-remote-card.js"
CARD_URL = f"{CARD_URL_BASE}/{CARD_FILE}?v={VERSION}"

# ---- Service schemas ---------------------------------------------------------
# `collar` is the collar's DEVICE ID (each collar shows up as its own device).
_COLLAR_ONLY = vol.Schema({vol.Required(ATTR_COLLAR): cv.string})
_PRESS_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_COLLAR): cv.string,
        vol.Required(ATTR_MODE): vol.In(MODES),
        vol.Optional(ATTR_LEVEL): vol.All(vol.Coerce(int), vol.Range(min=1, max=99)),
        vol.Optional(ATTR_HOLD, default=False): cv.boolean,
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """One-time setup: serve the card and register the services."""
    # ---- The card ---------------------------------------------------------
    # Served from this integration's frontend/ folder and loaded on every
    # dashboard, so "type: custom:jugbow-remote-card" just works — no manual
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
        hub, subentry_id = _resolve_collar(hass, call.data[ATTR_COLLAR])
        await hub.async_press(
            subentry_id,
            call.data[ATTR_MODE],
            call.data.get(ATTR_LEVEL),
            call.data[ATTR_HOLD],
        )

    async def _release(call: ServiceCall) -> None:
        hub, subentry_id = _resolve_collar(hass, call.data[ATTR_COLLAR])
        await hub.async_release(subentry_id)

    async def _stop(call: ServiceCall) -> None:
        hub, subentry_id = _resolve_collar(hass, call.data[ATTR_COLLAR])
        await hub.async_stop(subentry_id)

    hass.services.async_register(DOMAIN, SERVICE_PRESS, _press, schema=_PRESS_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_RELEASE, _release, schema=_COLLAR_ONLY)
    hass.services.async_register(DOMAIN, SERVICE_STOP, _stop, schema=_COLLAR_ONLY)
    return True


@callback
def _resolve_collar(hass: HomeAssistant, device_id: str) -> tuple[Hub, str]:
    """Turn a collar's device ID into (its transmitter's Hub, its sub-entry ID)."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        raise ServiceValidationError(f"No device with ID {device_id}.")
    subentry_id = next(
        (ident[1] for ident in device.identifiers if ident[0] == DOMAIN), None
    )
    for entry_id in device.config_entries:
        entry = hass.config_entries.async_get_entry(entry_id)
        if (
            entry is not None
            and entry.domain == DOMAIN
            and entry.state is ConfigEntryState.LOADED
            and subentry_id in entry.runtime_data.collars
        ):
            return entry.runtime_data, subentry_id
    raise ServiceValidationError("That device is not a Jugbow collar (or it isn't loaded).")


async def async_setup_entry(hass: HomeAssistant, entry: JugbowConfigEntry) -> bool:
    """Set up one transmitter and all its collars."""
    hub = Hub(hass, entry)
    entry.runtime_data = hub

    # The transmitter itself, as a device that the collars hang off.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Jugbow HA",
        model="ESP32 + CC1101 transmitter",
        sw_version=VERSION,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    hub.async_start()

    # Adding, editing or removing a collar changes the entry's sub-entries;
    # reloading rebuilds the collars and their entities from scratch.
    entry.async_on_unload(entry.add_update_listener(_async_reload_on_change))
    return True


async def _async_reload_on_change(hass: HomeAssistant, entry: JugbowConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: JugbowConfigEntry) -> bool:
    """Tear one transmitter down."""
    entry.runtime_data.async_stop_listening()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: JugbowConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Allow deleting a stale collar device from its device page."""
    return not any(
        ident[0] == DOMAIN and ident[1] in entry.runtime_data.collars
        for ident in device.identifiers
    )
