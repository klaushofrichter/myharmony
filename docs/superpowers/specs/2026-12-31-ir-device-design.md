# IR device: design

Status: design approved by owner, 2026-12-31. Builds on
`2026-12-15-myharmony-design.md` (§5.1, §8) and changes two points of it, marked
**[changes 2026-12-15]**. "My call" marks a decision the builder took.

## Intent

myharmony can plan activities but cannot control anything yet. This step makes it
send real infrared (IR) codes, and gets those codes into the setup without the
owner writing any config: by talking to Claude, pressing a button on an old
remote, or taking codes from a public collection.

## Goals

1. One small device on the Wi-Fi sends and records IR for the myharmony server.
2. LG TV, Denon receiver and Apple TV commands can be filled with working codes.
3. "Learn the LG power button" works as a conversation with Claude.
4. Holding volume on the web remote feels continuous and always stops.
5. Simulation mode can never reach a real device.

## Non-goals (later steps)

Harmony remote radio, Bluetooth keyboard, standalone mode when the server is
down, the T-Embed's screen, knob and battery, Denon/LG/PS5 network control,
cluster deployment, a learning screen in the web app (its only change here is the hold
keep-alive). The firmware must leave room
for the radio, Bluetooth and standalone mode, but contains no code for them.

## Anti-goals

- A volume command that keeps repeating after the button is released or the link drops.
- IR codes or Wi-Fi passwords appearing in the repo, in logs, or in Claude's view.
- An activity that stops half-way because a code was never learned.

## What the owner decided

- Eventually **one** device does everything, and the Harmony remote is reused. So
  the **LILYGO T-Embed CC1101 Plus** is the product; the **AtomS3 Lite + IR Unit**
  is the test partner (and a spare).
- Approach A below.
- The original LG and Denon remotes exist and work.
- Anything that sends IR to real equipment happens only at a time the owner confirms.

## Approaches

- **A. Own small firmware, server knows the codes (chosen).** The board plays and
  records lists of pulse times. New code formats are server changes, testable
  without hardware. Cost: we write the formats we need. **[changes 2026-12-15]**:
  formats move from the board (IRremoteESP8266) to the server.
- **B. Own firmware, board knows the codes.** Ready-made formats, but larger
  firmware and a reflash for each fix.
- **C. ESPHome.** Fastest to working IR, but the radio, standalone mode and
  Bluetooth would have to be fitted into its structure later.

## Measured facts (2026-12-31, both boards on the bench)

- T-Embed: ESP32-S3, 16 MB flash, 8 MB PSRAM; IR send GPIO 2, receive GPIO 1,
  peripheral power GPIO 15 (must be high). nRF24L01+ answers on SPI
  (SCK 11, MISO 10, MOSI 9, CS 44, CE 43).
- AtomS3 Lite: ESP32-S3, 8 MB flash, no PSRAM; IR Unit send GPIO 2, receive GPIO 1;
  GPIO 4 is the Atom's built-in **infrared** LED (not a status light). It was weaker in
  the bench test (9/10), so the firmware holds it off.
- The ESP32's RMT peripheral sent and received NEC frames between the boards:
  10/10 in each direction. Range across the room is unknown.
- A sender also receives its own signal.

## Firmware (`firmware/`)

- Arduino-ESP32 core, pinned to 3.3.11, built with `arduino-cli`. **[changes
  2026-12-15]**: not PlatformIO, whose official platform lacks core 3.x; and no
  third-party libraries: RMT and the WebSocket server come with the core. My call.
- One source tree; `boards.h` holds pins per board, chosen at build time. Partition
  table with two app slots, so an update can be rolled back.
- **Link.** WebSocket server on port 80, path `/ws`, JSON text messages; the
  myharmony server connects out to it. The token is in the first
  message, `hello`. **[changed while building]**: not in the upgrade request, which the
  core's server answers without showing it to the firmware. Without the right token the
  connection is closed, before any other message is handled and without disturbing the
  current client. One client at a time; a new valid client replaces the
  old one. Both sides ping every 5 s; 15 s of silence closes the link.
  **[added after review]**: during a hold the server sends `ir.keep` every second, and the
  board ends the hold after 2.5 s without a message. A request without an answer cuts the
  connection, so that nothing is played late.
- **Messages.** Each request has an `id`; each gets one reply with the same `id` and
  `ok`, or `error` (a short code) and `message`. Unknown types are an error, and
  unknown fields are ignored, so later features can be added.

| Request | Meaning |
|---|---|
| `hello` | Returns protocol version 1, board, firmware version, MAC, features (`["ir"]`), Wi-Fi signal, uptime |
| `ir.send {carrier, intro, repeat, count}` | Plays `intro` once, then `repeat` `count` times; replies when finished |
| `ir.hold {carrier, intro, repeat}` | Same, but `repeat` goes on until `ir.stop`; replies when started |
| `ir.stop` | Ends a hold after the current frame; fine when nothing is held |
| `ir.learn {timeout_ms}` | Records; replies with up to 4 frames and the gaps between them, or `timeout` |
| `ir.cancel` | Ends a learn |

  Times are microseconds, alternating on and off, starting with on and ending with
  the off time before the next frame. Limits: carrier 30–60 kHz, 512 times per
  list, `count` 0–20; anything outside is refused before any light is sent.
