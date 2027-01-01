import pytest
from conftest import FIX

from myharmony.config.model import CommandStep
from myharmony.config.store import load_config
from myharmony.engine.router import button_origin, resolve_button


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


def test_origin_of_a_button(cfg):
    def origin(button, activity="watch_appletv"):
        return button_origin(cfg, activity, button)
    assert origin("Off").source == "global" and origin("Off").target == "off"
    role = origin("VolumeUp")
    plus = [CommandStep(device="avr", command="VolumeUp")]
    assert (role.source, role.role, role.steps, role.default) == ("role", "volume", plus, plus)
    assert origin("Stop").source == "none" and origin("Stop").steps == []
    mute = [CommandStep(device="avr", command="Mute")]
    cfg.activities["watch_appletv"].buttons |= {"VolumeUp": mute, "Red": [], "Off": mute}
    own = origin("VolumeUp")
    assert (own.source, own.steps, own.default) == ("own", mute, plus)
    assert origin("Red").source == "own" and origin("Red").default == []
    assert origin("Off").source == "global"  # a global button wins over the activity's own


def test_page_buttons_follow_navigation(cfg):
    cfg.devices["appletv"].commands["PageUp"] = {"fake": {}}
    assert resolve_button(cfg, "watch_appletv", "PageUp") == [
        CommandStep(device="appletv", command="PageUp")]
