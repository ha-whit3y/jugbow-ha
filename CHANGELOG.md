# Changelog

## 3.3.0 — 2027-01-02

With firmware 3.5.0.

- **Program any supported collar from Home Assistant**, to any remote ID
  (also a made-up one) and any channel from 1 to 15. Shows the steps to put
  that model into pairing mode, and a **Pair** button that makes the collar
  vibrate. In the Add menu (**Pair**), on the card (gear, **Pair this collar**),
  and as the action `dog_collar_remote.pair`.
- An **animation for each model** of how to get it into pairing mode, with the
  button and light where they are on that collar.
- Adding a collar by hand can make a new virtual transmitter in the same form,
  and offers to program a physical collar right after.
- A collar can be moved to another virtual transmitter; it keeps its name,
  area, entities and settings.
- Firmware: channels up to 15.

## 3.2.0 — 2027-01-01

Includes 3.0.1 and 3.1.0, which were not released separately.
Needs Home Assistant 2026.10 or newer, and firmware 3.4.0 for the new collars.

**New collars** (they need a transmitter with an SX127x radio, e.g. Ra-02):

- **SLOPEHILL 880** (also known as CaiXianlin): beep, vibrate, light and shock
  on 3 channels. **Pair collar** programs one from Home Assistant; leave the
  remote ID empty when adding a virtual transmitter to make a new one.
- **BLACKDOG OT9**: beep, vibrate, light and shock on 2 channels.
- Pressing any supported remote now also tells which kind it is.

**Integration page:**

- Two groups: Physical transmitters, and Virtual transmitters with their
  collars underneath. Nothing is listed twice any more.
- All settings of a collar are on its own page: Allow shock, Max shock level,
  Longest hold and Channel are entities now.
- One **Add** button with a menu, instead of an "Add hub" that did nothing.
- A physical transmitter links to its device in the ESPHome integration.
- An existing setup is moved over by itself, with the same devices and entities.

**Card:**

- Drag a dial's ring to the level you want, or tap its number and type one.
- A gear with the settings of the collar, its virtual transmitter and the
  physical transmitter, with links to their pages (administrators only).
- Shows Light, and no dial for commands without a level.

**Fixed:**

- A held command kept repeating, up to the hold limit, if the connection to
  Home Assistant was lost, if the integration was reloaded, or if the release
  overtook a press that changed transmitters.
- Stop didn't release the other transmitters if its own beep failed.
- Calling the firmware's actions directly with mode "stop" sent a shock. Modes
  must now be whole words, and a shock level outside 1-99 is refused.
- "Longest hold" is now really the longest: the last repeat ends within it.
- A command is tried again if the radio is busy, and "Last command" says
  NOT SENT if it didn't go out.
- A transmitter coming back online looked like a press on a remote.
- The card showed a level that Home Assistant had refused.
- After 25 days without a signal, or next to a device that transmits all the
  time, on/off remotes weren't heard any more.
- Channel 3 was accepted for remotes with two channels.

Firmware: new action `transmit`; optional add-on `recorder-sx127x.yaml`, to
record the signal of unknown remotes; new sensor "Last unknown signal".

## 3.0.1 — 2026-12-31

- The Jugbow DT-612 (2 collars) and HapTop DT-613 (3 collars, Amazon model
  AC133-GN) are the same product, so they are one model now: **DT-61(2/3)**.
- New virtual transmitters are named after the model, without a brand. Existing
  ones keep the name they have.
- Channels go up to 3, the most any of these remotes has.

## 3.0.0 — 2026-12-30

**The project is now called Dog Collar Remote** (it was Jugbow Dog Collar
Remote). The same collars are sold under several brand names, and support for
other models is planned.

**Breaking:** the integration's internal name changed from `jugbow` to
`dog_collar_remote`. HACS can't update across that, so follow "Upgrading" in the
README and don't uninstall first. Adding the new integration moves your
transmitters, collars and safety limits over and removes the old entry. See
"Upgrading" in the README for automations and ESPHome files.

**Three kinds of device:**

- *Physical transmitter*: the ESP32 and its radio. Not tied to a brand.
- *Virtual transmitter* (new): the handheld remote being reproduced, with its
  model and remote ID.
- *Collar*: now a child of its virtual transmitter.

**Also:**

- What a collar can do comes from its model (`models.py`). A collar only gets
  the entities and card buttons its model has.
- Deleting a virtual transmitter keeps its collars' settings: a Repairs notice
  asks you to choose another one for them.
- Physical transmitters can be renamed, and renaming the ESPHome device no
  longer breaks sending.
- Actions: `dog_collar_remote.press`, `.release`, `.stop`. Event:
  `dog_collar_remote_sent`.
- Card: `custom:dog-collar-remote-card`. The old type still works.
- Firmware 3.2.0: only the names changed. The package files moved to
  `esphome/dog-collar-remote/`.
- Wiring diagrams redrawn, with the boards turned so the wires are easier to follow.
- No longer uses a device lookup that Home Assistant has deprecated.

## Integration 2.3.1 — 2026-12-30
- The card's **Send through** menu is always shown, also with one transmitter
  (`show_transmitter: false` hides it).
- The collar and transmitter menus are now the card's own instead of the
  browser's. While one is open, tapping beside it only closes it and can't hit
  a command button; STOP keeps working.
- If the card redraws while a command is held, the repeat is stopped.

## Firmware 3.1.0 — 2026-12-29
- **Pin change, both radios: MISO is now D4 (GPIO5) and MOSI is D5 (GPIO6)**,
  instead of D9 / D10. On one board those two pins never responded, with
  every wire good; the cause isn't known. An existing build must move the two
  wires, or set the old pins in its device YAML (see the README).
