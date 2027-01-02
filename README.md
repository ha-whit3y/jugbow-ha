<img src="https://raw.githubusercontent.com/ha-whit3y/dog-collar-remote/main/custom_components/dog_collar_remote/brand/logo.png" alt="Dog Collar Remote" width="360">

# Dog Collar Remote for Home Assistant

Control dog-training collars (beep, vibrate, light, shock) from Home Assistant,
through a small DIY 433 MHz transmitter: a Seeed XIAO ESP32-S3 plus a 433 MHz
radio module, running ESPHome. Two kinds of radio work: the CC1101 and the SX1276/77/78 family (e.g. Ai-Thinker Ra-02).

### Supported collars

| Collar | Functions | Channels | Tested with |
|---|---|---|---|
| **DT-61(2/3)**: DT-612 (2 collars) and DT-613 (3 collars), sold by Jugbow and HapTop | Beep, vibrate, shock | 3 | Jugbow DT-612. HapTop DT-613 (Amazon model AC133-GN): same product, its remote is recognized |
| **880**, sold by SLOPEHILL (made by CaiXianlin) | Beep, vibrate, light, shock | 3 | SLOPEHILL 880, including pairing from Home Assistant. SX127x radio only |
| **OT9**, sold by BLACKDOG | Beep, vibrate, light, shock | 2 | BLACKDOG OT9: its remote is recognized. SX127x radio only |

These collars are often sold under several brand names. Only models that were
tested with the real product are listed. More are planned.

This repository has these parts:

