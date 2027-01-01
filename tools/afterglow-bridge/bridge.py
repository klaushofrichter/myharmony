#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Puts a myharmony export on a Harmony remote, with Afterglow (README.md).

A separate program: myharmony starts it and reads the one JSON object it prints.

    bridge.py setup | identify | build EXPORT OUT | describe FILE
              backup OUT | write FILE | same A B
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

HOME = Path(os.environ.get("MYHARMONY_AFTERGLOW",
                           Path.home() / ".local/share/myharmony/afterglow"))
SOURCE, USB = HOME / "source", HOME / "usb"

AFTERGLOW = "https://github.com/harmonic-afterglow/afterglow.git"
COMMIT = "42db55a08f0ff6289358ca06e686da09374101ff"  # 0.3.0
USB_ZIP = ("https://github.com/harmonic-afterglow/afterglow-dump/releases/download/v0.3.2/"
           "afterglow-dump-macos-arm64.zip")
USB_SHA256 = "87694d00f6e942cc160a9a7f571b6f19587039065154aac36cce99553dc1e24f"
FRAMEWORKS = USB / "Afterglow Dump.app/Contents/Frameworks"

# The drawing's keys (myharmony's remote.json) -> Afterglow's names, per profile.
KEYS = {"harmony-550": {
    "stop": "Stop", "replay": "SkipBack", "skip": "SkipForward", "play": "Play",
    "record": "Record", "rewind": "Rewind", "forward": "FastForward", "pause": "Pause",
    "guide": "Guide", "info": "Info", "exit": "Exit", "menu": "Menu",
    "page-down": "PageDown", "page-up": "PageUp", "up": "DirectionUp", "down": "DirectionDown",
    "left": "DirectionLeft", "right": "DirectionRight", "ok": "Select",
    "volume-up": "VolumeUp", "volume-down": "VolumeDown", "mute": "VolumeMute",
    "channel-up": "ChannelUp", "channel-down": "ChannelDown", "prev": "PrevChannel",
    "enter": "NumberEnter", "a": "A", "b": "B", **{str(n): f"Number{n}" for n in range(10)}}}

# Receivers of these expect the same frame several times; Logitech's remotes send three.
WHOLE_FRAMES, FRAMES = {"denon", "kaseikyo", "sirc"}, 3


class Refused(Exception):
    """Something the person can read."""


def say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


# ---- getting Afterglow --------------------------------------------------------


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(SOURCE), *args], check=True, text=True,
                          stdout=subprocess.PIPE, stderr=sys.stderr).stdout.strip()


def _source_ready() -> bool:
    try:
        return (SOURCE / ".git").is_dir() and _git("rev-parse", "HEAD") == COMMIT \
            and not _git("status", "--porcelain")
    except (OSError, subprocess.CalledProcessError):
        return False


def is_ready() -> bool:
    return _source_ready() and any(FRAMEWORKS.glob("libconcord*.dylib"))


def setup() -> dict:
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise Refused("This computer is not supported yet: only Macs with Apple silicon are.")
    HOME.mkdir(parents=True, exist_ok=True)
    if not _source_ready():
        say("Fetching Afterglow")
        SOURCE.mkdir(exist_ok=True)
        _git("init", "--quiet")
        _git("fetch", "--quiet", "--depth", "1", AFTERGLOW, COMMIT)
        _git("checkout", "--quiet", "--force", "--detach", "FETCH_HEAD")
        if not _source_ready():
            raise Refused(f"Afterglow in {SOURCE} is not the expected version. "
                          "Remove that folder and try again.")
    if not any(FRAMEWORKS.glob("libconcord*.dylib")):
        say("Fetching the USB library")
        with tempfile.TemporaryDirectory(dir=HOME) as tmp:
            file = Path(tmp) / "usb.zip"
            with urllib.request.urlopen(USB_ZIP, timeout=60) as answer, file.open("wb") as out:
                shutil.copyfileobj(answer, out)
            if hashlib.sha256(file.read_bytes()).hexdigest() != USB_SHA256:
                raise Refused("The downloaded USB library is not the expected file.")
            shutil.rmtree(USB, ignore_errors=True)
            subprocess.run(["ditto", "-x", "-k", str(file), str(USB)], check=True)
    return {"ready": True}


def afterglow() -> None:
    """Make `import afterglow` work, with its USB library."""
    if not is_ready():
        raise Refused("Afterglow is missing: run `bridge.py setup` first.")
    sys.path.insert(0, str(SOURCE / "src"))
    sys._MEIPASS = str(FRAMEWORKS)  # where Afterglow looks for a library that came along


# ---- an export as an Afterglow project -------------------------------------------


def signal(name: str, code: dict) -> dict:
    """Always the timings: what the server decided to send, not Afterglow's own idea of it."""
    intro, repeat = code["intro"], code["repeat"]
    if code["action"].get("protocol") in WHOLE_FRAMES and len(intro) < FRAMES * len(repeat):
        intro = repeat * FRAMES
    pulses = [t if i % 2 == 0 else -t for part in (intro, repeat) for i, t in enumerate(part)]
    return {"schema": "afterglow-ir-signal/1", "kind": "waveform", "name": name,
            "carrier_hz": code["carrier"], "pulses_us": pulses,
            "sections": {"intro_pulses": len(intro), "repeat_pulses": len(repeat)}}