- **Hold safety.** The board itself stops a hold on link loss, on a new client, and
  after 10 s whatever happens (same limit as the server's `max_hold_ms`).
- Receiving is ignored while sending and for 100 ms afterwards (it hears itself).
- **Setup.** `firmware/setup.sh` (run by the owner in a terminal) flashes over USB,
  asks for the Wi-Fi name and password, and creates the token. They go over the USB
  serial line into the board's storage; the token is also written to a local file for
  the server. The password is never echoed, logged, or passed as a command argument.
  The script refuses any board whose MAC the owner did not pick from its list.
  My call: no captive portal, since the device is on USB at setup anyway.
- **Updates over Wi-Fi.** `POST /update` with the token writes the other app slot.
  The new version is kept only if it joins the Wi-Fi within 60 s; otherwise the
  board goes back to the old one.
- **Name on the network.** mDNS `myharmony-<last 4 of MAC>.local`; a fixed address
  from the router is recommended.

## Server

- **Connection.** `peripheral/link.py` keeps the WebSocket open and reconnects with
  waits of 1 to 30 s. Address in `MYHARMONY_IR_URL`, token in
  `MYHARMONY_IR_TOKEN_FILE`. Neither belongs in the YAML. Exactly one device. My call:
  the 2026-12-15 idea of several named peripherals waits until it is needed.
- **Driver `esp_ir`** (the name the importer already writes). No link, or no answer
  within 3 s, is a `DriverError` naming the device and command. `hold_start` is
  native through `ir.hold`; `get_state` is None. Commands are never queued for
  later: an old "power off" must not fire on reconnect.
- **Code formats** (`ir/`): pure functions that encode to times and decode from times.

| Format | For |
|---|---|
| `nec` (16-bit address or 8-bit plus complement, optional non-complement command), with its short repeat frame | LG; Apple TV |
| `denon` (15-bit, with its inverted second frame) and `kaseikyo` (48-bit) | Denon |
| `sirc` (12, 15, 20 bit) | Sony Blu-ray |
| `raw` | everything else, replayed as recorded |

  Stored under the command: `esp_ir: {protocol: nec, address: 4, command: 8}` or
  `esp_ir: {protocol: raw, carrier: 38000, intro: [...], repeat: [...]}`. The setup is
  refused (422) when a non-empty action is not a valid code. An empty `{}` stays
  valid and means "no code yet"; that is what the import produces.
- **Missing codes.** Before an activity, `fix`, "all off" or a multi-step button sends
  anything, every command in its plan is checked. My call:
  - A missing code for something the activity needs (power on, input, on_start and
    button steps): nothing is sent, and the error lists what is missing.
  - A missing **power-off** code for a device the activity does not use: that step is
    skipped and the result carries a warning. Otherwise one legacy device without codes
    would block every activity, because the planner also turns off devices whose state
    is unknown. The skipped device's state stays unknown.
  - `check` and `GET /api/devices` report missing codes too.
- **Hold keep-alive.** If the phone drops off the Wi-Fi, its "released" never arrives.
  So the web app confirms a held button every second, and the server stops a hold after
  2.5 s without confirmation. This covers native and repeated holds; the 10 s limits stay.
- **Codes stay out of change reports.** The `diff` in every write result shows a code as
  its format name only (`esp_ir: <nec code>`), also for undo and restore, and validation
  errors name the command without its values. The reason is a readable conversation and
  that Claude never copies codes by hand; the codes themselves are not secrets. The
  YAML from `GET /api/config`, which the web editor uses, is complete.
- **Simulation replaces all drivers**, real ones included, and opens no link. This
  settles the open question from 2026-12-16; `test_simulated.py` changes with it.

## Getting codes in

Every write goes through `ConfigService`, so history and undo apply. Codes are
stored under an existing command, or a new one. Nothing here sends IR.

1. **Learn:** `POST /api/devices/{id}/learn {command, timeout_ms=15000}`. One press.
   If the frames decode to a known format, it is stored. If not, a second press is asked
   for (`status: "again"`), and the two must match within 20 % before it is saved as `raw`.
   Replacing an existing code needs `replace: true`. The reply names the format, and
   any other command of this device that already has the same code ("same as
   PowerToggle": typical when a remote has one power button).
2. **From a collection:** `POST /api/devices/{id}/codes` with the text of a Flipper
   `.ir` file and a mapping `{our command: name in the file}`. Without a mapping it
   returns only the names in the file. Claude passes the file's path and does not
   need to open it. Flipper-IRDB is CC0; files are fetched on the
   Mac, and none are copied into the repo.
3. **Test:** `POST /api/devices/{id}/test {command}` sends one command once.

MCP tools for Claude: `learn_command`, `import_codes` (reads a file on the Mac),
`test_command` (needs permission, like `press_button`), and `describe_setup` gains the
device's link state and the missing codes. Claude sees format names, never the codes.

The Harmony Hub stays a possible source for codes that neither way provides; it uses the
same learn call at a time the owner picks.

## Testing

- Formats: known vectors, encode/decode round trips, ±20 % timing noise.
- Link and driver: against a fake board in Python that speaks the same messages,
  including drops in the middle of a hold or send.
- Missing-code rules, hold keep-alive (server and web), and diff redaction over every
  existing write tool.
- CI compiles the firmware for both boards.
- **Bench test** (script, both boards on USB, made-up addresses only): each format sent by
  the T-Embed is received and decoded from the Atom and the reverse; hold, stop, link
  loss during a hold, and the 10 s limit.
- **Room test** (at a time the owner confirms): from the rack position, LG power on and
  off and Denon volume, 20 sends each. If the T-Embed misses any, the Atom with
  the IR Unit takes over sending, which the server sees as a changed address only.

## License

This firmware contains no GPL code, so it is published under MIT like the rest.
The 2026-12-15 plan was GPL-2.0 because of the RF24 library. Whether the radio step uses
RF24 (then GPL) or a small driver of our own (then MIT) is decided in that step.

## Left to the builder

Module layout, JSON details beyond the table, error codes, exact script prompts.
