# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Afterglow, without a remote: needs `bridge.py setup` first (macOS).

    server/.venv/bin/pytest tools/afterglow-bridge
"""

import copy
import json
import subprocess
import sys
from pathlib import Path

import bridge
import pytest

BRIDGE = Path(bridge.__file__)
pytestmark = pytest.mark.skipif(not bridge.is_ready(), reason="run `bridge.py setup` first")


def run(*args):
    done = subprocess.run([sys.executable, BRIDGE, *map(str, args)], check=False, capture_output=True,
                          text=True)
    return done.returncode, json.loads(done.stdout)


def nec(n):
    """A made-up code: the NEC frame for address 0, command n, and its repeat mark."""
    bits = f"{n:08b}"[::-1]
    spaces = [1690 if b == "1" else 560 for b in
              "00000000" + "11111111" + bits + "".join("10"[int(b)] for b in bits)]
    frame = [9000, 4500] + [t for s in spaces for t in (560, s)] + [560]
    repeat = [9000, 2250, 560]
    return {"action": {"protocol": "nec", "address": 0, "command": n}, "carrier": 38000,
            "intro": [*frame, 110000 - sum(frame)], "repeat": [*repeat, 110000 - sum(repeat)]}


def cmd(device, command, repeat=1):
    return {"kind": "command", "device": device, "command": command, "repeat": repeat}


def device(name, dev_id, commands, first, power=None, inputs=None):
    return {"id": dev_id, "name": name, "inputs": inputs or {},
            "power": {"on": None, "off": None, "toggle": None, "warmup_ms": 0,
                      "always_on": power is None} | (power or {}),
            "commands": {c: nec(first + i) for i, c in enumerate(commands)}}


@pytest.fixture
def export():
    return {
        "schema": 1, "remote": "harmony-550", "profile": "harmony-550", "fingerprint": "x",
        "parts": {}, "names": {}, "left_out": [],
        "devices": [
            device("Screen", "tv", ["On", "Off", "Hdmi1", "Hdmi2", "Back"], 1,
                   {"on": "On", "off": "Off", "warmup_ms": 2000}, {"One": "Hdmi1", "Two": "Hdmi2"}),
            device("Amp", "amp", ["On", "Off", "Louder", "Softer", "Night"], 20,
                   {"on": "On", "off": "Off"}),
            device("Box", "box", ["Up", "Down", "Ok", "Menu"], 40)],
        "activities": [
            {"id": "films", "label": "Films", "on_start": [cmd("amp", "Night")],
             "devices": {"tv": {"input": "One"}, "amp": {"input": None}, "box": {"input": None}},
             "buttons": {"up": [cmd("box", "Up")], "down": [cmd("box", "Down")],
                         "ok": [cmd("box", "Ok")], "menu": [cmd("box", "Menu")],
                         "volume-up": [cmd("amp", "Louder")],
                         "volume-down": [cmd("amp", "Softer")],
                         "a": [cmd("amp", "Louder", 2), {"kind": "delay", "delay_ms": 500},
                               cmd("box", "Ok")]},
             "screen": [{"label": "Night", "steps": [cmd("amp", "Night")]},
                        {"label": "Both", "steps": [cmd("tv", "Back"), cmd("box", "Menu")]},
                        {"label": "Louder", "steps": [cmd("amp", "Louder")]},
                        {"label": "Softer", "steps": [cmd("amp", "Softer")]},
                        {"label": "Fifth", "steps": [cmd("box", "Ok")]}]},
            {"id": "games", "label": "Games", "on_start": [],
             "devices": {"tv": {"input": "Two"}, "amp": {"input": None}},
             "buttons": {"prev": [cmd("tv", "Back")], "menu": [cmd("tv", "Back")]},
             "screen": []}]}


def built(tmp_path, export, name="out"):
    source, out = tmp_path / f"{name}.json", tmp_path / f"{name}.ezhex"
    source.write_text(json.dumps(export))
    code, answer = run("build", source, out)
    return code, answer, out


def test_what_is_built_reads_back_the_same(tmp_path, export):
    code, answer, out = built(tmp_path, export)
    assert code == 0, answer
    assert 0 < answer["bytes"] < answer["limit"] == 327680
    code, read = run("describe", out)
    assert code == 0, read
    assert read["devices"] == ["Screen", "Amp", "Box"]
    films, games = read["activities"]
    assert (films["label"], games["label"]) == ("Films", "Games")
    assert films["screen"] == ["Night", "Both", "Louder", "Softer", "Fifth"]
    assert games["screen"] == []
    assert films["on"] == ["Screen", "Amp"]  # the box is always on
    assert films["start"] == [["Screen", "input One"], ["Amp", "Night"]]
    assert games["start"] == [["Screen", "input Two"]]
    assert films["buttons"] == {
        "up": [["Box", "Up"]], "down": [["Box", "Down"]], "ok": [["Box", "Ok"]],
        "menu": [["Box", "Menu"]], "volume-up": [["Amp", "Louder"]],
        "volume-down": [["Amp", "Softer"]],
        "a": [["Amp", "Louder"], ["Amp", "Louder"], ["Box", "Ok"]]}
    assert games["buttons"] == {"prev": [["Screen", "Back"]], "menu": [["Screen", "Back"]]}


def test_a_long_label_is_cut_not_refused(tmp_path, export):
    export["activities"][0]["label"] = "Filmabend123"
    export["activities"][0]["screen"][0]["label"] = "Nachtmodus12"
    code, answer, out = built(tmp_path, export)
    assert code == 0 and len(answer["cut"]) == 2
    films = run("describe", out)[1]["activities"][0]
    assert films["label"] == "Filmabend.." and films["screen"][0] == "Nachtmod.."


def test_anything_else_afterglow_would_leave_out_is_refused(tmp_path, export):
    export["activities"][0]["devices"]["tv"]["input"] = "Three"
    code, answer, out = built(tmp_path, export)
    assert code == 1 and "no input 'Three'" in answer["error"] and not out.exists()


def test_too_much_is_refused_with_the_size(tmp_path, export):
    extra = []
    for d in range(12):
        dev = copy.deepcopy(export["devices"][2])
        dev |= {"id": f"d{d}", "name": f"Dev {d}", "commands": {}}
        for i in range(200):  # long codes that share nothing
            times = [200 + (d * 7919 + i * 104729 + t * 613) % 9000 for t in range(200)]
            dev["commands"][f"C{i}"] = {"action": {"protocol": "raw"}, "carrier": 38000,
                                        "intro": times, "repeat": times}
        extra.append(dev)
    export["devices"] += extra
    code, answer, out = built(tmp_path, export)
    assert code == 1 and not out.exists()
    assert "327" in answer["error"].replace(",", "").replace(" ", "")


def test_unknown_schema_profile_and_command(tmp_path, export):
    assert "schema 2" in built(tmp_path, export | {"schema": 2})[1]["error"]
    assert "other" in built(tmp_path, export | {"profile": "other"})[1]["error"]
    code, answer = run("describe", tmp_path / "nothing.ezhex")
    assert code == 1 and answer["error"]


def test_same_compares_the_setup(tmp_path, export):
    first = built(tmp_path, export, "a")[2]
    export["activities"][0]["label"] = "Movies"
    other = built(tmp_path, export, "b")[2]
    assert run("same", first, first) == (0, {"same": True})
    assert run("same", first, other) == (0, {"same": False})


def test_whole_frames_are_sent_three_times_per_press():
    frame = [100, 200, 300, 400]
    code = {"action": {"protocol": "kaseikyo"}, "carrier": 37000, "intro": frame, "repeat": frame}
    assert bridge.signal("x", code)["sections"] == {"intro_pulses": 12, "repeat_pulses": 4}
    assert bridge.signal("x", code)["pulses_us"][:4] == [100, -200, 300, -400]
    once = bridge.signal("x", nec(1))
    assert once["sections"] == {"intro_pulses": 68, "repeat_pulses": 4}


@pytest.mark.parametrize("connected, says", [([], "No Harmony"), (["a", "b"], "2 Harmony")])
def test_nothing_is_opened_unless_exactly_one_remote_is_connected(monkeypatch, connected, says):
    monkeypatch.setattr(bridge, "_connected", lambda: connected)
    with pytest.raises(bridge.Refused, match=says), bridge._remote():
        pytest.fail("a remote was opened")
