# Changelog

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
