<img src="https://raw.githubusercontent.com/ha-whit3y/jugbow-ha/main/custom_components/jugbow/brand/logo.png" alt="Dog Collar Remote" width="360">

# Jugbow Dog Collar Remote for Home Assistant

Control **Jugbow DT-612** dog-training collars (beep, vibrate, shock) from
Home Assistant, through a small DIY 433 MHz transmitter: a Seeed XIAO
ESP32-S3 plus a CC1101 radio, running ESPHome.

This repository has three parts:

| Part | Folder | What it is |
|---|---|---|
| Integration | `custom_components/jugbow/` | The transmitter is the integration; **each collar is its own entry** under it, with its own safety limits |
| Card | `custom_components/jugbow/frontend/` | A remote-style dashboard card, installed automatically with the integration |
| Firmware | `esphome/` | The ESPHome configuration for the transmitter |
| Hardware | `docs/` | Wiring diagram for the transmitter ([below](#hardware)) |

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
* **Adding a collar**: on the integration page, select **Auto-add from remote**
  and press a button on the collar's remote near the transmitter; the remote
  ID and channel are filled in for you. (**Add collar** lets you type them
  instead, and a remote pressed near the transmitter at any other time shows
  up as *Discovered* on the Integrations page.)
* **Holding a button works like the real remote**: press = one packet, hold =
  keeps repeating until you let go (or until the collar's longest-hold limit).

## Hardware

You build the transmitter yourself: about 15 minutes of soldering.

![Wiring diagram: XIAO ESP32-S3 to CC1101](https://raw.githubusercontent.com/ha-whit3y/jugbow-ha/main/docs/wiring.png)

**Parts**

| Part | Notes |
|---|---|
| Seeed Studio XIAO ESP32-S3 | Comes with a small WiFi antenna for its u.FL socket; use it |
| CC1101 433 MHz module | Tested with the Ebyte E07-M1101D (8-pin, SMA). Other CC1101 boards work, but their pin order differs: wire by the names printed on the board |
| 433 MHz antenna (SMA) | A coiled-whip antenna is noticeably better than a short stub |
| 10 µF capacitor (marked 106) | Across the CC1101's VCC and GND. A 100 nF one beside it is a bonus |
| 8 jumper wires | Keep them short |
| USB-C 5 V power supply | Any phone charger |

**Wiring**

| Wire | XIAO pin | GPIO | CC1101 pin |
|---|---|---|---|
| black | GND | — | 1 GND |
| red | 3V3 | — | 2 VCC (**3.3 V only**: 5 V destroys the CC1101) |
| orange | D0 | GPIO1 | 3 GDO0 |
| purple | D1 | GPIO2 | 4 CSN |
| green | D8 | GPIO7 | 5 SCK |
| blue | D10 | GPIO9 | 6 MOSI |
| teal | D9 | GPIO8 | 7 MISO / GDO1 |
| grey (optional) | D3 | GPIO4 | 8 GDO2, not used by the firmware |

**Steps**

1. Wire the two boards as above. Short wires (under 10 cm) keep the SPI bus reliable.
2. Solder the 10 µF capacitor across the CC1101's VCC and GND pins, right at the module.
3. Screw on the 433 MHz antenna before powering up (transmitting without an antenna can damage the radio), and plug the WiFi antenna into the XIAO.
4. Flash the firmware and add the integration (next section).
5. If the collar misses some commands, sweep **RF frequency trim** on the transmitter's device page (Configuration) while sending beeps, and keep the middle of the range where every beep lands. Cheap CC1101 modules are often 10–30 kHz off.

## Install

### 1. Firmware (ESPHome)

1. In the ESPHome Device Builder, create a device named `jugbow-transmitter`
   for a Seeed XIAO ESP32-S3, then replace its YAML with
   [`esphome/jugbow-transmitter.yaml`](esphome/jugbow-transmitter.yaml).
2. Make sure your ESPHome `secrets.yaml` has `wifi_ssid`, `wifi_password`,
   `encryption_key` (a 32-byte base64 API key), `ota_password` and
   `ap_password`.
3. Install it, and add the device to Home Assistant (ESPHome integration).
4. The protocol is described at the top of the YAML; wiring is
   [above](#hardware).

### 2. Integration + card (HACS)

1. **Settings → Marketplace** (HACS on older Home Assistant) → ⋮ →
   **Custom repositories** → add this repository's URL, type **Integration**.
2. Install **Jugbow Dog Collar Remote**, then restart Home Assistant.
3. **Settings → Devices & services → Add integration → Jugbow Dog Collar Remote**, and
   pick the transmitter.
4. Add collars: on the integration page select **Auto-add from remote** and
   press a button on the collar's remote, or use **Add collar** to type the
   remote ID and channel.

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
