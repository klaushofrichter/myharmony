import pytest
from conftest import FIX

from myharmony.config.model import CommandStep
from myharmony.config.store import load_config
from myharmony.engine.router import resolve_button


@pytest.fixture
def cfg():
    return load_config(FIX / "config-basic.yaml")


def test_global_off(cfg):
    assert resolve_button(cfg, "watch_appletv", "Off") == "off"


def test_global_activity(cfg):
    assert resolve_button(cfg, None, "ActivityTV") == "watch_appletv"


def test_role_volume(cfg):
    assert resolve_button(cfg, "watch_appletv", "VolumeUp") == [
        CommandStep(device="avr", command="VolumeUp")]


def test_no_navigation_role_is_unmapped(cfg):
    assert resolve_button(cfg, "play_ps5", "DirectionUp") is None


def test_role_device_without_command_is_unmapped(cfg):
    assert resolve_button(cfg, "watch_appletv", "Stop") is None


def test_activity_override_wins(cfg):
    steps = [CommandStep(device="avr", command="Mute")]
    cfg.activities["watch_appletv"].buttons["VolumeUp"] = steps
    assert resolve_button(cfg, "watch_appletv", "VolumeUp") == steps


def test_no_activity_only_globals(cfg):
    assert resolve_button(cfg, None, "VolumeUp") is None
