"""What a loader gets: only what the remote can do, and whether it has changed since."""

import json

import pytest

from myharmony import remotes
from myharmony.config.model import Config
from myharmony.engine.state import Loaded
from myharmony.export import export, load_status
from myharmony.ir import codes


@pytest.fixture
def raw(basic_raw):
    """The basic setup with infrared codes for everything but the PS5."""
    n = 0
    for dev_id, dev in basic_raw["devices"].items():
        if dev_id == "ps5":
            continue
        dev["drivers"] = ["esp_ir", "fake"]
        for cmd in dev["commands"]:
            n += 1
            dev["commands"][cmd] = {"esp_ir": {"protocol": "nec", "address": 1, "command": n}}
    return basic_raw


def made(raw, remote="harmony-550"):
    return export(Config.model_validate(raw), remotes.load_all()[remote])


def activity(result, act_id="watch_appletv"):
    return next(a for a in result["activities"] if a["id"] == act_id)


def device(result, dev_id):
    return next(d for d in result["devices"] if d["id"] == dev_id)


def cmd(dev, command, repeat=1):
    return {"kind": "command", "device": dev, "command": command, "repeat": repeat}


def left(result):
    return {item["where"]: item["reason"] for item in result["left_out"]}


def test_role_defaults_become_steps_under_the_drawings_keys(raw):
    raw["activities"]["watch_appletv"]["short_name"] = "TV"
    result = made(raw)
    act = activity(result)
    assert result["schema"] == 1 and result["remote"] == result["profile"] == "harmony-550"
    assert act["label"] == "TV" and act["buttons"]["ok"] == [cmd("appletv", "Select")]
    assert act["buttons"]["volume-up"] == [cmd("avr", "VolumeUp")]
    assert "guide" not in act["buttons"]  # does nothing
    assert act["devices"]["avr"] == {"input": "MediaPlayer"}
    assert act["devices"]["appletv"] == {"input": None}


def test_devices_carry_their_power_inputs_and_the_timings_in_use(raw):
    raw["activities"].pop("play_ps5")
    avr = device(made(raw), "avr")
    assert avr["power"] == {"on": "PowerOn", "off": "PowerOff", "toggle": None,
                            "warmup_ms": 3000, "always_on": False}
    assert avr["inputs"] == {"MediaPlayer": "InputMediaPlayer"}
    assert "InputGame" not in avr["commands"]
    action = raw["devices"]["avr"]["commands"]["Mute"]["esp_ir"]
    signal = codes.encode(action)
    assert avr["commands"]["Mute"] == {"action": action, "carrier": signal.carrier,
                                       "intro": signal.intro, "repeat": signal.repeat}


@pytest.mark.parametrize("step, reason", [
    ({"device": "ps5", "command": "PowerOn"}, "not sent by infrared"),
    ({"device": "avr", "command": "Mute"}, "no infrared code"),
    ({"device": "tv", "state": "power", "equals": "on"}, "cannot wait"),
    ({"device": "tv", "command": "VolumeUp", "hold_ms": 900}, "cannot hold")])
def test_a_sequence_the_remote_cannot_do_is_left_out_as_a_whole(raw, step, reason):
    act = raw["activities"]["watch_appletv"]
    raw["devices"]["avr"]["commands"]["Mute"] = {"esp_ir": {}}
    steps = [{"device": "avr", "command": "VolumeUp"}, step]
    act |= {"buttons": {"Guide": steps}, "screen": [{"label": "Both", "steps": steps}],
            "on_start": steps}
    result = made(raw)
    exported = activity(result)
    assert "guide" not in exported["buttons"] and exported["screen"] == []
    assert exported["on_start"] == [cmd("avr", "VolumeUp")]  # the rest is still useful
    for where in ("Guide", "screen entry 'Both'", "at the start"):
        assert reason in left(result)[f"Watch Apple TV: {where}"]


