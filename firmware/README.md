# myharmony IR device

Firmware for a small ESP32-S3 board that plays and records infrared for the
myharmony server. The board knows nothing about TVs or activities: it gets lists of
on and off times. MIT license, no third-party libraries beyond the Arduino ESP32 core.

| Board | Build name |
|---|---|
| LILYGO T-Embed CC1101 Plus | `t-embed` |
| M5Stack AtomS3 Lite with the IR Unit on its Grove port | `atoms3-lite` |

## Build and test

```bash
firmware/build.sh t-embed        # needs arduino-cli and the esp32:esp32 core 3.3.11
firmware/test/run.sh             # the parts that need no board
```

`bench.py` checks two boards against each other: on USB, 20 to 50 cm apart, facing
each other. It sends made-up codes only.

```bash
PYTHONPATH=server/src python firmware/bench.py <port 1> <port 2>   # needs pyserial
```

Last run, 2026-12-31: every format 10/10 in both directions, all hold and limit
checks passed.

## Messages

JSON, one message per WebSocket text frame (`/ws`) or per line over USB. Every request
has an `id` and a `type` and gets one answer with the same `id`, and `ok: true` or
`ok: false` with `error` and `message`. Times are microseconds: on, off, on, off, ...

| Request | Fields | Answer |
|---|---|---|
| `hello` | | `protocol`, `board`, `version`, `mac`, `features`, `rssi`, `uptime_s` |
| `ir.send` | `carrier`, `intro`, `repeat`, `count` | when it has been played |
| `ir.hold` | `carrier`, `intro`, `repeat` | when it starts; ends with `ir.stop`, another signal, a lost connection, or after 10 s |
| `ir.stop` | | when nothing is playing |
| `ir.learn` | `timeout_ms` | `frames`, `gaps`; or error `timeout` |
| `ir.cancel` | | ends `ir.learn` |
| `wifi.set` (USB only) | `ssid`, `password`, `token` | |
| `wifi.status` (USB only) | | `connected`, `address`, `name` |

Errors: `invalid`, `unknown_type`, `busy`, `timeout`, `cancelled`.
