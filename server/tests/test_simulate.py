"""Dry-run of a configuration: what each activity, switch and button would send."""

from conftest import FIX

from myharmony.__main__ import main
from myharmony.config.model import CommandStep, Config, DelayStep, WaitForStep
from myharmony.drivers.base import DriverRegistry
from myharmony.drivers.fake import FakeDriver
from myharmony.engine.executor import Executor
from myharmony.engine.state import StateStore
from myharmony.simulate import (
    button_map,
    check_activities,
    check_data,
    describe_step,
    report,
    switch_lines,
)


def cfg(raw) -> Config:
    return Config.model_validate(raw)


def test_start_from_all_off(basic_raw):
    assert switch_lines(cfg(basic_raw), None, "watch_appletv") == [
        "tv: PowerToggle",
        "avr: PowerOn",
        "wait 3.0 s",
        "tv: InputHdmi2",
        "avr: InputMediaPlayer",
    ]


def test_switch_sends_only_the_difference(basic_raw):
    assert switch_lines(cfg(basic_raw), "watch_appletv", "play_ps5") == [
        "ps5: PowerOn",
        "avr: InputGame",
    ]


def test_off_from_activity(basic_raw):
    assert switch_lines(cfg(basic_raw), "play_ps5", None) == [
        "tv: PowerToggle",
        "avr: PowerOff",
        "ps5: PowerOff",
    ]


def test_same_activity_sends_nothing(basic_raw):
    assert switch_lines(cfg(basic_raw), "play_ps5", "play_ps5") == []


def test_describe_other_steps():
    assert describe_step(DelayStep(delay_ms=500)) == "wait 0.5 s"
    w = WaitForStep(device="avr", state="power", equals="on", timeout_ms=4000)
    assert describe_step(w) == "wait until avr power = on (max 4.0 s, then abort)"
    assert describe_step(CommandStep(device="appletv", command="Menu", hold_ms=1500)) \
        == "appletv: Menu held for 1.5 s"


def test_button_map(basic_raw):
    raw = basic_raw
    raw["activities"]["play_ps5"]["buttons"] = {
        "Red": [{"device": "avr", "command": "Mute", "repeat": 2}, {"delay_ms": 200}],
    }
    m = button_map(cfg(raw), "play_ps5")
    assert m["VolumeUp"] == "avr: VolumeUp (repeats while held)"
    assert m["Mute"] == "avr: Mute"
    assert m["Red"] == "avr: Mute ×2, wait 0.2 s"
    assert m["Off"] == "→ all off"
    assert m["ActivityTV"] == "→ start Watch Apple TV"
    assert m["DirectionUp"] is None


def test_warnings_for_basic_config(basic_raw):
    warnings = check_activities(cfg(basic_raw))
    assert "Play PS5: arrows/Select do nothing (no navigation device)" in warnings
    assert any(w.startswith("tv: power is a single toggle") for w in warnings)


def test_warning_device_on_without_input(basic_raw):
    del basic_raw["activities"]["play_ps5"]["devices"]["avr"]["input"]
    warnings = check_activities(cfg(basic_raw))
    assert "Play PS5: avr is on but no input is chosen (it keeps whatever it had)" in warnings


def test_warning_unused_device(basic_raw):
    basic_raw["devices"]["bluray"] = {
        "name": "Blu-ray", "drivers": ["fake"], "power": {"on": "PowerOn"},
        "commands": {"PowerOn": {"fake": {}}},
    }
    assert "bluray: not used by any activity" in check_activities(cfg(basic_raw))


def test_report_mentions_every_activity(basic_raw):
    text = report(cfg(basic_raw))
    assert "Watch Apple TV (watch_appletv)" in text
    assert "Play PS5 (play_ps5)" in text
    assert "Switch from Watch Apple TV:" in text
    assert "Not mapped:" in text


def test_report_for_one_activity(basic_raw):
    text = report(cfg(basic_raw), only="play_ps5")
    assert "Play PS5 (play_ps5)" in text
    assert "Watch Apple TV (watch_appletv)" not in text