def test_possible_sequences_keep_their_order_and_repeats(raw):
    raw["activities"]["watch_appletv"]["screen"] = [{"label": "Loud", "steps": [
        {"device": "avr", "command": "VolumeUp", "repeat": 3}, {"delay_ms": 500},
        {"device": "avr", "command": "Mute"}]}]
    assert activity(made(raw))["screen"] == [{"label": "Loud", "steps": [
        cmd("avr", "VolumeUp", 3), {"kind": "delay", "delay_ms": 500}, cmd("avr", "Mute")]}]


def test_power_and_inputs_without_a_code_are_listed(raw):
    for name in ("PowerOff", "InputGame"):
        raw["devices"]["avr"]["commands"][name] = {"esp_ir": {}}
    result = made(raw)
    assert device(result, "avr")["power"]["off"] is None
    assert activity(result, "play_ps5")["devices"]["avr"] == {"input": None}
    assert {"Denon AV Receiver: turning off", "Play PS5: Denon AV Receiver input 'Game'",
            "PlayStation 5: turning on", "PlayStation 5: turning off"} <= set(left(result))


def test_global_buttons_and_off_steps_are_always_listed(raw):
    raw["off_steps"] = [{"device": "avr", "command": "Mute"}]
    raw["global_buttons"]["Menu"] = "watch_appletv"
    result = made(raw)
    assert {"Every activity: Menu", "Every activity: Off", "After turning off"} <= set(left(result))
    assert "menu" not in activity(result)["buttons"]


def test_only_the_remotes_activities_in_its_order(raw):
    raw["remotes"] = {"harmony-550": {"activities": ["play_ps5"]}}
    result = made(raw)
    assert [a["id"] for a in result["activities"]] == ["play_ps5"]
    assert "appletv" not in {d["id"] for d in result["devices"]}


def reordered(value):
    if isinstance(value, dict):
        return {k: reordered(value[k]) for k in reversed(value)}
    return value


def test_fingerprint_follows_the_content_only(raw):
    raw["remotes"] = {"harmony-550": {"activities": ["watch_appletv"]}}
    before = made(raw)["fingerprint"]
    assert made(reordered(raw))["fingerprint"] == before
    raw["activities"]["play_ps5"]["name"] = "Games"  # not on this remote
    raw["devices"]["avr"]["commands"]["InputGame"]["esp_ir"]["command"] = 99  # not used there
    assert made(raw)["fingerprint"] == before
    raw["devices"]["avr"]["commands"]["Mute"]["esp_ir"]["command"] = 99
    assert made(raw)["fingerprint"] != before


def loaded(result):
    return Loaded(at="2027-01-01T00:00:00Z",
                  **{k: result[k] for k in ("fingerprint", "parts", "names")})


def test_load_status(raw):
    first = made(raw)
    assert load_status(None, first) == {"status": "never", "at": None, "differs": []}
    was = loaded(first)
    assert load_status(was, first) == {"status": "current", "at": was.at, "differs": []}
    unknown = Loaded(fingerprint=None, at=was.at)
    assert load_status(unknown, first) == {"status": "unknown", "at": was.at, "differs": []}

    raw["activities"]["play_ps5"]["short_name"] = "PS5"
    assert load_status(was, made(raw)) == {"status": "changed", "at": was.at, "differs": ["PS5"]}
    was = loaded(made(raw))
    raw["activities"].pop("play_ps5")
    gone = load_status(was, made(raw))
    assert gone["status"] == "changed" and "PS5" in gone["differs"]  # by its old name


def test_another_order_of_activities_is_a_change(raw):
    was = loaded(made(raw))
    raw["remotes"] = {"harmony-550": {"activities": ["play_ps5", "watch_appletv"]}}
    assert load_status(was, made(raw))["differs"] == ["the order of the activities"]


def test_what_is_remembered_holds_no_codes(raw):
    text = json.dumps(loaded(made(raw)).model_dump())
    assert "9000" not in text and "nec" not in text


def test_a_device_the_remote_can_send_nothing_to_is_not_on_it(raw):
    result = made(raw)
    assert "ps5" not in {d["id"] for d in result["devices"]}
    assert "ps5" not in activity(result, "play_ps5")["devices"]
    assert "device:ps5" not in result["parts"]
    assert "PlayStation 5: turning on" in left(result)  # but said
