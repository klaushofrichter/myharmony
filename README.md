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
| `web/` | Web app: iPhone remote and setup (Svelte) | MIT |
| `firmware/` | ESP32 firmware (IR, Bluetooth keyboard, remote radio) — later | GPL-2.0 |
| `deploy/` | Example Kubernetes manifests — later | MIT |
| `docs/` | Design and plans | MIT |

## Try it without hardware

Simulation mode accepts every command in your setup and sends nothing; the Setup
page's Log shows what would have been sent.

```bash
(cd web && npm ci && npm run build)
cd server
MYHARMONY_SIMULATE=1 MYHARMONY_SECRET=change-me MYHARMONY_WEB_DIR=../web/dist \
MYHARMONY_CONFIG=path/to/config.yaml MYHARMONY_STATE=/tmp/myharmony-state.json \
MYHARMONY_COOKIE_SECURE=0 MYHARMONY_BIND=0.0.0.0:8080 .venv/bin/python -m myharmony
```

Open `http://<this-computer>:8080` on the phone, log in with the secret, and use
Share → Add to Home Screen. `MYHARMONY_BIND=0.0.0.0` makes it reachable from the
LAN; leave it out to keep it on this computer only. `MYHARMONY_COOKIE_SECURE=0` is
only for plain HTTP like this; the deployed server uses HTTPS.

## Development

```bash
cd server
python3.14 -m venv .venv   # Python version: server/.python-version
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest

cd ../web            # Node: web/.nvmrc
npm ci
npm test && npm run check
npm run build && npm run test:e2e   # end-to-end, starts the server in simulation mode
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