def test_cli_check_ok(capsys):
    assert main(["check", str(FIX / "config-basic.yaml")]) == 0
    assert "Play PS5 (play_ps5)" in capsys.readouterr().out


def test_cli_check_bad_config(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("version: 1\ndevices: {}\nactivities:\n  a: {name: A, devices: {ghost: {}}}\n")
    assert main(["check", str(bad)]) == 1
    assert "ghost" in capsys.readouterr().err


def test_cli_check_unknown_activity(capsys):
    assert main(["check", str(FIX / "config-basic.yaml"), "--activity", "nope"]) == 1
    assert "nope" in capsys.readouterr().err


def test_warning_device_cannot_be_switched_on(basic_raw):
    basic_raw["devices"]["ps5"]["power"] = {"off": "PowerOff"}
    warnings = check_activities(cfg(basic_raw))
    assert "ps5: Play PS5 needs it on, but it has no power-on command" in warnings


def test_warning_input_without_warmup(basic_raw):
    basic_raw["devices"]["avr"]["power"]["warmup_ms"] = 0
    warnings = check_activities(cfg(basic_raw))
    assert any(w.startswith("avr: no warm-up time after power-on") for w in warnings)


def test_no_warmup_warning_when_set(basic_raw):
    assert not any(w.startswith("avr: no warm-up") for w in check_activities(cfg(basic_raw)))


def test_check_data_shape(basic_raw):
    d = check_data(cfg(basic_raw))
    ps5 = next(a for a in d["activities"] if a["id"] == "play_ps5")
    assert ps5["name"] == "Play PS5"
    assert ps5["switch_from"]["watch_appletv"] == ["ps5: PowerOn", "avr: InputGame"]
    assert ps5["from_off"][0] == "tv: PowerToggle"
    assert ps5["to_off"] == ["tv: PowerToggle", "avr: PowerOff", "ps5: PowerOff"]
    assert ps5["buttons"]["DirectionUp"] is None
    assert "Play PS5: arrows/Select do nothing (no navigation device)" in d["warnings"]


def test_warns_about_missing_codes_of_used_devices_only(basic_raw):
    for d in ("tv", "ps5"):
        basic_raw["devices"][d]["drivers"] = ["esp_ir"]
        basic_raw["devices"][d]["commands"] = {
            k: {"esp_ir": {}} for k in basic_raw["devices"][d]["commands"]}
    del basic_raw["activities"]["play_ps5"]
    warnings = check_activities(cfg(basic_raw))
    assert "tv: no code yet for PowerToggle, InputHdmi2, VolumeUp" in warnings
    assert not any(w.startswith("ps5: no code") for w in warnings)


def test_screen_entries_are_listed(basic_raw):
    basic_raw["activities"]["play_ps5"]["screen"] = [
        {"label": "Game", "steps": [{"device": "avr", "command": "InputGame"}, {"delay_ms": 500}]}]
    act = next(a for a in check_data(cfg(basic_raw))["activities"] if a["id"] == "play_ps5")
    assert act["screen"] == [{"label": "Game", "does": "avr: InputGame, wait 0.5 s"}]
    text = report(cfg(basic_raw), only="play_ps5")
    assert "On the remote's screen:" in text and "Game" in text


async def test_the_check_shows_what_the_engine_sends_after_a_step_changed_an_input(basic_raw):
    basic_raw["activities"]["watch_appletv"]["on_start"] = [{"device": "avr", "command": "InputGame"}]
    basic_raw["devices"]["avr"]["power"]["warmup_ms"] = 0
    cfg = Config.model_validate(basic_raw)
    state = StateStore(None)
    for d in cfg.devices:
        state.set(d, power="off")
    ex = Executor(cfg, DriverRegistry([FakeDriver()]), state)
    await ex.start_activity("watch_appletv")
    sent = (await ex.start_activity("play_ps5")).sent
    assert switch_lines(cfg, "watch_appletv", "play_ps5") == [s.replace(".", ": ") for s in sent]
