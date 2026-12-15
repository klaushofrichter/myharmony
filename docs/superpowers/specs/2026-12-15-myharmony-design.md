# myharmony — a local replacement for the Logitech Harmony Hub

Status: design approved by owner, 2026-12-15. License: server + web UI MIT; ESP32 firmware GPL-2.0
(its own folder and LICENSE, because it links RF24 (GPL-2.0) and IRremoteESP8266
(LGPL-2.1)). Public repo.

## 1. Intent and why

Logitech discontinued Harmony in 2021 and the cloud behind it is unreliable
(multi-day outage in December 2026; hubs hang when they can't reach the cloud).
The owner uses a Harmony Smart Control (remote + Hub) daily to run "activities":
one button turns on the TV and AV receiver, picks the right inputs, and routes
the remote's buttons to the right device. This project rebuilds that, fully
local, independent of Logitech and of Home Assistant, and publishes it as an MIT
repo others can reuse.

Success = the owner can retire the Harmony Hub: pressing "Watch Apple TV" on the
physical remote or the iPhone gives the same result as today, as fast as today.

## 2. Goals, non-goals, anti-goals

**Goals**
- Activities: start, switch with minimal changes, and turn everything off.
- Per-activity button mapping; every button runs a *sequence* of steps
  (command, delay, repeat, wait-for-state check).
- Two ways to press buttons: the existing Smart Control remote (via its 2.4 GHz
  radio) and an iPhone web app (installable to home screen).
- A local web UI to configure devices, commands, activities and buttons,
  including "learn IR code" from an original remote.
- Expandable: adding a device type = adding a driver; adding a device of a known
  type = configuration only.
- Import of the existing Harmony Hub configuration as a starting point.

**Non-goals (v1)**
- Home Assistant integration (may come later as an optional extra).
- Cloud or internet access; any public web service.
- Native iOS app (the web app must be good enough first).
- Full PS5 control: power on/off only.
- Multi-room. The design allows several ESP32 peripherals; v1 uses one, plus an
  optional second one (see §5.1).
- Self-built electronics. v1 hardware is prefabricated boards, no soldering,
  at most plug-in cables.
- Reusing Harmoino code: it has no license. We write our own Smart Control radio
  decoder; public descriptions of the protocol may be used, the code may not.

**Anti-goals** (failure even if it technically works)
- Noticeably slower than Harmony. Target: button press to IR/BLE output
  ≤ 150 ms on the LAN; activity start comparable to Harmony.
- State drift that toggles a device the wrong way (e.g. turning an already-on
  device off) without a simple way to recover. A Harmony-style "Help / fix"
  action must exist.
- Configuration that only the author can edit (raw code in source files).

## 3. Environment (found 2026-12-15)

Equipment is in an open rack, line of sight from where the ESP32 will sit.

| Device | Model | Network | Harmony today | Plan |
|---|---|---|---|---|
| TV | LG OLED77CXPUA (2020, webOS 5) | yes, invisible when off | IR | IR power on/off; IP (webOS SSAP) for input/state when on; Wake-on-LAN optional |
| AV receiver | Denon AVR-X2700H | <avr-host> | IR | IP control (Denon telnet/HTTP protocol): power, input, volume, mute, menu keys, state query. IR fallback |
| Apple TV | Apple TV 4K 3rd gen (AppleTV14,1) | Den.local | IR (as "2nd/3rd gen") | BLE HID keyboard + consumer control from the ESP32 (owner's wish); IR fallback |
| Fire TV | Fire TV Stick 4K Max | <firetv-ip> | Bluetooth | BLE HID keyboard from the ESP32 |
| PS5 | PS5, rest mode | <ps5-ip> | not configured (PS4 was) | Power on/off via network (PlayStation DDP wake/standby). No navigation. Same Denon input as the PS4 ("8K"): import turns "Play PS4" into "Play PS5" |
| Harmony Hub | — | <hub-ip> | — | Source of config import; IR learning source |

Current Harmony setup (backup/hub-config.json): every activity uses TV input
HDMI 2; the Denon does the source switching (Media Player = Apple TV, Aux = Fire
TV, Game, Blu-ray, DVD, TV Audio, 8K); volume always goes to the Denon. Legacy
devices (PS4, Xbox One, Sony BDP-S790, Chromecast activity) are imported but
the owner may delete them.

The raw IR codes are **not** in the Hub config, only command names. Codes must
be learned (from original remotes or by recording the Hub's emitter) or taken
from an IR database (probonopd/irdb, Flipper-IRDB).

## 4. Approaches considered

- **A. Server + thin ESP32 peripheral (chosen).** A service on the owner's
  Kubernetes cluster holds configuration, runs the activity engine, serves the
  web UI and talks to IP devices; the ESP32 only does IR, BLE HID and the remote
  radio. Picked because it covers every device well (Python libraries exist for
  Denon, LG, PS5, Apple TV, Fire TV), is far easier to build and debug, and the
  owner already runs Kubernetes.
- **B. Everything on the ESP32 (Harmony-Hub-like appliance).** Single box, but
  C++ on a small chip, limited IP-protocol support, shared Wi-Fi/BLE radio.
  Rejected for v1; the data model should not preclude it later.
- **C. Home Assistant–based.** Rejected: owner wants independence from HA.

## 5. Architecture

```
 Smart Control ──2.4GHz──┐                         ┌── IR ──> LG TV, Denon (fallback), Apple TV (fallback)
                         ▼                         │
                 ┌───────────────┐   WebSocket     │
 iPhone web app  │  ESP32-S3     │◄──────────────► │── BLE HID ──> Apple TV, Fire TV
   (PWA) ──┐     │  peripheral   │   (LAN)         │
           │     └───────────────┘                 │
           ▼            ▲                          │
    ┌──────────────────────────────┐               │
    │ myharmony server (k8s pod)   │── IP ──> Denon, LG webOS, PS5 (DDP)
    │ engine · drivers · web UI    │
    └──────────────────────────────┘
```

### 5.1 ESP32 peripheral (firmware)
- Hardware (prefabricated, no soldering):
  - **Primary: LILYGO T-Embed CC1101 Plus** — ESP32-S3 (16 MB flash, 8 MB
    PSRAM) with nRF24L01 (for the Smart Control), IR transmit + receive, a
    1.9" screen (status: Wi-Fi, server link, current activity), rotary knob,
    battery. CC1101 and NFC parts are unused.
  - **Secondary / fallback: M5Stack AtomS3 Lite + M5Stack IR Unit** (Grove
    cable; IR transmit via transistor + receive). Used if the T-Embed's IR is too
    weak or BLE and Wi-Fi share its radio badly: it can take over IR or BLE HID.
    The firmware supports both boards through a board-definition file;
    peripherals are addressed by name, so the server doesn't care which board
    does what.
- Stack: PlatformIO, Arduino-ESP32. Libraries: IRremoteESP8266 (send/receive,
  raw and protocol), RF24 + our own Smart Control decoder, NimBLE-Arduino (BLE HID
  keyboard + consumer control).
- Is "dumb": no activity logic. Exposes:
  - `ir.send` (protocol+code, or raw timings + carrier, repeat count)
  - `ir.learn` (capture next IR frame, return raw + decoded protocol if known)
  - `hid.key` (press / release / tap, keyboard or consumer usage) to a named
    bonded BLE host; `hid.pair` / `hid.unpair` / list bonded hosts
  - events: `remote.button` (down / up / repeat) from the Smart Control;
    `ir.received` while learning
  - `net.wol` (send a Wake-on-LAN packet on the LAN)
  - `status` (firmware version, Wi-Fi RSSI, bonded hosts, radio paired y/n)
- Transport: the ESP32 runs a WebSocket server (token-protected); the server
  connects **out** to it at a configured address (DHCP reservation on the
  router; mDNS name as convenience). So the server needs no LAN listener for
  this link. JSON messages.
- **Standalone fallback mode**: the server pushes a compact copy of the
  configuration to the ESP32 (activities' "all off" steps, the last activity's
  button map for volume/mute/arrows/OK/back/transport, and the IR/HID codes
  these need). When the server link is down for more than a few seconds, the
  ESP32 handles those buttons itself and shows "standalone" on its screen.
  Activity switching and IP devices (Denon over IP, LG webOS, PS5) need the
  server; in standalone mode Denon volume falls back to IR.
- Wi-Fi credentials and Smart Control pairing set up once via a captive-portal
  page / serial; firmware update over the air (ArduinoOTA) after the first
  USB flash.
- Must hold the BLE connection to more than one host (Apple TV and Fire TV) or
  switch between bonded hosts quickly; verified in milestone 0.

### 5.2 Server
- Python 3.12, asyncio, FastAPI (HTTP + WebSocket for the UI), one process.
- Drivers (plugin interface: `commands()`, `send(command)`, optional
  `get_state()`), v1 set:
  - `esp_ir` — any IR device (codes stored in config)
  - `esp_ble_hid` — any BLE-HID-accepting device (key map in config)
  - `denon_avr` — Denon/Marantz IP protocol (power, input, volume, mute, keys, state)
  - `lg_webos` — LG webOS SSAP (inputs, volume, keys, state) + Wake-on-LAN
    (sent via the ESP32)
  - `ps5` — PlayStation DDP wake / standby / status (one-time credential
    registration documented)
  - a device may combine drivers with a preference order (e.g. LG power-on via
    IR, everything else via webOS; Denon via IP with IR fallback).
- Engine (see §6), config store, button router, "fix" (resync) action.
- Web UI: Svelte + Vite single-page app, built into the container and served by
  FastAPI. Two parts: **Remote** (PWA for iPhone: activity buttons, D-pad,
  volume, transport keys, per-activity extra buttons) and **Setup** (devices,
  learn codes, activities, button sequences, test buttons, import).
- Persistence: one YAML config file on a PersistentVolume (human-readable,
  diffable, exportable/importable from the UI) plus a small JSON state file
  (current activity, assumed device states). Writes are atomic.
- Kubernetes (owner's cluster: k3s, single amd64 node <k8s-node-ip>, same LAN
  as the AV gear), following the cluster's existing conventions:
  - Deployment, 1 replica, strategy Recreate, **normal pod network (no
    hostNetwork)**; own namespace. Everything the server sends is unicast to
    known addresses (DHCP reservations): WebSocket to the ESP32, Denon, LG
    webOS, PS5 DDP wake/standby (unicast to the PS5's IP). The one LAN
    broadcast, Wake-on-LAN for the LG TV, is sent by the **ESP32** (`net.wol`
    command), which sits on the LAN anyway. Device discovery by broadcast is a
    setup-time convenience only, not needed at runtime.
  - Image on GHCR (`ghcr.io/klaushofrichter/myharmony`, public, amd64).
  - Manifests live in the owner's `kube-setup` repo (`manifests/<ns>/`);
    deploy via a protected `production` branch and the cluster's self-hosted
    runner pattern (it bumps the image line and applies). The public repo also
    ships generic example manifests for other users.
  - Storage: PVC on `local-path`; PV patched to Retain after binding; Velero
    backup annotation on.
  - Web UI: a normal Service behind the shared Traefik, as a name under
    <your-domain> with an `ipAllowList` of <lan-cidr> and a Let's
    Encrypt certificate (same as cam-proxy). This gives HTTPS, so the iPhone
    web app is a full PWA. No node port, no hostPort, so nothing listens on
    <k8s-node-ip> directly.
  - The UI still requires a credential (a long-lived login cookie set once per
    device from a shared secret), since anything inside the cluster can reach
    the pod.
  - If the unicast PS5/Denon/LG traffic from the pod network turns out not to
    work, fallback: split off a tiny host-network agent bound to 10.42.0.1 or
    127.0.0.1 only (never 0.0.0.0), reached via a selector-less Service.
  - **Approval needed first**: a new namespace and the Traefik exposure must be
    approved by the owner in the kube-setup session. The request lists: UI via
    Traefik only, credential required; outbound traffic = WebSocket to the
    ESP32, Denon telnet/HTTP, LG webOS, PS5 DDP (unicast UDP 9302/987); PVC
    size; image.
- Outside dependencies kept minimal (owner's preference): the remote path
  (Smart Control → ESP32 → server → devices) uses only LAN addresses and works
  without internet. Only the iPhone web app's hostname uses public DNS and a
  Let's Encrypt certificate, per the cluster's convention; a local DNS entry is
  an acceptable alternative if that becomes a problem.
- Security: LAN-only via the allow list; UI credential; bearer token for the
  ESP32 link; no user accounts in v1.

## 6. Data model and engine

Modeled on Harmony's own model (seen in the Hub export): each activity declares
the **desired state** of each device plus **roles**.

```yaml
devices:
  denon:
    name: Denon AV Receiver
    drivers: [denon_avr, esp_ir]          # preference order
    power: { on: PowerOn, off: PowerOff, warmup_ms: 3000, discrete: true }
    inputs: { MediaPlayer: InputMediaPlayer, Aux: InputAux, Game: InputGame }
    commands:                              # name -> per-driver action
      VolumeUp: { denon_avr: "MVUP", esp_ir: { protocol: DENON, code: "0x2A4C028A0" } }
  appletv:
    drivers: [esp_ble_hid, esp_ir]
    power: { on: WakeKey, off: null, always_on: true }   # Harmony treated it so
    commands:
      DirectionUp: { esp_ble_hid: { host: appletv, key: KEY_UP } }

activities:
  watch_appletv:
    name: Watch Apple TV
    devices:
      lgtv:    { power: on, input: HDMI2 }
      denon:   { power: on, input: MediaPlayer }
      appletv: { power: on }
    roles: { volume: denon, navigation: appletv, transport: appletv }
    on_start: []                            # optional extra steps after state is reached
    buttons:                                # overrides of role defaults
      Menu: [ { device: appletv, command: Menu } ]
      Red:  [ { device: denon, command: SoundModeMovie }, { delay_ms: 500 },
              { device: denon, command: Dialog+ } ]
```

- **Steps**: `{device, command, repeat?, hold?}`, `{delay_ms}`,
  `{wait_for: {device, state, equals, timeout_ms}, else: abort|continue}`.
- **Default button mapping** comes from roles (volume/mute → volume role;
  arrows/OK/Menu/Back → navigation role; play/pause/ff/rw → transport role);
  per-activity `buttons` override; a global map holds the rest.
- **Hold/repeat**: remote "down/up" events; volume and arrows repeat while held
  (driver-native repeat for IR, key-down/up for HID, repeated IP commands for
  Denon), stop on release.
- **Activity switch** = diff between the assumed current state and the target:
  power on devices that must be on (in config order, honoring `warmup_ms`),
  set inputs, then power off devices not used by the target. Devices already in
  the right state get nothing. "Off" = target where everything is off.
- **State**: per device, `known` (queried from the device: Denon, LG when on,
  PS5) or `assumed` (IR/HID-only). Before a switch, query what can be queried.
  Toggle-only power commands are only sent when the assumed state says so.
- **Fix/Help**: per activity, re-send the full target state (Harmony's "Help"
  button), and a manual "device is on/off" override in the UI.
- Commands are serialized per device; different devices may run in parallel
  only where config allows (v1: sequential, simple and predictable).

## 7. Physical remote mapping

The Smart Control has: Off, three activity buttons (music / TV / movie),
transport keys, record, stop, red/green/yellow/blue, DVR, Guide, Info, Exit,
Menu, Vol ±, Ch/Pg ±, D-pad + OK, Mute, Back, 0–9, "-", E. Each becomes a
named button in the config; the three activity buttons and Off are mapped to
activities (configurable), everything else goes through §6 routing.

## 8. Build order (milestones)

0. **Risk spikes on the hardware** (throwaway code allowed; device writes only at
   times the owner confirms, §8a):
   a. Smart Control radio received by our own decoder on the T-Embed's nRF24 —
      all buttons decoded, down/up events (protocol learned from public
      write-ups; Harmoino code not copied).
   b. ESP32-S3 pairs as BLE keyboard with the Apple TV 4K and the Fire TV;
      arrows/select/menu/play work; how wake/sleep behaves; can both stay bonded.
   c. IR learn + send of LG power on/off and a Denon command from across the room.
   Outcome of each decides fallbacks (§9) before more is built.
1. Firmware v1 (§5.1, standalone fallback mode included) + server skeleton that
   connects and can send/learn.
2. Drivers: `esp_ir`, `esp_ble_hid`, `denon_avr`, `lg_webos`, `ps5`.
3. Engine: config model, activities, diff switching, sequences, roles, hold.
4. Web UI: Remote PWA, then Setup (learn, devices, activities, buttons).
5. Harmony import (backup/hub-config.json → devices, inputs, activities, roles,
   command names), cluster approval request + manifests, docs, release.

## 8a. Working rules during development and cutover

- The Harmony Hub stays connected the whole time; it remains the owner's
  working system until cutover and is used to record IR codes.
- **Anything that writes to a real device** (sending IR or IP commands that
  change state, BLE pairing with the Apple TV / Fire TV, pairing the Smart
  Control to the ESP32, PS5 registration) is announced to the owner first and
  only done at a time they confirm. Read-only probing is fine.
- While the Smart Control is paired to both, the Hub and the ESP32 would both
  act on presses; remote tests happen with the Hub's power briefly unplugged, at
  agreed times. Cutover = the owner unplugs the Hub once everything works.

## 9. Fallbacks and risks

| Risk | Fallback |
|---|---|
| Smart Control radio not decodable with our own decoder | iPhone web app; any cheap BLE/IR remote added as an input source later |
| Apple TV refuses ESP32 BLE keyboard, or wake/sleep doesn't work | IR (Apple TV 4K has an IR receiver); optional `apple_tv` network driver (pyatv) |
| BLE and Wi-Fi share the ESP32 radio → lag | measure in spike 0b; second ESP32 dedicated to BLE |
| LG webOS unreachable when off | IR for power, webOS only after power-on; Wake-on-LAN if enabled on the TV |
| PS5 credential registration needs PSN account details | documented one-time step; power control is optional |

## 10. Left to the builder

Exact JSON message schema between server and ESP32; internal module layout;
test framework choices (pytest for server, unit tests for engine diffing are
mandatory); UI visual design; CI details; the exact hostname under
<your-domain>; PVC size.

## 11. Shopping list (prefabricated, open rack)

- LILYGO T-Embed CC1101 **Plus** (the Plus has the nRF24L01).
- M5Stack AtomS3 Lite + M5Stack IR Unit (Grove cable included).
- 2 × USB-C cable + 5 V USB power supply.