| Part | Folder | What it is |
|---|---|---|
| Integration | `custom_components/dog_collar_remote/` | Holds your **physical transmitters**, **virtual transmitters** and **collars** ([below](#three-kinds-of-device)); each collar has its own safety limits |
| Card | `custom_components/dog_collar_remote/frontend/` | A remote-style dashboard card, installed automatically with the integration |
| Firmware | `esphome/` | The ESPHome configuration for a transmitter: a shared core plus one package per radio chip |
| Hardware | `docs/` | Wiring diagrams for a transmitter ([below](#hardware)) |

## How it works

```
 Dashboard card ──► dog_collar_remote.press / release / stop ──► integration (limits) ──►
 ESPHome API action ──► ESP32-S3 + radio ──► 433 MHz ──► collar

 Collar remote pressed nearby ──► "Heard packet" ──► "New collar found" in HA
```

### Three kinds of device

| Device | What it is | Example |
|---|---|---|
| **Physical transmitter** | The ESP32 and its radio board. Not tied to any brand | Collar Transmitter |
| **Virtual transmitter** | The handheld remote being reproduced: its model and its remote ID | DT-61(2/3) |
| **Collar** | Belongs to one virtual transmitter, on one of its channels. Has a name and its own safety limits | Rex, channel 1 |

The integration page shows them in two groups, **Physical transmitters** and
**Virtual transmitters**, with each collar listed under its virtual transmitter.

```
 Virtual transmitter "DT-61(2/3)"         Physical transmitters
   ├── collar Rex    (channel 1)            ├── House    (ESP32 + Ra-02)
   └── collar Bella  (channel 2)            └── Workshop (ESP32 + CC1101)
```

* **Any physical transmitter can send for any virtual one**, so they are not
  tied together. The card's "Send through" menu picks which one sends.
* **The model decides what a collar can do**: its commands, how far each dial
  goes, and so which buttons the card shows. Models are defined in one file,
  [`models.py`](custom_components/dog_collar_remote/models.py). The same remote
  under another brand is another *name* of that model, not another model.
* **Everything about a device is on its own page**: a collar's channel and
  safety limits (under Configuration), a virtual transmitter's remote ID.
  Rename with the pencil; delete from the device's menu. A physical transmitter
  links to its own device in the ESPHome integration.
* **Safety limits** (allow shock, max shock level, longest hold) are per
  collar, and the integration enforces them before anything is sent. The
  firmware keeps only the protocol's own maximums as a last safety net.
* **Adding a collar**: on the integration page, select **Add**, then auto-add,
  and press a button on the collar's remote near any physical transmitter. The
  collar is added, and its virtual transmitter too if that remote is new. (A
  remote pressed at any other time shows up as *Discovered* on the
  Integrations page. The same **Add** menu also lets you type things in. If a
  remote was just discovered, Home Assistant shows that first.)
* **Holding a button works like the real remote**: press = one packet, hold =
  keeps repeating until you let go (or until the collar's longest-hold limit).

## Hardware

You build the transmitter yourself: an ESP32-S3 board, one 433 MHz radio
module and about 15 minutes of soldering.

### Choosing a radio

ESPHome sets the radio when the firmware is built, so you pick yours on one
line of the device YAML ([Install](#1-firmware-esphome)). Use a module made
for **433 MHz**: most of these chips are also sold in 868/915 MHz versions.

| Radio package | Chip | Example modules | Status |
|---|---|---|---|
| `radio-cc1101` | TI CC1101 | Ebyte E07-M1101D | Tested with the collars |
| `radio-sx127x` | Semtech SX1276 / 77 / 78 | Ai-Thinker Ra-01, Ra-02; HopeRF RFM96 / RFM98 | Tested with the collars (Ra-02) |

The SX127x sends the collar's long wake-up preamble and its full 4-byte
sync word itself, and transmits at up to +17 dBm (the CC1101 manages about
+10).

### Wiring

Both radios use the same SPI pins on a Seeed XIAO ESP32-S3; only the control
lines differ. Wire by the **names printed on your module**: pin order differs
between boards.

| XIAO pin | GPIO | CC1101 | SX127x (Ra-02) |
|---|---|---|---|
| GND | — | GND | GND |
| 3V3 | — | VCC | 3.3V |
| D8 | GPIO7 | SCK | SCK |
| D4 | GPIO5 | MISO (GDO1) | MISO |
| D5 | GPIO6 | MOSI | MOSI |
| D1 | GPIO2 | CSN | NSS |
| D0 | GPIO1 | GDO0 | DIO0 |
| D2 | GPIO3 | — | RST (required) |
| D3 | GPIO4 | GDO2 (unused) | DIO2 (unused) |

**3.3 V only** on both modules: 5 V destroys them. On the XIAO the 5V pin sits
right next to GND and 3V3, so double-check that wire.

**CC1101 (Ebyte E07-M1101D)**: the header is two rows of four.

![Wiring diagram: XIAO ESP32-S3 to CC1101](https://raw.githubusercontent.com/ha-whit3y/dog-collar-remote/main/docs/wiring.png)

**SX127x (Ra-02 on its blue breakout board)**: SPI on the top row; power, RST
and DIO0 on the bottom row.

![Wiring diagram: XIAO ESP32-S3 to Ra-02](https://raw.githubusercontent.com/ha-whit3y/dog-collar-remote/main/docs/wiring-sx127x-ra02.png)

**Built one before firmware 3.1.0?** MISO and MOSI used to be on D9 and D10.
Either move those two wires to D4 and D5, or keep them and add
`radio_miso_pin: GPIO8` and `radio_mosi_pin: GPIO9` to the `substitutions:`
of your device YAML.

Module notes:

* **Ra-02 / RFM9x**: the antenna socket is a tiny u.FL. Use a 433 MHz u.FL
  antenna or a u.FL-to-SMA pigtail.
* Another ESP32 board? Set `board` and the `radio_*_pin` substitutions in
  your device YAML; each radio file lists its pin names at the top.

### Parts

| Part | Notes |
|---|---|
| Seeed Studio XIAO ESP32-S3 | Comes with a small WiFi antenna for its u.FL socket; use it |
| One 433 MHz radio module | See [Choosing a radio](#choosing-a-radio) |
| 433 MHz antenna | SMA or u.FL to suit the module. A coiled whip is noticeably better than a short stub |
| 10 µF capacitor (marked 106) | Across the radio's 3.3 V and GND, right at the module. A 100 nF one beside it is a bonus |
| Jumper wires | Keep them short; solid-core wire survives handling better than thin stranded |
| USB-C 5 V power supply | Any phone charger |

### Steps

1. Wire the two boards as above. Short wires (under 10 cm) keep the SPI bus reliable.
2. Solder the 10 µF capacitor across the radio's 3.3 V and GND pins, right at the module.
3. Fit the 433 MHz antenna before powering up (transmitting without an antenna can damage the radio), and plug the WiFi antenna into the XIAO.
4. Flash the firmware and add the integration (next section). A new board's first flash is over USB.
5. Look at **Radio check** (transmitter's device page, Diagnostic): `OK` means the radio answers. If it says `NO ANSWER`, touch a GND wire to each signal pad on the radio module (never its 3.3 V pad) and watch **Wire test**, which shows the XIAO pin that pad really reaches. For more detail, press **Radio self-test** (transmitter's device page, Diagnostic) with the ESPHome log open: it checks the radio answers and is set up.
6. If the collar misses some commands, sweep **RF frequency trim** (Configuration) while sending beeps, and keep the middle of the range where every beep lands. Radio crystals are often 10–30 kHz off.

## Install

### 1. Firmware (ESPHome)

1. In the ESPHome Device Builder, create a device named `collar-transmitter`
   for a Seeed XIAO ESP32-S3, then replace its YAML with
   [`esphome/collar-transmitter.yaml`](esphome/collar-transmitter.yaml).
2. **Pick your radio** on the marked line in its `packages:` block:
   `radio-cc1101` or `radio-sx127x`.
   That file pulls the firmware from this repository (the shared
   `esphome/dog-collar-remote/core.yaml` plus your radio's package), so a fix here
   reaches your board the next time you install. Set `ref:` to a release tag
   to stay on one version.
3. Make sure your ESPHome `secrets.yaml` has `wifi_ssid`, `wifi_password`,
   `encryption_key` (a 32-byte base64 API key), `ota_password` and
   `ap_password`.
4. Install it (the first time over USB), and add the device to Home
   Assistant (ESPHome integration).
5. The protocol is described at the top of `esphome/dog-collar-remote/core.yaml`;
   wiring is [above](#hardware).

### 2. Integration + card (HACS)

1. **Settings → Marketplace** (HACS on older Home Assistant) → ⋮ →
   **Custom repositories** → add this repository's URL, type **Integration**.
2. Install **Dog Collar Remote**, then restart Home Assistant.
3. **Settings → Devices & services → Add integration → Dog Collar Remote**, and
   pick your (first) transmitter.
4. Add collars: on the integration page select **Add**, then auto-add, and press
   a button on the collar's remote.
5. More ESP32s: **Add**, then **Physical transmitter**.

Needs Home Assistant 2026.10 or newer.

### 3. The card

Add a card to a dashboard:

```yaml
type: custom:dog-collar-remote-card
# optional
title: Trainer remote
collar: Rex          # collar shown first (the card remembers your last pick)
transmitter: Workshop  # physical transmitter selected first (also remembered)
show_transmitter: false # hide the "Send through" menu (shown by default)
show_settings: false # hide the gear (only administrators see it)
```

The card finds every collar and transmitter by itself. It shows a collar
menu (name, with its virtual transmitter and channel underneath), a **Send
through** menu of your physical transmitters (each with its radio chip and
online / offline), and STOP. In between is a dial and a press-and-hold button
for each command **that collar has**; the shock dial ends at the collar's limit.

Set a level by dragging the dial's ring, with − and +, or by tapping the number
and typing one. That only sets the level; the round button sends it.

The gear shows the settings of the collar, its virtual transmitter and the
physical transmitter, with a link to each one's page.

## Programming collars

A collar in pairing mode takes over the remote ID and channel of the next
command it hears. So Home Assistant can program it, also to an ID that no real
remote has.

* **A new collar by hand**: **Add**, then **Collar: fill in by hand**. Choose a
  virtual transmitter or **New** (leave the ID empty to make one up) and a
  channel. Then it offers to program a physical collar.
* **A collar you already have**: **Add**, then **Pair**. Keep its settings (for a
  replacement collar), or give it another virtual transmitter or channel. Home
  Assistant switches over only after you confirm that the collar vibrated.
* **From the card**: the gear, then **Pair this collar**. This uses the
  collar's current settings.

Each shows an animation and the steps for that model, and a **Pair** button, which sends Vibrate
for a few seconds. The collar vibrates when it has taken the new settings.

| Collar | Pairing mode |
|---|---|
| DT-61(2/3) | Hold the power button 3 seconds (off), then 6 seconds, until the green light blinks quickly. If it won't, plug in the charger first |
| SLOPEHILL 880 | Press the power button once (on), then hold the power button 2-3 seconds, until it beeps and flashes quickly |
| BLACKDOG OT9 | Turn it on (hold 2 seconds), then press the power button 3 times: a beep and a solid green light |

Channels up to 15 can be chosen. Above what the remote has (3, or 2 for the
OT9) they are **not tested**: a collar may not accept them. Programming the
DT-61(2/3) and OT9 from Home Assistant isn't tested yet either. Expect a collar
to stop listening to its old remote.

## Entities

Each **collar** is a device, listed under its virtual transmitter. It has these
entities (only for the commands its model has):

| Entity | What it does |
|---|---|
| `number.<collar>_beep_level` / `_vibrate_level` / `_shock_level` | The dials (remembered across restarts; shock tops out at the collar's limit) |
| `button.<collar>_beep` / `_vibrate` / `_light` / `_shock` | Send once at the dial's level |
| `button.<collar>_stop` | Interrupt the collar (sends a short beep) |
| `button.<collar>_pair_collar` | Program a collar that is in pairing mode, see [Programming collars](#programming-collars) |
| `sensor.<collar>_last_command` | Last command sent, or `NOT SENT: ...` if the radio couldn't; its attributes feed the card |
| `switch.<collar>_allow_shock` | Off = no shock is ever sent to this collar |
| `number.<collar>_max_shock` | No shock above this level is ever sent to this collar |
| `number.<collar>_longest_hold` | A held button stops repeating after this many seconds; 0 = no repeating |
| `select.<collar>_channel` | The remote's channel this collar is on |

The last four are its settings. They are ordinary entities, so an automation, or
a dashboard you put them on, can change them too.

A **virtual transmitter** has a *Remote ID* text entity. A **physical
transmitter** has `sensor.<transmitter>_status` (online / offline), which feeds
the card's "Send through" menu. Its model line shows the radio, e.g.
"ESP32 + SX127x transmitter".

## Services

| Service | Fields | |
|---|---|---|
| `dog_collar_remote.press` | `collar` (device), `mode` (beep/vibrate/light/shock), `level` (optional), `hold`, `transmitter` (optional device) | Send now; with `hold: true` keep repeating until `dog_collar_remote.release` |
| `dog_collar_remote.release` | `collar`, `transmitter` (optional) | Stop repeating |
| `dog_collar_remote.stop` | `collar`, `transmitter` (optional) | Interrupt the collar |
| `dog_collar_remote.pair` | `collar`, `transmitter` (optional) | Send Vibrate for a few seconds, to program a collar that is in pairing mode |

Which transmitter sends when you leave `transmitter` out: **press** uses the
first one that is online, by name; **release** goes to the one this collar was last
sent through (the one repeating); **stop** sends its Beep 1 through that same
one and releases every other transmitter, so nothing keeps repeating anywhere.

An event `dog_collar_remote_sent` is fired for every command sent (with the
transmitter's name).

### Upgrading from 3.0

Just update and restart. Your setup is moved into the two groups by itself;
devices, entity IDs, names and limits stay the same. Make a Home Assistant
backup first if you may want to go back: 3.0 can't read the new layout.

For SLOPEHILL and BLACKDOG collars, also install firmware 3.4 or newer on the
transmitter (ESPHome Device Builder → Install).

### Upgrading from "Jugbow Dog Collar Remote" (2.3.1 and earlier)

The project was renamed in 3.0. Home Assistant can't rename an integration, so
3.0 installs as a new one and moves your setup over:

**Don't uninstall the old version first.** HACS can't update across the rename,
and its "Delete and uninstall" would delete your collars before they are moved.

1. Make a Home Assistant backup.
2. Download the source of the latest
   [release](https://github.com/ha-whit3y/dog-collar-remote/releases), copy its
   `custom_components/dog_collar_remote` folder into your own
   `custom_components` folder, next to the old `jugbow` one, and restart.
3. **Settings → Devices & services → Add integration → Dog Collar Remote.** It
   finds your old setup and offers to move it: transmitters, collars, names and
   safety limits. Each remote ID becomes a virtual transmitter with its collars
   under it. The old entry is removed. Now, in HACS, uninstall the old version
   (this removes the `jugbow` folder), install Dog Collar Remote, and restart.
4. In automations and scripts, change `jugbow.press`, `jugbow.release` and
   `jugbow.stop` to `dog_collar_remote.…`, and the event `jugbow_sent` to
   `dog_collar_remote_sent`. Device IDs change too, so pick the collar again.
5. Dashboard cards keep working, but pick the collar again if the card had one
   set. The new type is `custom:dog-collar-remote-card`.
6. In each transmitter's ESPHome YAML, change the package `url` to
   `https://github.com/ha-whit3y/dog-collar-remote` and the file paths from
   `esphome/jugbow/` to `esphome/dog-collar-remote/`, then install.
   To rename the ESPHome device too, restart Home Assistant after installing.

## Tests

```bash
pip install pytest-homeassistant-custom-component
pytest                                   # integration: flows, limits, discovery
python3 esphome/test/extract_and_test.py # firmware protocol code vs 104 captured packets
python3 esphome/test/make_builds.py      # then: esphome compile esphome/test/build-<radio>.yaml
```

## Safety

This controls a device worn by an animal. Shock is **off** for every new
collar until you turn it on for that collar, and every collar has its own
maximum shock level and hold time. Test with the collar off the dog.
