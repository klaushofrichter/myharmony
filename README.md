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
| `firmware/` | ESP32 firmware: infrared now; Bluetooth keyboard and remote radio later | MIT |
| `deploy/` | Example Kubernetes manifests — later | MIT |
| `tools/afterglow-bridge/` | Loads a setup onto a Harmony 550; a separate program | GPL-3.0 |
| `docs/` | Design, plans, and guides for extending it | MIT |

To add a remote, a device or a driver, or to let an agent do it, start with
[AGENTS.md](AGENTS.md).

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

## The Remote page, and loading a real remote

The Remote tab shows a picture of a remote. In "Use", a click sends the command; in
"Customize", it changes what the key does, for this app and every remote.

A Harmony 550 can carry the setup itself and then works without the server. Connect it
to the computer by USB and ask Claude to *"load my Harmony 550"*, or run:

```bash
tools/load-remote harmony-550 --dry-run   # build and check only
tools/load-remote harmony-550
```

It needs `MYHARMONY_URL` and `MYHARMONY_SECRET_FILE` (see below). It backs up what is on
the remote to `~/.local/share/myharmony/backups/`, writes, reads the remote back and
compares. `--restore <backup>` puts an old state back. The first run downloads
[Afterglow](https://github.com/harmonic-afterglow/afterglow), a separate GPL program that does the
writing.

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

## Infrared

An ESP32 board with an infrared LED and receiver sends the codes; `firmware/` has
its software and how to set it up. Tell the server where it is:

```bash
export MYHARMONY_IR_URL=ws://<ir-device>/ws
export MYHARMONY_IR_TOKEN_FILE=~/.config/myharmony/ir-token   # written by firmware/setup.sh
```

An imported Harmony setup has command names but no codes. With Claude there are two
ways to fill them in, and both can be undone:

- *"Learn the LG power button"*: point the old remote at the IR device and press the
  button when Claude says so. Your equipment may react to the press as well.
- *"Get the codes for my Denon from Flipper-IRDB"*: Claude fetches a public code file
  and stores the commands you need. Try them before relying on them.

An activity with a missing code sends nothing and says which one is missing. Only a
missing "off" code of a device the activity doesn't use is skipped, with a warning.

## Denon and Marantz receivers over the network

The server can control the receiver without infrared, and notices when it does not follow. Set
Network > Network Control to "Always On" in the receiver's menu, give it a fixed address in your
router, and start the server with:

```bash
export MYHARMONY_DENON_HOST=<receiver-address>
```

Then tell Claude *"control the Denon over the network"*. The infrared codes stay in the setup, for
remotes that have only infrared. Tested with an AVR-X2700H.

## Configure by talking to Claude

Instead of editing the setup, tell Claude Code what you want, for example
*"Create an activity called Netflix that uses the Apple TV on the TV"* or
*"make the TV handle volume in Play PS5"*. Claude reads the setup, makes the
change, and tells you what changed. Every change is checked by the server
before it is saved, and can be undone ("undo that").

The repo's `.mcp.json` starts a small local MCP server (`myharmony-mcp`) that
talks to the myharmony server's API. Set it up once:

```bash
cd server && .venv/bin/pip install -e '.[mcp]'
echo '<secret>' > ~/.config/myharmony-secret && chmod 600 ~/.config/myharmony-secret
export MYHARMONY_URL=<server-url>                       # e.g. http://127.0.0.1:8080
export MYHARMONY_SECRET_FILE=~/.config/myharmony-secret
claude                                                  # in the repo; approve the "myharmony" server
```

Keep the secret file outside the repo. Changing the setup never sends anything
to a device. Only `start_activity`, `press_button` and `test_command` do, and Claude Code asks
before each use; don't allow them permanently unless the server runs in
simulation mode. Opening an app such as Netflix by its name isn't possible yet: that needs
an Apple TV network driver. By infrared, a button can open an app by its place on the Apple
TV's home screen.

The same API works from curl, e.g.:

```bash
H="Authorization: Bearer $(cat ~/.config/myharmony-secret)"
curl -H "$H" <server-url>/api/devices                    # devices, inputs, commands
curl -H "$H" -X PATCH -H 'content-type: application/json' \
     -d '{"name": "Apple TV"}' '<server-url>/api/activities/watch_appletv?dry_run=true'
curl -H "$H" <server-url>/api/history                    # saved versions
curl -H "$H" -X POST <server-url>/api/history/undo
```

Every write takes `?dry_run=true` (preview only) and an optional
`If-Match: <revision>` (refused with 409 if the setup changed meanwhile).
