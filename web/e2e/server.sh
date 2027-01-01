#!/usr/bin/env bash
# Starts the real server for the end-to-end tests: simulation mode, the test fixture
# config (no warm-up delays), a fresh state file, the built web app. Never real devices.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
tmp="$(mktemp -d)"
sed 's/warmup_ms: 3000/warmup_ms: 0/' "$repo/server/tests/fixtures/config-basic.yaml" > "$tmp/config.yaml"
py="${PYTHON:-$repo/server/.venv/bin/python}"
[ -x "$py" ] || py=python3
# one more activity, with more screen entries than fit on a page
"$py" - "$tmp/config.yaml" <<'PY'
import sys, yaml
path = sys.argv[1]
cfg = yaml.safe_load(open(path))
def entry(label, command):
    return {"label": label, "steps": [{"device": "avr", "command": command}]}
cfg["activities"]["movie_night"] = {
    "name": "Movie Night with Friends", "short_name": "Movies",
    "devices": {"avr": {"input": "MediaPlayer"}, "appletv": {}},
    "roles": {"volume": "avr", "navigation": "appletv"},
    "screen": [entry("Game", "InputGame"), entry("Player", "InputMediaPlayer"),
               entry("Louder", "VolumeUp"), entry("Softer", "VolumeDown"), entry("Quiet", "Mute")]}
yaml.safe_dump(cfg, open(path, "w"), sort_keys=False)
PY
export MYHARMONY_SIMULATE=1 MYHARMONY_SECRET="${E2E_SECRET:-e2e-secret}" \
  MYHARMONY_CONFIG="$tmp/config.yaml" MYHARMONY_STATE="$tmp/state.json" \
  MYHARMONY_WEB_DIR="$repo/web/dist" MYHARMONY_COOKIE_SECURE=0 \
  MYHARMONY_BIND="127.0.0.1:${E2E_PORT:-8765}"
exec "$py" -m myharmony
