import os

import pytest
import yaml
from conftest import FIX

from myharmony.config.model import Config, ConfigError
from myharmony.config.store import load_config, save_config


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
