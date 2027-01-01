#!/usr/bin/env bash
# Builds the firmware: build.sh t-embed | atoms3-lite
# Result: build/<board>/myharmony.ino.merged.bin (USB) and myharmony.ino.bin (update)
set -euo pipefail
cd "$(dirname "$0")"
core=3.3.11
case "${1:-}" in
  t-embed)     define=BOARD_T_EMBED;     flash=16M; parts=app3M_fat9M_16MB ;;
  atoms3-lite) define=BOARD_ATOMS3_LITE; flash=8M;  parts=default_8MB ;;
  *) echo "usage: build.sh t-embed | atoms3-lite" >&2; exit 2 ;;
esac
if ! arduino-cli core list | grep -q "^esp32:esp32 *$core "; then
  echo "needs the ESP32 core: arduino-cli core install esp32:esp32@$core" >&2
  echo "(add https://espressif.github.io/arduino-esp32/package_esp32_index.json with" >&2
  echo " arduino-cli config add board_manager.additional_urls)" >&2
  exit 1
fi
arduino-cli compile --warnings default \
  -b "esp32:esp32:esp32s3:CDCOnBoot=cdc,USBMode=hwcdc,FlashSize=$flash,PartitionScheme=$parts" \
  --build-property "compiler.cpp.extra_flags=-D$define" \
  --build-path "$PWD/build/work-$1" --output-dir "$PWD/build/$1" myharmony
# the small file that selects the first program slot, needed for a complete install
cp "$(arduino-cli config get directories.data)/packages/esp32/hardware/esp32/$core/tools/partitions/boot_app0.bin" "build/$1/"
