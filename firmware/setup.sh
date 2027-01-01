#!/usr/bin/env bash
# Sets up an IR device connected by USB. Run it in a terminal: it asks for the Wi-Fi password.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/esptool ]; then
  python3 -m venv .venv
  .venv/bin/pip install --quiet --disable-pip-version-check 'esptool>=5,<6' 'pyserial>=3.5'
fi
exec .venv/bin/python setup.py
