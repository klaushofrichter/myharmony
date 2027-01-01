import os

import pytest
import yaml
from conftest import FIX

from myharmony.config.model import Config, ConfigError, ir_codes, missing_codes
from myharmony.config.store import (
    dump_config_yaml,
    load_config,
    save_config,
    validate_raw,
)


def write(tmp_path, raw):
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw))
    return p


def test_load_basic():
    cfg = load_config(FIX / "config-basic.yaml")
    assert list(cfg.devices) == ["tv", "avr", "appletv", "ps5"]
    assert cfg.activities["play_ps5"].devices["avr"].input == "Game"


def test_roundtrip(tmp_path):
    cfg = load_config(FIX / "config-basic.yaml")
    save_config(cfg, tmp_path / "c.yaml")
    assert load_config(tmp_path / "c.yaml") == cfg


def test_unknown_device_in_button_reports_location(tmp_path, basic_raw):
    basic_raw["activities"]["watch_appletv"]["buttons"] = {
        "Red": [{"device": "ps4", "command": "X"}]
    }
    with pytest.raises(
        ConfigError, match=r"activity 'watch_appletv' button 'Red': unknown device 'ps4'"
    ):
        load_config(write(tmp_path, basic_raw))


def test_multiple_errors_reported_together(tmp_path, basic_raw):
    basic_raw["activities"]["watch_appletv"]["buttons"] = {
        "Red": [{"device": "ps4", "command": "X"}]
    }
    basic_raw["activities"]["play_ps5"]["roles"]["volume"] = "xbox"
    with pytest.raises(ConfigError) as exc:
        load_config(write(tmp_path, basic_raw))
    assert "unknown device 'ps4'" in str(exc.value)
    assert "role 'volume': unknown device 'xbox'" in str(exc.value)


def test_unknown_button_name_rejected(tmp_path, basic_raw):
    basic_raw["activities"]["watch_appletv"]["buttons"] = {
        "Purple": [{"device": "avr", "command": "Mute"}]
    }
    with pytest.raises(ConfigError, match=r"unknown button 'Purple'"):
        load_config(write(tmp_path, basic_raw))


def test_unknown_command_rejected(tmp_path, basic_raw):
    basic_raw["activities"]["watch_appletv"]["buttons"] = {
        "Red": [{"device": "avr", "command": "Nope"}]
    }
    with pytest.raises(ConfigError, match=r"unknown command 'avr.Nope'"):
        load_config(write(tmp_path, basic_raw))


def test_unknown_input_rejected(tmp_path, basic_raw):
    basic_raw["activities"]["play_ps5"]["devices"]["avr"]["input"] = "Phono"
    with pytest.raises(ConfigError, match=r"device 'avr': unknown input 'Phono'"):
        load_config(write(tmp_path, basic_raw))


def test_save_is_atomic(tmp_path, monkeypatch):
    cfg = load_config(FIX / "config-basic.yaml")
    target = tmp_path / "c.yaml"
    target.write_text("original")

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        save_config(cfg, target)
    assert target.read_text() == "original"
    assert list(tmp_path.iterdir()) == [target]


def test_empty_config_is_valid():
    assert Config(devices={}).activities == {}


def test_command_without_mapping_for_device_drivers_rejected(tmp_path, basic_raw):
    basic_raw["devices"]["avr"]["commands"]["Mute"] = {"ble": {}}
    with pytest.raises(ConfigError, match=r"device 'avr' command 'Mute': no action for its drivers"):
        load_config(write(tmp_path, basic_raw))


def test_device_without_drivers_rejected(tmp_path, basic_raw):
    basic_raw["devices"]["ps5"]["drivers"] = []
    with pytest.raises(ConfigError, match=r"device 'ps5': no drivers"):
        load_config(write(tmp_path, basic_raw))


def test_activity_id_off_is_reserved(tmp_path, basic_raw):
    basic_raw["activities"]["off"] = basic_raw["activities"]["play_ps5"]
    with pytest.raises(ConfigError, match=r"activity 'off': the id 'off' is reserved"):
        load_config(write(tmp_path, basic_raw))


def ir_raw(basic_raw, action):
    dev = basic_raw["devices"]["avr"]
    dev["drivers"] = ["esp_ir"]
    dev["commands"] = {k: {"esp_ir": {}} for k in dev["commands"]}
    dev["commands"]["PowerOn"] = {"esp_ir": action}
    return basic_raw