def _steps(steps: list[dict]) -> list[list]:
    """A wait on a 5xx holds back one device, so it is written for every device that
    something is sent to afterwards."""
    out = []
    for i, step in enumerate(steps):
        if step["kind"] == "command":
            out += [["command", step["device"], step["command"]]] * step["repeat"]
        elif step["kind"] == "delay":
            later = dict.fromkeys(s["device"] for s in steps[i + 1:] if s["kind"] == "command")
            out += [["delay", device, step["delay_ms"]] for device in later]
        else:
            raise Refused(f"a step of kind {step['kind']!r} cannot be put on a remote")
    return out


def _device(dev: dict) -> dict:
    power = dev["power"]
    out = {"schema": "afterglow-project-device/1", "id": dev["id"], "type": "Misc",
           "mfr": "", "model": "", "label": dev["name"],
           "commands": [[name, name, "", "", None] for name in dev["commands"]],
           "signals": {name: signal(name, code) for name, code in dev["commands"].items()}}
    if dev["inputs"]:
        out["inputs"] = [[name, command] for name, command in dev["inputs"].items()]
    if not any(power.get(k) for k in ("on", "off", "toggle")) or power.get("always_on"):
        return out | {"always_on": True}
    for ours, theirs in (("on", "power_on_cmd"), ("off", "power_off_cmd"),
                         ("toggle", "power_cmd")):
        if power.get(ours):
            out[theirs] = power[ours]
    return out | {"power_delay": power["warmup_ms"]}


def project(export: dict, out: Path) -> dict:
    if export.get("schema") != 1:
        raise Refused(f"This export has schema {export.get('schema')}; only 1 is known here. "
                      "Update the bridge.")
    keys = KEYS.get(export["profile"])
    if keys is None:
        raise Refused(f"The profile {export['profile']!r} is not known here.")
    activities = []
    for act in export["activities"]:
        unknown = set(act["buttons"]) - set(keys)
        if unknown:
            raise Refused(f"keys not known here: {', '.join(sorted(unknown))}")
        activities.append({
            "id": act["id"], "label": act["label"], "type": "VirtualTelevisionN",
            "power_on_devices": list(act["devices"]),
            "enter": [["input", dev, target["input"]] for dev, target in act["devices"].items()
                      if target["input"] is not None] + _steps(act["on_start"]),
            "hard_macros": {keys[key]: _steps(steps) for key, steps in act["buttons"].items()},
            "soft_buttons": [{"label": e["label"], "macro": _steps(e["steps"])}
                             for e in act["screen"]]})
    return {"devices": [_device(d) for d in export["devices"]], "activities": activities,
            "settings": {"remote": export["profile"], "out_file": str(out)}}


def _shortened(notes: list[str]) -> dict[str, str]:
    """Labels that are too long for the screen -> what Afterglow makes of them."""
    found = (re.match(r"(['\"])(.+?)\1 is drawn as (['\"])(.+?)\3 on ", n) for n in notes)
    return {m[2]: m[4] for m in found if m}


def build(export_file: str, out_file: str) -> dict:
    afterglow()
    from afterglow import prewrite, remotes, space
    from afterglow.build_service import ConfigBuildService

    out = Path(out_file).resolve()
    if out.suffix != ".ezhex":
        raise Refused("the file to build must end in .ezhex")
    export = json.loads(Path(export_file).read_text())
    made = project(export, out)
    limit = remotes.get(export["profile"]).space["measures"][0]["true"]
    service = ConfigBuildService(SOURCE, say, record=False)
    try:
        result = service.build_result(made)
        if short := _shortened(result.changes.get("skipped") or []):
            # An activity's name is cut in the list but not in its title, and is then not
            # recognized when read back: use the short name in both places.
            for act in made["activities"]:
                act["label"] = short.get(act["label"], act["label"])
            say(f"Shortened: {', '.join(short.values())}")
            result = service.build_result(made)
    except space.TooBig as e:
        raise Refused(f"Too much for this remote, which holds {limit} bytes: {e}") from e
    notes = result.changes.get("skipped") or []
    if lost := [note for note in notes if not _shortened([note])]:
        Path(result.artifact).unlink(missing_ok=True)
        raise Refused("Afterglow would leave something out: " + "; ".join(lost))
    prewrite.file_checks(result.artifact)
    return {"bytes": len(_payload(out)), "limit": limit, "cut": short}


# ---- reading files -----------------------------------------------------------------


def _payload(file: Path) -> bytes:
    from afterglow import ezhex
    return ezhex.read(Path(file).read_bytes())[1]


