"""Constants for the Jugbow Dog Collar Remote integration.

Everything that more than one file needs lives here, so a value (a command
byte, a limit, a config key) is only ever written down once.
"""

from __future__ import annotations

from typing import Final

# -----------------------------------------------------------------------------
#  Identity
# -----------------------------------------------------------------------------
DOMAIN: Final = "jugbow"            # folder name, service prefix, entity platform
VERSION: Final = "2.1.1"            # keep in step with manifest.json

# The one kind of sub-entry this integration has: a collar under a transmitter.
SUBENTRY_COLLAR: Final = "collar"
# A second sub-entry type, only so the integration page gets a
# "Auto-add from remote" button next to "Add collar". Its flow never creates a
# "learn" sub-entry: it adds a normal collar sub-entry and finishes.
SUBENTRY_LEARN: Final = "learn"
# How long "Auto-add from remote" listens for a press before giving up.
LEARN_TIMEOUT: Final = 60

# -----------------------------------------------------------------------------
#  Transmitter (main config entry) data keys
# -----------------------------------------------------------------------------
# The ESPHome node name of the transmitter, with "-" turned into "_", e.g.
# "jugbow_transmitter". HA registers the firmware's API actions as
# esphome.<node>_<action>, so this is all we need to talk to it.
CONF_NODE: Final = "esphome_node"
# Config entry ID of the transmitter in the ESPHome integration. Used to find
# the firmware's "Heard packet" sensor (learn mode feed) at every start-up, so
# it is picked up even if the firmware is updated after this is set up.
CONF_ESPHOME_ENTRY: Final = "esphome_entry_id"

# Name of the firmware's learn-mode text sensor, as the ESPHome YAML names it.
HEARD_SENSOR_NAME: Final = "Heard packet"

# -----------------------------------------------------------------------------
#  Collar (sub-entry) data keys
# -----------------------------------------------------------------------------
CONF_REMOTE_ID: Final = "remote_id"         # "1A2B3C4D": 8 hex digits, upper case
CONF_CHANNEL: Final = "channel"             # 1 or 2 on the DT-612 (1..8 allowed)
CONF_SHOCK_ENABLED: Final = "shock_enabled" # per-collar master arm for shock
CONF_MAX_SHOCK: Final = "max_shock"         # highest shock level ever sent
CONF_MAX_HOLD: Final = "max_hold"           # longest a held button may repeat, s

# Defaults a NEW collar starts with. Deliberately cautious: shock off, a low
# cap, and holds limited to 8 s. Each collar's own settings override these.
DEFAULT_SHOCK_ENABLED: Final = False
DEFAULT_MAX_SHOCK: Final = 30
DEFAULT_MAX_HOLD: Final = 8.0

# -----------------------------------------------------------------------------
#  Protocol facts (reverse engineered from the DT-612 remote)
# -----------------------------------------------------------------------------
# The three commands, their names as the firmware expects them, and the level
# range the collar accepts for each. The firmware enforces these ranges too, as
# a last safety net.
MODE_BEEP: Final = "beep"
MODE_VIBRATE: Final = "vibrate"
MODE_SHOCK: Final = "shock"
MODES: Final = (MODE_BEEP, MODE_VIBRATE, MODE_SHOCK)

LEVEL_MAX: Final = {MODE_BEEP: 8, MODE_VIBRATE: 16, MODE_SHOCK: 99}

# Upper bound for the per-collar hold limit the UI offers, seconds.
HOLD_LIMIT_CEILING: Final = 30.0

# -----------------------------------------------------------------------------
#  Services this integration registers (jugbow.<name>)
# -----------------------------------------------------------------------------
SERVICE_PRESS: Final = "press"      # button down: send now, keep repeating if held
SERVICE_RELEASE: Final = "release"  # button up: stop repeating
SERVICE_STOP: Final = "stop"        # interrupt the collar (sends Beep 1)

ATTR_COLLAR: Final = "collar"       # device ID of a collar (what the card sends)
ATTR_MODE: Final = "mode"
ATTR_LEVEL: Final = "level"
ATTR_HOLD: Final = "hold"

# -----------------------------------------------------------------------------
#  Firmware API action names (esphome.<node>_<name>)
# -----------------------------------------------------------------------------
FW_SEND: Final = "send"
FW_RELEASE: Final = "release"
FW_STOP: Final = "stop"

# Event fired on the HA bus each time a collar command goes out, so the card and
# automations can show "last sent".
EVENT_SENT: Final = f"{DOMAIN}_sent"

# Dispatcher signal: "this collar's data changed" (formatted with subentry ID).
SIGNAL_COLLAR_UPDATED: Final = f"{DOMAIN}_collar_updated_{{}}"
