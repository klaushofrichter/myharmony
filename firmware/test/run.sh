#!/usr/bin/env bash
# Tests of the firmware's hardware-free parts, on this computer.
set -euo pipefail
cd "$(dirname "$0")"
out="$(mktemp -d)"
c++ -std=c++17 -Wall -Wextra -Werror test_protocol.cpp ../myharmony/protocol.cpp -o "$out/t"
"$out/t"
