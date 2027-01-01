import pytest
from conftest import FIX

from myharmony.config.model import CommandStep, Config, DelayStep
from myharmony.config.store import load_config
from myharmony.engine.planner import plan_fix, plan_switch, toggle_only
from myharmony.engine.state import DeviceState


@pytest.fixture
def cfg():
    return load_config(FIX / "config-basic.yaml")


def cmds(plan):
    out = []
    for p in plan:
        s = p.step
        if isinstance(s, DelayStep):
            out.append(f"delay:{s.delay_ms}")
        elif isinstance(s, CommandStep):
            out.append(f"{s.device}.{s.command}")
        else:
            out.append(f"wait:{s.device}")
    return out


def off(*ids):
    return {i: DeviceState(power="off") for i in ids}


WATCHING = {
    "tv": DeviceState(power="on", input="HDMI2"),
    "avr": DeviceState(power="on", input="MediaPlayer"),
    "appletv": DeviceState(power="on"),
    "ps5": DeviceState(power="off"),
}


def test_start_from_all_off(cfg):
    plan = plan_switch(cfg, off("tv", "avr", "appletv", "ps5"), "watch_appletv")
    assert cmds(plan) == ["tv.PowerToggle", "avr.PowerOn", "delay:3000",
                          "tv.InputHdmi2", "avr.InputMediaPlayer"]
    assert plan[0].effect == {"power": "on"} and plan[0].step.device == "tv"
    assert plan[3].effect == {"input": "HDMI2"}


def test_switch_only_changes_difference(cfg):
    assert cmds(plan_switch(cfg, WATCHING, "play_ps5")) == ["ps5.PowerOn", "avr.InputGame"]


def test_same_activity_sends_nothing(cfg):
    assert plan_switch(cfg, WATCHING, "watch_appletv") == []


def test_unknown_toggle_device_toggled_once(cfg):
    states = {"tv": DeviceState(), **off("avr", "appletv", "ps5")}
    plan = plan_switch(cfg, states, "watch_appletv")
    tv = [p for p in plan if getattr(p.step, "device", None) == "tv" and p.step.command == "PowerToggle"]
    assert len(tv) == 1 and tv[0].effect == {"power": "on"}


def test_off_skips_unknown_toggle_device_and_always_on(cfg):
    states = {"tv": DeviceState(), "appletv": DeviceState(power="on"),
              "avr": DeviceState(power="on"), "ps5": DeviceState(power="off")}
    c = cmds(plan_switch(cfg, states, None))
    assert "avr.PowerOff" in c
    assert not any(x.startswith(("tv.", "appletv.")) for x in c)


def test_off_toggles_known_on_toggle_device(cfg):
    plan = plan_switch(cfg, WATCHING, None)
    tv = [p for p in plan if getattr(p.step, "device", None) == "tv"]
    assert [cmds([p])[0] for p in tv] == ["tv.PowerToggle"]
    assert tv[0].effect == {"power": "off", "input": None}


def test_discrete_unknown_devices_get_commands(cfg):
    c = cmds(plan_switch(cfg, {}, "play_ps5"))
    assert c[:3] == ["tv.PowerToggle", "avr.PowerOn", "ps5.PowerOn"]
    assert "avr.InputGame" in c and "tv.InputHdmi2" in c


def test_on_start_and_off_steps_appended(cfg):
    cfg.activities["play_ps5"].on_start = [CommandStep(device="avr", command="Mute")]
    cfg.off_steps = [DelayStep(delay_ms=10)]
    assert cmds(plan_switch(cfg, WATCHING, "play_ps5"))[-1] == "avr.Mute"
    assert cmds(plan_switch(cfg, WATCHING, None))[-1] == "delay:10"


def test_fix_resends_everything(cfg):
    c = cmds(plan_fix(cfg, "watch_appletv"))
    assert {"avr.PowerOn", "tv.InputHdmi2", "avr.InputMediaPlayer"} <= set(c)
    assert "tv.PowerToggle" not in c


def test_always_on_toggle_device_in_unknown_state_is_not_toggled(cfg):
    cfg.devices["appletv"].commands["PowerToggle"] = {"fake": {}}
    cfg.devices["appletv"].power.toggle = "PowerToggle"
    states = {"appletv": DeviceState(), **off("tv", "avr", "ps5")}
    assert not any(c.startswith("appletv.") for c in cmds(plan_switch(cfg, states, "watch_appletv")))


def test_only_power_off_steps_are_optional(basic_raw):
    cfg = Config.model_validate(basic_raw)
    plan = plan_switch(cfg, {}, "watch_appletv")
    optional = {f"{p.step.device}.{p.step.command}" for p in plan if p.optional}
    assert optional == {"ps5.PowerOff"}


def test_resend_trusts_no_memory(cfg):
    cfg.activities["watch_appletv"].on_start = [CommandStep(device="avr", command="Mute")]
    cfg.off_steps = [CommandStep(device="avr", command="VolumeDown")]
    everything = ["avr.PowerOn", "delay:3000", "tv.InputHdmi2", "avr.InputMediaPlayer",
                  "ps5.PowerOff", "avr.Mute"]
    for states in (WATCHING, {}):
        assert cmds(plan_switch(cfg, states, "watch_appletv", resend=True)) == everything
        assert cmds(plan_switch(cfg, states, None, resend=True)) == [
            "avr.PowerOff", "ps5.PowerOff", "avr.VolumeDown"]
    # also when re-entering the activity that is believed to run
    assert cmds(plan_switch(cfg, WATCHING, "watch_appletv", include_extras=False,
                            resend=True)) == everything


def test_toggle_only_devices_whose_power_would_matter(cfg):
    assert toggle_only(cfg, "watch_appletv") == toggle_only(cfg, None) == ["LG TV"]
    cfg.devices["tv"].power.off = "PowerToggle"
    assert toggle_only(cfg, "watch_appletv") == ["LG TV"] and toggle_only(cfg, None) == []
    cfg.devices["tv"].power.always_on = True
    del cfg.activities["watch_appletv"].devices["tv"]
    assert toggle_only(cfg, "watch_appletv") == []
