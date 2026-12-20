# Jugbow Collars for Home Assistant

Control **Jugbow DT-612** dog-training collars (beep, vibrate, shock) from
Home Assistant, through a small DIY 433 MHz transmitter: a Seeed XIAO
ESP32-S3 plus a CC1101 radio, running ESPHome.

This repository has three parts:

| Part | Folder | What it is |
|---|---|---|
| Integration | `custom_components/jugbow/` | The transmitter is the integration; **each collar is its own entry** under it, with its own safety limits |
| Card | `custom_components/jugbow/frontend/` | A remote-style dashboard card, installed automatically with the integration |
| Firmware | `esphome/` | The ESPHome configuration for the transmitter |

## How it works

```
 Dashboard card ──► jugbow.press / release / stop ──► integration (limits) ──►
 ESPHome API action ──► ESP32-S3 + CC1101 ──► 433.62 MHz ──► collar

 Jugbow remote pressed nearby ──► "Heard packet" ──► "New collar found" in HA
```

* **The transmitter** is one integration entry. It points at the ESPHome
  device that has the radio.
* **Each collar** is a sub-entry: a name, the remote ID and channel it obeys,
  and its own **safety limits** (allow shock, max shock level, longest hold).
  The limits are enforced by the integration before anything is sent; the
  firmware keeps only the protocol's own maximums as a last safety net.
* **Adding a collar**: press any button on its remote near the transmitter and
  it shows up as *Discovered* on the Integrations page — or use **Add collar**
  on the integration page and type the remote ID and channel.
* **Holding a button works like the real remote**: press = one packet, hold =
  keeps repeating until you let go (or until the collar's longest-hold limit).

## Install

### 1. Firmware (ESPHome)

1. In the ESPHome Device Builder, create a device named `jugbow-transmitter`
   for a Seeed XIAO ESP32-S3, then replace its YAML with
   [`esphome/jugbow-transmitter.yaml`](esphome/jugbow-transmitter.yaml).
2. Make sure your ESPHome `secrets.yaml` has `wifi_ssid`, `wifi_password`,
   `encryption_key` (a 32-byte base64 API key), `ota_password` and
   `ap_password`.
3. Install it, and add the device to Home Assistant (ESPHome integration).
4. Wiring, the RF frequency trim and the protocol are described at the top of
   the YAML.

### 2. Integration + card (HACS)

1. HACS → ⋮ → **Custom repositories** → add this repository's URL, type
   **Integration**.
2. Install **Jugbow Collars**, then restart Home Assistant.
3. **Settings → Devices & services → Add integration → Jugbow Collars**, and
   pick the transmitter.
4. Add collars: press each collar's remote near the transmitter (they appear
   as *Discovered*), or use **Add collar** on the integration page.

### 3. The card

Add a card to a dashboard:

```yaml
type: custom:jugbow-remote-card
# optional
title: Trainer remote
collar: Rex          # collar shown first (the card remembers your last pick)
```

The card finds every collar by itself. It shows a collar dropdown (name, with
remote ID and channel underneath), a dial per command (beep 1–8, vibrate
1–16, shock 1–that collar's limit), press-and-hold buttons and STOP.

## Entities per collar

Each collar is a device with:

| Entity | What it does |
|---|---|
| `number.<collar>_beep_level` / `_vibrate_level` / `_shock_level` | The dials (remembered across restarts; shock tops out at the collar's limit) |
| `button.<collar>_beep` / `_vibrate` / `_shock` | Send once at the dial's level |
| `button.<collar>_stop` | Interrupt the collar (sends Beep 1) |
| `sensor.<collar>_last_command` | Last command sent; its attributes feed the card |

The limits themselves are not entities on purpose — change them under the
collar on the integration page (**⋮ → Reconfigure**), so nothing on a
dashboard can raise them.

## Services

| Service | Fields | |
|---|---|---|
| `jugbow.press` | `collar` (device), `mode` (beep/vibrate/shock), `level` (optional), `hold` | Send now; with `hold: true` keep repeating until `jugbow.release` |
| `jugbow.release` | `collar` | Stop repeating |
| `jugbow.stop` | `collar` | Interrupt the collar |

An event `jugbow_sent` is fired for every command sent.

## Tests

```bash
pip install pytest-homeassistant-custom-component
pytest                                   # integration: flows, limits, discovery
python3 esphome/test/extract_and_test.py # firmware protocol code vs 104 captured packets
```

## Safety

This controls a device worn by an animal. Shock is **off** for every new
collar until you turn it on for that collar, and every collar has its own
maximum shock level and hold time. Test with the collar off the dog.