def test_imported_setup_without_codes_loads_and_lists_them(basic_raw):
    dev = Config.model_validate(ir_raw(basic_raw, {})).devices["avr"]
    assert missing_codes(dev) == list(dev.commands)


def test_missing_codes_follow_the_preferred_driver(basic_raw):
    raw = ir_raw(basic_raw, {"protocol": "nec", "address": 4, "command": 8})
    dev = raw["devices"]["avr"]
    dev["drivers"] = ["fake", "esp_ir"]
    dev["commands"]["Mute"] = {"fake": {}, "esp_ir": {}}
    missing = missing_codes(Config.model_validate(raw).devices["avr"])
    assert "Mute" not in missing and "PowerOn" not in missing and "PowerOff" in missing


def test_bad_code_is_refused_without_its_values(basic_raw):
    with pytest.raises(ConfigError) as e:
        validate_raw(ir_raw(basic_raw, {"protocol": "nec", "address": 77}))
    text = str(e.value)
    assert "device 'avr' command 'PowerOn'" in text and "missing command" in text
    assert "77" not in text


def with_screen(raw, *entries, **fields):
    raw["activities"]["play_ps5"] |= {"screen": list(entries)} | fields
    return raw


GAME = {"label": "Game", "steps": [{"device": "avr", "command": "InputGame"}]}


def test_screen_entries_short_names_and_remotes(basic_raw):
    raw = with_screen(basic_raw, GAME, short_name="PS5")
    raw["remotes"] = {"harmony-550": {"activities": ["play_ps5"]}, "other": {}}
    cfg = validate_raw(raw)
    act = cfg.activities["play_ps5"]
    assert act.short_name == "PS5" and act.screen[0].steps[0].command == "InputGame"
    assert cfg.remotes["harmony-550"].activities == ["play_ps5"]
    assert cfg.remotes["other"].activities is None


def test_an_older_setup_stays_as_it_is():
    text = dump_config_yaml(load_config(FIX / "config-basic.yaml"))
    assert not any(word in text for word in ("remotes", "screen", "short_name"))


@pytest.mark.parametrize(("change", "problem"), [
    (lambda r: with_screen(r, GAME | {"label": ""}), "at least 1 character"),
    (lambda r: with_screen(r, GAME | {"label": "x" * 41}), "at most 40 characters"),
    (lambda r: with_screen(r, short_name="x" * 41), "at most 40 characters"),
    (lambda r: with_screen(r, GAME | {"steps": [{"device": "no", "command": "A"}]}),
     "activity 'play_ps5' screen 'Game': unknown device 'no'"),
    (lambda r: with_screen(r, GAME | {"steps": [{"device": "avr", "command": "A"}]}),
     "activity 'play_ps5' screen 'Game': unknown command 'avr.A'"),
    (lambda r: r | {"remotes": {"x": {"activities": ["no"]}}},
     "remote 'x': unknown activity 'no'"),
    (lambda r: r | {"remotes": {"x": {"activities": ["play_ps5", "play_ps5"]}}},
     "remote 'x': activity 'play_ps5' is listed twice")])
def test_problems_of_screens_and_remotes(basic_raw, change, problem):
    with pytest.raises(ConfigError, match=problem):
        validate_raw(change(basic_raw))


def test_ir_codes_are_what_a_remote_with_only_infrared_can_send(basic_raw):
    """Which way the server itself prefers does not matter."""
    code = {"protocol": "nec", "address": 4, "command": 8}
    dev = basic_raw["devices"]["avr"]
    dev["drivers"] = ["esp_ir", "fake"]
    dev["commands"] |= {"Mute": {"esp_ir": code}, "VolumeUp": {"esp_ir": {}, "fake": {}}}
    assert ir_codes(Config.model_validate(basic_raw).devices["avr"]) == {"Mute": code}
    dev["drivers"] = ["fake", "esp_ir"]
    dev["commands"]["Mute"]["fake"] = {}
    assert ir_codes(Config.model_validate(basic_raw).devices["avr"]) == {"Mute": code}


@pytest.mark.parametrize("step", [
    {"delay_ms": 1_500_000}, {"device": "avr", "command": "Mute", "repeat": 1000},
    {"device": "avr", "state": "power", "equals": "on", "timeout_ms": 1_500_000}])
def test_steps_that_would_block_the_remote_for_long_are_refused(basic_raw, step):
    """Nothing else can be sent while a step runs."""
    basic_raw["off_steps"] = [step]
    with pytest.raises(ConfigError, match="less than or equal"):
        validate_raw(basic_raw)
