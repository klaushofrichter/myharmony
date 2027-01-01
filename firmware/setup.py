"""Sets up an IR device on USB: backup, firmware, Wi-Fi. Run it with setup.sh.

The Wi-Fi password and the token go over the cable to the board only: they are never
printed, logged, or passed to another program.
"""

from __future__ import annotations

import getpass
import json
import secrets
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ESPRESSIF = (0x303A, 0x1001)  # USB ids of an ESP32-S3's own USB port
TOKEN_FILE = Path.home() / ".config" / "myharmony" / "ir-token"
BUILDS = {"16MB": "t-embed", "8MB": "atoms3-lite"}  # the two supported boards, by flash size


class Failed(Exception):
    pass


def usb_boards() -> list[tuple[str, str]]:
    """(port, MAC) of connected ESP32 boards, from the USB list: opens none of them."""
    from serial.tools import list_ports
    return [(p.device, (p.serial_number or "").lower()) for p in list_ports.comports()
            if (p.vid, p.pid) == ESPRESSIF]


def run_command(command: list) -> str:
    done = subprocess.run([str(c) for c in command], capture_output=True, text=True, check=False)
    if done.returncode:
        raise Failed(f"{Path(str(command[0])).name} failed:\n{(done.stdout + done.stderr)[-1500:]}")
    return done.stdout


def talk_usb(port: str, message: dict) -> dict:
    import serial
    line = serial.Serial()
    line.port, line.baudrate, line.timeout, line.dtr, line.rts = port, 115200, 0.2, True, False
    with line:
        line.reset_input_buffer()
        line.write(json.dumps({"id": 1, **message}).encode() + b"\n")
        end, text = time.monotonic() + 5, b""
        while time.monotonic() < end:
            text += line.read(4096)
            for row in text.split(b"\n")[:-1]:
                if row.startswith(b"{"):
                    return json.loads(row)
    raise Failed("the board does not answer")


def value(text: str, name: str) -> str:
    return next((row.split(":", 1)[1].strip() for row in text.splitlines()
                 if row.startswith(name + ":")), "")


def choose(boards, ask, say) -> tuple[str, str]:
    if not boards:
        raise Failed("No board found. Connect it with a USB data cable and try again.")
    for i, (port, mac) in enumerate(boards, 1):
        say(f"  {i}. {mac}  ({port})")
    answer = ask(f"Which board? Its firmware will be replaced [1-{len(boards)}]: ").strip()
    if not answer.isdigit() or not 1 <= int(answer) <= len(boards):
        raise Failed("Nothing chosen, nothing changed.")
    return boards[int(answer) - 1]


def read_token(path: Path) -> str:
    if path.exists():
        return path.read_text().strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    path.touch(mode=0o600)
    path.write_text(token + "\n")
    return token


def set_up(boards, run, ask, ask_secret, talk, say, sleep, token_file, backups) -> None:
    port, mac = choose(boards(), ask, say)
    esptool = [sys.executable, "-m", "esptool", "--port", port]
    chip = run([*esptool, "flash-id"])
    if value(chip, "MAC").lower() != mac:
        raise Failed("The board on that port is not the one you chose. Nothing was changed.")
    size = value(chip, "Detected flash size")
    if size not in BUILDS:
        raise Failed(f"Not a supported board (flash size {size or 'unknown'}).")
    build = BUILDS[size]
    say(f"Board type: {build}")
    name = ask("Wi-Fi name (2.4 GHz): ").strip()
    password = ask_secret("Wi-Fi password (not shown): ")

    say("Building the firmware ...")
    run([HERE / "build.sh", build])
    plain = mac.replace(":", "")
    if not list(backups.glob(f"{plain}-*.bin")):
        say("Saving what is on the board now (takes a minute or two) ...")
        backups.mkdir(parents=True, exist_ok=True)
        part = backups / f"{plain}.part"
        run([*esptool, "read-flash", "0", "ALL", part])
        part.rename(backups / f"{plain}-{date.today()}.bin")
    say("Writing the firmware ...")
    out = HERE / "build" / build
    run([*esptool, "write-flash", "0x0", out / "myharmony.ino.bootloader.bin",
         "0x8000", out / "myharmony.ino.partitions.bin", "0xe000", out / "boot_app0.bin",
         "0x10000", out / "myharmony.ino.bin"])
    sleep(3)
    answer = talk(port, {"type": "wifi.set", "ssid": name, "password": password,
                         "token": read_token(token_file)})
    if not answer.get("ok"):
        raise Failed(f"The board refused the settings: {answer.get('message')}")
    say("Joining the Wi-Fi ...")
    for _ in range(20):
        sleep(1)
        status = talk(port, {"type": "wifi.status"})
        if status.get("connected"):
            break
    else:
        raise Failed("The board could not join the Wi-Fi. Check the name and password (and that "
                     "the network has 2.4 GHz), then run this again.")
    say("Done. Give the board a fixed address in your router, then start the server with:")
    say(f"  export MYHARMONY_IR_URL=ws://{status['address']}/ws")
    say(f"  export MYHARMONY_IR_TOKEN_FILE={token_file}")


def main(*, boards=usb_boards, run=run_command, ask=input, ask_secret=getpass.getpass,
         talk=talk_usb, say=print, sleep=time.sleep,
         token_file=TOKEN_FILE, backups=HERE.parent / "backup" / "firmware") -> int:
    try:
        set_up(boards, run, ask, ask_secret, talk, say, sleep, token_file, backups)
    except Failed as e:
        say(str(e))
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