- Wiring diagrams redrawn for the new pins.
- The SX127x package is tested with a Ra-02 and a real collar.

## Firmware 3.0.4 — 2026-12-29
- **Wire test** sensor: while the radio doesn't answer, shows live which header
  pins are low, so touching GND to a pad on the radio module shows which XIAO
  pin it reaches. The board keeps asking the radio and restarts by itself once
  it answers.

## Firmware 3.0.3 — 2026-12-28
- Radio boot check: when the radio doesn't answer, searches every combination
  of header pins for it and reports what each pin is connected to.

## Firmware 3.0.2 — 2026-12-28
- WiFi back to ESPHome's defaults: removed `power_save_mode: none` (added in
  1.4.1, suspected of causing the connection drops) and 3.0.1's lower
  transmit power.

## Firmware 3.0.1 — 2026-12-28
- **Radio boot check**: waits up to 3 s for the radio to answer before the
  radio component starts (it used to get one try and then stayed off until a
  reboot). If there is no answer it looks for swapped SPI wires and an
  undriven MISO. The result is on the new **Radio check** sensor.
- SX127x SPI clock lowered from 8 MHz to 1 MHz, for hand-soldered wiring.
- Example device YAML: WiFi transmit power lowered to 8.5 dBm.

## Integration 2.3.0 — 2026-12-29
- **Several transmitters, any collar.** The integration is now one entry,
  "Jugbow Dog Collar Remote", holding transmitters and collars side by side.
  **Add transmitter** on the integration page adds another ESPHome
  transmitter (CC1101 or Ra-02); any transmitter can send to any collar.
- The card gets a **Send through** dropdown when there are two or more
  transmitters (with each one's radio chip and online / offline). Your pick
  is remembered per browser; `transmitter:` and `show_transmitter:` card
  options.
- `jugbow.press` / `release` / `stop` take an optional `transmitter`
  (device). A held command is released on the transmitter that is
  repeating; Stop releases every transmitter.
- Every transmitter listens: Auto-add from remote and Discovered work near
  any of them.
- New per-transmitter **Status** sensor (online / offline, radio chip).
- Existing 2.x entries are migrated in place on start-up; collars, entity
  IDs and dashboards are unchanged.

## Firmware 3.0.0 / integration 2.2.0 — 2026-12-27
- **More radio chips.** The transmitter firmware is now a shared core plus one
  package per radio, and your device YAML picks the radio on one line:
  `radio-cc1101` (TI CC1101, tested) or `radio-sx127x` (SX1276/77/78, e.g.
  Ra-01/Ra-02, RFM95/96/98). The SX127x sends the collar's long preamble and
  full 4-byte sync word itself.
- The device YAML pulls the firmware from this repository as ESPHome packages,
  so a fix reaches every board with a re-install.
- Noise filter: a heard packet only counts if its CRC matches and its channel
  (1-8) and command byte are real; radio noise no longer shows up as a new
  collar (firmware and integration both check).
- New "Radio" diagnostic sensor; the integration shows the chip as the
  transmitter's model ("ESP32 + SX127x transmitter").
- Radio self-test button for both chips.
- CI compiles the firmware for both radios; the protocol tests now cover
  both the CC1101 and the SX framing.

## 2.1.1 — 2026-12-20
- The **Learn from remote** button is now called **Auto-add from remote**.
- MIT license.
- Manifest categories (Pets, DIY & makers › Boards & hardware).
- Fixed hassfest translation warnings; CI actions moved off Node 20.

## 2.1.0 — 2026-12-20
- Renamed to **Jugbow Dog Collar Remote** (the domain stays `jugbow`, so
  existing installs and collars carry over).
- **Learn from remote** button on the integration page, next to Add collar:
  it listens for up to a minute while you press the collar's remote, then
  fills in the remote ID and channel.
- Icon and logo (light and dark), shipped in the integration's `brand/`
  folder (Home Assistant 2026.3+).
- Hardware guide: wiring diagram (`docs/wiring.png`), parts list and build
  steps in the README.
- GitHub Actions: HACS validation and hassfest.

## 2.0.0 — 2026-12-20
First release as a Home Assistant integration.

- **Integration** (`custom_components/jugbow`): the transmitter is a config
  entry; each collar is a sub-entry with its own name, remote ID, channel and
  safety limits (allow shock, max shock level, longest hold), enforced before
  anything is sent.
- Collars can be added by pressing their remote near the transmitter
  ("Discovered" on the Integrations page) or typed in with **Add collar**.
- Per collar: Beep/Vibrate/Shock level dials, Beep/Vibrate/Shock/Stop buttons,
  and a "Last command" sensor.
- Services `jugbow.press` (with hold), `jugbow.release`, `jugbow.stop`; event
  `jugbow_sent`.
- **Card** `custom:jugbow-remote-card`, served by the integration: remote-style
  layout with a collar dropdown, a dial per command, press-and-hold buttons
  and STOP.
- **Firmware 2.0.0**: API actions `send` / `release` / `stop` and a
  "Heard packet" sensor for discovery. Removed the `input_select` collar
  dropdown and the on-device Mode/Level/Hold/Send/Stop entities and limits.

## 1.x (firmware only, before this repository)
- 1.4.1: WiFi power saving off.
- 1.4.0: CC1101 packet mode (crystal-timed bits); learn mode via sync word.
- 1.0–1.3: async mode, input_select collar list, on-device controls.
