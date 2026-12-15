# myharmony

A local, open-source replacement for the Logitech Harmony Hub: one button
starts an "activity" (TV, AV receiver, Apple TV, ...), switches inputs with the
fewest changes, and routes remote buttons to the right device. Works with the
original Harmony Smart Control remote (via an ESP32 radio) and an iPhone web app.
No cloud, no Home Assistant required.

**Status:** early development.

## Layout

| Path | What | License |
|---|---|---|
| `server/` | Python service: activity engine, device drivers, HTTP API | MIT |
| `web/` | Web app (setup + remote) — later | MIT |
| `firmware/` | ESP32 firmware (IR, Bluetooth keyboard, remote radio) — later | GPL-2.0 |
| `deploy/` | Example Kubernetes manifests — later | MIT |
| `docs/` | Design and plans | MIT |

## Development

```bash
cd server
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```
