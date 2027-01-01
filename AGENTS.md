# For agents working on myharmony

myharmony replaces a Logitech Harmony Hub. A server knows the devices, the activities and what
each button does. A web app and real remotes are ways to press those buttons. Everything lives
in one setup; no remote or app has a setup of its own.

## Where things are

| Path | What |
|---|---|
| `server/src/myharmony/config/` | the setup: its model, checks, edits and history |
| `server/src/myharmony/engine/` | plans an activity switch and sends it, one step at a time |
| `server/src/myharmony/drivers/` | how commands reach devices |
| `server/src/myharmony/remotes/` | one folder of data per remote: keys and drawing |
| `server/src/myharmony/mcp_server.py` | the tools Claude uses to change the setup |
| `web/src/` | the web app (Svelte) |
| `firmware/` | the infrared device (ESP32) |
| `tools/afterglow-bridge/` | loads a Harmony 550; GPL-3.0, a separate program |
| `docs/superpowers/specs/` | why things are the way they are |

## Extend it

- [Add a remote](docs/extending/add-a-remote.md): two data files, no code.
- [Add a device](docs/extending/add-a-device.md), such as a TV: data in the owner's setup, no code.
- [Add a driver](docs/extending/add-a-driver.md): code, when a device cannot be reached by
  infrared.

## Run and test

`README.md` has the installation and how to start the server in simulation mode, which
sends nothing. What must pass before a commit:

```bash
cd server
.venv/bin/ruff check . --config pyproject.toml ../tools
.venv/bin/pytest -q
cd ../web
npm run check && npm test
npm run build && npm run test:e2e
```

Write the test first and see it fail. `.github/workflows/checks.yml` runs the same checks.

## Rules

- **Nothing is sent to a real device unless the owner asked for it now.** That covers pressing
  buttons, starting activities, testing codes, pairing, and loading a remote. Use simulation
  mode and the fakes in `server/tests/` for everything else.
- **This repository is public.** No addresses, host names, serial numbers, Wi-Fi names, tokens
  or account data, and no setup of a real home: use made-up ones.
- **Codes stay out of sight.** Infrared codes never appear in answers of the tools, in errors or
  in logs, and codes from archives are not copied into the repository. Tests make their own.
- **Licenses.** The project is MIT. Code under another license is not copied in. What needs
  GPL code is a separate program in its own folder under `tools/` with its own license, and is
  only run, never imported. No manufacturer's artwork, logos or photos.
- **The owner does not write configuration.** They say what they want, and the tools or the
  web app save it. Error messages are for them: say what is wrong and what to do, in plain words.
- `main` is protected: work on a branch, open a pull request, and let the owner merge it.