def describe(file: str) -> dict:
    afterglow()
    from afterglow import backends, ezhex
    from afterglow.backends.harmony_555 import activities, devices
    from afterglow.backends.harmony_555.keys import Keypad

    profile = ezhex.profile_of(file)
    if profile is None or profile.id not in KEYS:
        raise Refused("this file is not for a remote that is known here")
    with tempfile.TemporaryDirectory() as tmp:
        ezhex.unpack(file, tmp, log=lambda *_: None)
        read = backends.get(profile.backend).import_project(tmp, profile, {}).project
    keypad = Keypad.of(profile)
    lowered = devices.lowered_devices(read, keypad)
    ours = {theirs: key for key, theirs in KEYS[profile.id].items()}

    names = {c["command_id"]: c["name"] for d in lowered for c in d["commands"]}

    def sends(steps: list[tuple]) -> list[list[str]]:
        out = []
        for kind, device, *what in steps:
            if kind == "send":
                # a code sent in sequences too has a copy there, read back with this ending
                did = names[what[0]].removesuffix(" (press)")
            elif kind == "input":
                did = "input " + lowered[device]["inputs"]["values"][what[0]]
            else:
                continue  # a wait
            out.append([lowered[device]["label"], did])
        return out

    plan = activities.plan(read, lowered, keypad)
    return {"devices": [d["label"] for d in lowered],
            "activities": [{"label": a["label"], "on": [lowered[i]["label"] for i in a["on"]],
                            "start": sends(a["sequence"]),
                            "screen": [b[0] for b in a["buttons"] if b],
                            "buttons": {ours.get(name, name): sends(steps)
                                        for code, steps in a["keys"].items()
                                        if (name := keypad.name_of(code))}}
                           for a in plan["activities"]]}


def same(a: str, b: str) -> dict:
    afterglow()
    short, long = sorted((_payload(Path(a)), _payload(Path(b))), key=len)
    # a remote may hand back its empty memory after the setup as well
    return {"same": bool(short) and long.startswith(short) and not long[len(short):].strip(b"\xff")}


# ---- the remote --------------------------------------------------------------------


def _connected() -> list[str]:
    """The Harmony remotes on USB, by the name they give themselves."""
    found = []

    def walk(items: list) -> None:
        for item in items:
            if item.get("idVendor") == 0x046D and 0xC110 <= item.get("idProduct", 0) <= 0xC14F:
                found.append(item.get("USB Product Name", "Harmony"))
            walk(item.get("IORegistryEntryChildren", []))
    raw = subprocess.run(["ioreg", "-p", "IOUSB", "-l", "-a"], check=True,
                         stdout=subprocess.PIPE).stdout
    tree = plistlib.loads(raw) if raw else []
    walk(tree if isinstance(tree, list) else [tree])
    return found


@contextlib.contextmanager
def _remote():
    connected = _connected()
    if len(connected) != 1:
        raise Refused("No Harmony remote is connected." if not connected else
                      f"{len(connected)} Harmony remotes are connected; leave only one.")
    from afterglow import concord
    with concord.Remote() as remote:
        yield remote


def _profile(skin: int) -> str | None:
    from afterglow import remotes
    return next((id_ for id_ in KEYS if remotes.get(id_).skin == skin), None)


def identify() -> dict:
    afterglow()
    connected = _connected()
    if len(connected) != 1:
        return {"remotes": [{"model": name, "skin": None, "firmware": None, "profile": None}
                            for name in connected]}
    with _remote() as remote:
        who = remote.identity()
    return {"remotes": [{k: who[k] for k in ("model", "skin", "firmware")}
                        | {"profile": _profile(who["skin"])}]}


def _progress():
    last = [None]

    def show(stage, *_):
        if stage != last[0]:
            last[0] = stage
            say(f"  {stage}")
    return show


def _sum(file: Path) -> dict:
    payload = _payload(file)
    return {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}


def backup(out_file: str) -> dict:
    afterglow()
    out = Path(out_file).resolve()
    if out.exists():
        raise Refused(f"{out} exists already; a backup is never replaced")
    with _remote() as remote:
        remote.identity()  # the library cannot read before it knows the model
        remote.save_config(out, _progress())
    return _sum(out)


def write(file: str) -> dict:
    afterglow()
    from afterglow import prewrite
    source = Path(file).resolve()
    prewrite.file_checks(source)
    with _remote() as remote:
        remote.write_config(source, _progress())  # refuses a file for another model
        verified = bool(remote.last_write_verified)
        for problem in (remote.last_restart_error, remote.last_clock_error):
            if problem:
                say(f"Note: {problem}")
    return _sum(source) | {"verified": verified}


COMMANDS = {"setup": (setup, 0), "identify": (identify, 0), "build": (build, 2),
            "describe": (describe, 1), "backup": (backup, 1), "write": (write, 1),
            "same": (same, 2)}


def main(argv: list[str]) -> int:
    name, *args = argv or [""]
    if name not in COMMANDS or len(args) != COMMANDS[name][1]:
        say(__doc__)
        answer, code = {"error": "unknown command"}, 1
    else:
        try:
            with contextlib.redirect_stdout(sys.stderr):  # stdout is for the answer alone
                answer, code = COMMANDS[name][0](*args), 0
        except Exception as e:  # noqa: BLE001 - whatever it is, the caller gets one answer
            answer, code = {"error": str(e) or type(e).__name__}, 1
    print(json.dumps(answer))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
