# myharmony

[![Release](https://img.shields.io/github/v/release/klaushofrichter/myharmony?label=release&color=blue)](https://github.com/klaushofrichter/myharmony/releases)
[![PR checks](https://github.com/klaushofrichter/myharmony/actions/workflows/checks.yml/badge.svg)](https://github.com/klaushofrichter/myharmony/actions/workflows/checks.yml)
<!-- Static assertion: GitHub publishes no endpoint for alert status. -->
[![Dependabot](https://img.shields.io/badge/dependabot-enabled-025E8C?logo=dependabot&logoColor=white)](https://github.com/klaushofrichter/myharmony/security/dependabot)
<!-- No version numbers in this README: the release badge and releases page carry them.
     The release badge reads "no releases" until the first release is cut. -->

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
python3.14 -m venv .venv   # Python version: server/.python-version && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```

## Check a configuration without hardware

```bash
cd server
.venv/bin/python -m myharmony check path/to/config.yaml              # every activity
.venv/bin/python -m myharmony check path/to/config.yaml --activity watch_apple_tv
```

For each activity this prints what would be sent when starting it from "all
off", when switching to it from every other activity, and when turning off. It
also prints what each remote button does and which buttons do nothing, then
lists warnings such as a missing power-on command, no warm-up time before input
switching, or devices no activity uses. It uses the same planner as the server,
so the output matches what the server will send.
