# Afterglow bridge

Puts a myharmony setup on a Harmony remote over USB, with
[Afterglow](https://github.com/harmonic-afterglow/afterglow).
Made for and tried on a Harmony 550, from a Mac with Apple silicon.

**License: GPL-3.0-or-later**, like Afterglow, which it imports. The rest of this repository is
MIT. The bridge is a program of its own: the other parts start it, give it files, and read the
JSON it prints. Keep it that way: import nothing from here, and copy nothing from here or from
Afterglow into the MIT parts.

You normally don't run it yourself; `tools/load-remote` does, with a backup before every write.

| Command | Answer on stdout |
|---|---|
| `setup` | `{ready}`; fetches Afterglow and its USB library when missing |
| `identify` | `{remotes: [{model, skin, firmware, profile}]}` |
| `build EXPORT OUT.ezhex` | `{bytes, limit, cut}`; `cut` has the labels that were shortened |
| `describe FILE` | `{devices, activities: [{label, on, start, screen, buttons}]}`, read from the file |
| `backup OUT` | `{sha256, bytes}`; reads the remote, never replaces a file |
| `write FILE` | `{sha256, bytes, verified}` |
| `same A B` | `{same}`; compares the setup in two files |

Progress goes to stderr. On failure the exit code is 1 and the answer is `{"error": "..."}`.
An export comes from `GET /api/remotes/harmony-550/export`.

- Versions are pinned: Afterglow by its commit id, the USB library by its SHA-256. Both go to
  `~/.local/share/myharmony/afterglow/` (or `$MYHARMONY_AFTERGLOW`).
- Codes are sent as the timings in the export. Codes that repeat whole frames (Denon, Kaseikyo,
  Sony) get three frames per press, as Logitech's own setups do.
- Another remote: add its keys to `KEYS`, and try `build` and `describe` before any `write`.

Tests, without a remote:

```
python3 tools/afterglow-bridge/bridge.py setup
server/.venv/bin/pytest tools/afterglow-bridge
```
