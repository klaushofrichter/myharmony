import asyncio

from conftest import FIX

from myharmony.config.model import CommandStep, Config, WaitForStep
from myharmony.config.store import load_config
from myharmony.drivers.base import DriverError, DriverRegistry
from myharmony.drivers.fake import FakeDriver
from myharmony.engine.executor import Executor
from myharmony.engine.state import Loaded, StateStore
from myharmony.simulate import switch_lines


def make(**driver_kw):
    cfg = load_config(FIX / "config-basic.yaml")
    for d in cfg.devices.values():
        d.power.warmup_ms = 0
    drv = FakeDriver(**driver_kw)
    state = StateStore(None)
    for d in cfg.devices:
        state.set(d, power="off")
    ex = Executor(cfg, DriverRegistry([drv]), state)
    return cfg, drv, state, ex


def sent(drv):
    return [f"{d}.{c}" for op, d, c in drv.calls if op == "send"]


async def test_start_activity_updates_state_and_current():
    _cfg, drv, state, ex = make()
    r = await ex.start_activity("watch_appletv")
    assert r.ok and r.sent == sent(drv)
    assert state.current_activity == "watch_appletv"
    assert state.get("avr").power == "on" and state.get("avr").input == "MediaPlayer"


async def test_press_during_switch_waits():
    _cfg, drv, _state, ex = make(delay_ms=50)
    await asyncio.gather(ex.start_activity("watch_appletv"), ex.press("VolumeUp"))
    assert sent(drv)[-1] == "avr.VolumeUp"
    assert len(sent(drv)) == 5


async def test_wait_for_timeout_aborts():
    cfg, drv, _state, ex = make()
    cfg.activities["watch_appletv"].on_start = [
        WaitForStep(device="avr", state="power", equals="on", timeout_ms=300),
        CommandStep(device="avr", command="Mute"),
    ]
    r = await ex.start_activity("watch_appletv")
    assert r.ok is False and "timeout waiting for avr.power == on" in r.error
    assert "avr.Mute" not in sent(drv)


async def test_wait_for_continue():
    cfg, drv, _state, ex = make()
    cfg.activities["watch_appletv"].on_start = [
        WaitForStep(device="avr", state="power", equals="on", timeout_ms=200,
                    on_timeout="continue"),
        CommandStep(device="avr", command="Mute"),
    ]
    r = await ex.start_activity("watch_appletv")
    assert r.ok and "avr.Mute" in sent(drv)


async def test_wait_for_satisfied():
    cfg, drv, _state, ex = make()
    drv.states["avr"] = {"power": "on"}
    cfg.activities["watch_appletv"].on_start = [
        WaitForStep(device="avr", state="power", equals="on", timeout_ms=1000),
        CommandStep(device="avr", command="Mute"),
    ]
    assert (await ex.start_activity("watch_appletv")).ok


async def test_driver_error_stops_run():
    _cfg, drv, state, ex = make(fail_on={"avr.PowerOn"})
    r = await ex.start_activity("watch_appletv")
    assert r.ok is False and "avr.PowerOn" in r.error
    assert sent(drv) == ["tv.PowerToggle"]
    assert state.get("tv").power == "on"
    assert state.current_activity is None


async def test_hold_repeats_until_up():
    _cfg, drv, _state, ex = make()
    await ex.start_activity("watch_appletv")
    drv.calls.clear()
    await ex.button_down("VolumeUp")
    await asyncio.sleep(0.5)
    await ex.button_up("VolumeUp")
    n = sent(drv).count("avr.VolumeUp")
    await asyncio.sleep(0.3)
    assert 2 <= n <= 5
    assert sent(drv).count("avr.VolumeUp") == n


async def test_hold_uses_native_hold_when_supported():
    _cfg, drv, _state, ex = make(supports_hold=True)
    await ex.start_activity("watch_appletv")
    drv.calls.clear()
    await ex.button_down("VolumeUp")
    await asyncio.sleep(0.2)
    await ex.button_up("VolumeUp")
    assert drv.calls == [("hold_start", "avr", "VolumeUp"), ("hold_stop", "avr", "VolumeUp")]


async def test_hold_stops_after_max_hold():
    _cfg, drv, _state, ex = make()
    ex.max_hold_ms = 400
    await ex.start_activity("watch_appletv")
    drv.calls.clear()
    await ex.button_down("VolumeUp")
    await asyncio.sleep(0.7)
    n = sent(drv).count("avr.VolumeUp")
    await asyncio.sleep(0.4)
    assert n >= 2
    assert sent(drv).count("avr.VolumeUp") == n


async def test_unmapped_button_is_noop():
    _cfg, _drv, _state, ex = make()
    r = await ex.press("DirectionUp")
    assert r.ok and r.sent == []


async def test_command_repeat():
    cfg, drv, _state, ex = make()
    await ex.start_activity("watch_appletv")
    cfg.activities["watch_appletv"].buttons["Red"] = [
        CommandStep(device="avr", command="VolumeUp", repeat=3)]
    drv.calls.clear()
    await ex.press("Red")
    assert sent(drv) == ["avr.VolumeUp"] * 3


async def test_global_button_starts_activity():
    _cfg, _drv, state, ex = make()
    r = await ex.press("ActivityTV")
    assert r.ok and state.current_activity == "watch_appletv"
    await ex.press("Off")
    assert state.current_activity is None


async def test_restart_current_activity_skips_on_start():
    cfg, drv, _, ex = make()
    cfg.activities["watch_appletv"].on_start = [CommandStep(device="avr", command="Mute")]
    await ex.start_activity("watch_appletv")
    drv.calls.clear()
    r = await ex.start_activity("watch_appletv")
    assert r.ok and sent(drv) == []


async def test_off_when_off_skips_off_steps_but_still_powers_off_known_on():
    cfg, drv, state, ex = make()
    cfg.off_steps = [CommandStep(device="avr", command="Mute")]
    state.set("avr", power="on")
    r = await ex.start_activity(None)
    assert sent(drv) == ["avr.PowerOff"] and r.ok


async def test_overlapping_downs_leave_no_running_hold():
    _, drv, _, ex = make(delay_ms=30)
    await ex.start_activity("watch_appletv")
    drv.calls.clear()
    await asyncio.gather(ex.button_down("VolumeUp"), ex.button_down("VolumeUp"))
    await asyncio.sleep(0.2)
    await ex.button_up("VolumeUp")
    n = sent(drv).count("avr.VolumeUp")
    await asyncio.sleep(0.5)
    assert sent(drv).count("avr.VolumeUp") == n


async def test_overlapping_native_downs_are_all_stopped():
    _, drv, _, ex = make(supports_hold=True)
    await ex.start_activity("watch_appletv")
    drv.calls.clear()
    await asyncio.gather(ex.button_down("VolumeUp"), ex.button_down("VolumeUp"))
    await ex.button_up("VolumeUp")
    ops = [op for op, _, _ in drv.calls]
    assert ops.count("hold_start") == ops.count("hold_stop") == 2


async def test_activity_switch_ends_holds():
    _, drv, _, ex = make()
    await ex.start_activity("watch_appletv")
    await ex.button_down("VolumeUp")
    await ex.start_activity("play_ps5")
    n = sent(drv).count("avr.VolumeUp")
    await asyncio.sleep(0.5)
    assert sent(drv).count("avr.VolumeUp") == n


async def test_native_hold_stopped_before_switch_commands():
    _, drv, _, ex = make(supports_hold=True)
    await ex.start_activity("watch_appletv")
    drv.calls.clear()
    await ex.button_down("VolumeUp")
    await ex.start_activity("play_ps5")
    assert drv.calls[1] == ("hold_stop", "avr", "VolumeUp")


async def test_reload_dropping_current_activity_resets_it():
    cfg, _, _state, ex = make()
    await ex.start_activity("watch_appletv")
    new = cfg.model_copy(deep=True)
    del new.activities["watch_appletv"]
    new.global_buttons.pop("ActivityTV")
    await ex.reload(new)
    assert ex.current is None
    assert (await ex.fix()).ok


async def test_reload_waits_for_running_switch():
    cfg, _, _state, ex = make(delay_ms=50)
    new = cfg.model_copy(deep=True)
    del new.activities["watch_appletv"]
    new.global_buttons.pop("ActivityTV")
    r, _ = await asyncio.gather(ex.start_activity("watch_appletv"), ex.reload(new))
    assert r.ok and ex.current is None


# ---- missing codes -------------------------------------------------------------


async def test_missing_needed_codes_send_nothing():
    _cfg, drv, state, ex = make(no_code={"avr.InputMediaPlayer", "tv.InputHdmi2"})
    r = await ex.start_activity("watch_appletv")
    assert not r.ok and r.sent == [] and sent(drv) == []
    assert "tv.InputHdmi2" in r.error and "avr.InputMediaPlayer" in r.error
    assert state.current_activity is None and state.get("avr").power == "off"


async def test_missing_off_code_of_an_unused_device_is_only_a_warning():
    _cfg, drv, state, ex = make(no_code={"ps5.PowerOff"})
    state.set("ps5", power="unknown")
    r = await ex.start_activity("watch_appletv")
    assert r.ok and "ps5.PowerOff" not in sent(drv)
    assert len(r.warnings) == 1 and r.warnings[0].startswith("ps5 was not turned off: ")
    assert state.get("ps5").power == "unknown" and state.current_activity == "watch_appletv"


async def test_all_off_and_fix_skip_a_missing_off_code():
    _cfg, drv, state, ex = make(no_code={"ps5.PowerOff"})
    await ex.start_activity("watch_appletv")
    state.set("ps5", power="on")
    fixed = await ex.fix()
    assert fixed.ok and len(fixed.warnings) == 1
    off = await ex.start_activity(None)
    assert off.ok and len(off.warnings) == 1
    assert sent(drv)[-1] == "avr.PowerOff" and state.get("ps5").power == "on"


async def test_button_sequence_with_a_missing_code_sends_nothing():
    cfg, drv, _state, ex = make(no_code={"avr.InputGame"})
    cfg.activities["watch_appletv"].buttons["Red"] = [
        CommandStep(device="avr", command="Mute"), CommandStep(device="avr", command="InputGame")]
    await ex.start_activity("watch_appletv")
    before = sent(drv)
    r = await ex.press("Red")
    assert not r.ok and "avr.InputGame" in r.error and sent(drv) == before


async def test_holding_a_button_without_a_code_starts_nothing():
    _cfg, drv, _state, ex = make(no_code={"avr.VolumeUp"}, supports_hold=True)
    await ex.start_activity("watch_appletv")
    r = await ex.button_down("VolumeUp")
    assert not r.ok and "avr.VolumeUp" in r.error
    assert not any(op == "hold_start" for op, _, _ in drv.calls) and ex._holds == {}


# ---- hold keep-alive -------------------------------------------------------------


def ups(drv):
    return sent(drv).count("avr.VolumeUp")


async def test_hold_ends_when_nobody_confirms_it():
    _cfg, drv, _state, ex = make()
    ex.repeat_interval_ms, ex.hold_timeout_ms = 20, 60
    await ex.start_activity("watch_appletv")
    await ex.button_down("VolumeUp")
    await asyncio.sleep(0.2)
    assert ex._holds == {} and 2 <= ups(drv) <= 4


async def test_native_hold_ends_when_nobody_confirms_it():
    _cfg, drv, _state, ex = make(supports_hold=True)
    ex.hold_timeout_ms = 60
    await ex.start_activity("watch_appletv")
    drv.calls.clear()
    await ex.button_down("VolumeUp")
    await asyncio.sleep(0.15)
    assert [op for op, _, _ in drv.calls] == ["hold_start", "hold_stop"]


async def test_confirmed_hold_goes_on_until_the_safety_limit():
    _cfg, drv, _state, ex = make(supports_hold=True)
    ex.hold_timeout_ms, ex.max_hold_ms = 80, 300
    await ex.start_activity("watch_appletv")
    await ex.button_down("VolumeUp")
    for _ in range(5):
        await asyncio.sleep(0.04)
        assert (await ex.button_hold("VolumeUp")).ok
    assert "VolumeUp" in ex._holds  # 200 ms: well past the 80 ms timeout
    for _ in range(5):
        await asyncio.sleep(0.04)
        await ex.button_hold("VolumeUp")
    assert ex._holds == {} and drv.calls[-1][0] == "hold_stop"


async def test_late_confirmation_does_not_restart_a_hold():
    _cfg, drv, _state, ex = make(supports_hold=True)
    await ex.start_activity("watch_appletv")
    await ex.button_down("VolumeUp")
    await ex.button_up("VolumeUp")
    drv.calls.clear()
    assert (await ex.button_hold("VolumeUp")).ok
    assert drv.calls == [] and ex._holds == {}


async def test_confirmation_does_not_wait_for_a_slow_send():
    _cfg, _drv, _state, ex = make(delay_ms=300)
    sending = asyncio.create_task(ex.start_activity("watch_appletv"))
    await asyncio.sleep(0.02)
    await asyncio.wait_for(ex.button_hold("VolumeUp"), 0.05)
    sending.cancel()


LEFT_ALONE = "LG TV was left alone: it has only a power toggle"


async def test_after_a_load_everything_is_sent_again():
    _cfg, drv, state, ex = make()
    await ex.start_activity("watch_appletv")
    drv.calls.clear()
    assert (await ex.start_activity("watch_appletv")).sent == []  # memory is trusted
    state.loaded["harmony-550"] = Loaded(fingerprint="f", at="now")
    r = await ex.start_activity("watch_appletv")
    assert r.ok and r.warnings == [LEFT_ALONE]
    assert r.sent == sent(drv) == ["avr.PowerOn", "tv.InputHdmi2", "avr.InputMediaPlayer",
                                   "ps5.PowerOff"]
    r = await ex.press("Off")
    assert r.sent == ["avr.PowerOff", "ps5.PowerOff"] and r.warnings == [LEFT_ALONE]


async def test_assume_sends_nothing_and_remembers():
    _cfg, drv, state, ex = make(supports_hold=True)
    await ex.start_activity("watch_appletv")
    await ex.button_down("VolumeUp")
    drv.calls.clear()
    r = await ex.assume("play_ps5")
    assert r.ok and r.sent == sent(drv) == []
    assert not ex._holds
    assert state.current_activity == "play_ps5"
    assert (state.get("ps5").power, state.get("avr").input) == ("on", "Game")
    assert (await ex.assume("watch_appletv")).ok and state.get("ps5").power == "off"


# ---- what a button changed on a device -----------------------------------------


async def test_an_input_chosen_by_a_button_is_remembered():
    cfg, drv, state, ex = make()
    cfg.activities["watch_appletv"].buttons["Red"] = [CommandStep(device="avr", command="InputGame")]
    await ex.start_activity("watch_appletv")
    await ex.press("Red")
    assert state.get("avr").input == "Game"
    drv.calls.clear()
    assert (await ex.start_activity("watch_appletv")).ok
    assert sent(drv) == ["avr.InputMediaPlayer"]


async def test_power_switched_by_a_button_is_remembered():
    cfg, drv, state, ex = make()
    cfg.activities["watch_appletv"].buttons |= {
        "Red": [CommandStep(device="avr", command="PowerOff")],
        "Green": [CommandStep(device="avr", command="PowerOn")],
        "Blue": [CommandStep(device="tv", command="PowerToggle")]}
    await ex.start_activity("watch_appletv")
    await ex.press("Red")
    assert (state.get("avr").power, state.get("avr").input) == ("off", None)
    await ex.press("Green")
    assert state.get("avr").power == "on"
    await ex.press("Blue")
    assert state.get("tv").power == "off"
    await ex.press("Blue")
    assert state.get("tv").power == "on"
    drv.calls.clear()
    await ex.start_activity("watch_appletv")
    # both were off and on again, so their inputs are not known
    assert sent(drv) == ["tv.InputHdmi2", "avr.InputMediaPlayer"]


async def test_a_toggle_of_unknown_power_stays_unknown():
    _cfg, _drv, state, ex = make()
    state.set("tv", power="unknown")
    await ex.send_command("tv", "PowerToggle")
    assert state.get("tv").power == "unknown"


async def test_off_after_the_running_activity_was_deleted_runs_the_off_steps(tmp_path):
    cfg, drv, _state, ex = make()
    cfg.off_steps = [CommandStep(device="avr", command="Mute")]
    ex.state = StateStore(tmp_path / "state.json")
    await ex.start_activity("watch_appletv")
    new = cfg.model_copy(deep=True)
    del new.activities["watch_appletv"]
    new.global_buttons.pop("ActivityTV")
    await ex.reload(new)
    ex.state = StateStore.load(tmp_path / "state.json")  # also after a restart
    await ex.start_activity(None)
    assert sent(drv)[-1] == "avr.Mute"
    drv.calls.clear()
    await ex.start_activity(None)
    assert sent(drv) == []  # only once


# ---- holds: one at a time, and all of them in the log -----------------------------


async def test_a_second_button_ends_the_hold_of_the_first():
    _cfg, drv, _state, ex = make(supports_hold=True)
    await ex.start_activity("watch_appletv")
    drv.calls.clear()
    await ex.button_down("VolumeUp")
    await ex.button_down("VolumeDown")
    await ex.button_up("VolumeUp")  # comes late
    assert drv.calls == [("hold_start", "avr", "VolumeUp"), ("hold_stop", "avr", "VolumeUp"),
                         ("hold_start", "avr", "VolumeDown")]
    await ex.button_up("VolumeDown")
    assert drv.calls[-1] == ("hold_stop", "avr", "VolumeDown")


async def test_native_holds_are_in_the_log():
    _cfg, drv, _state, ex = make(supports_hold=True)
    await ex.start_activity("watch_appletv")
    before = ex.sends
    r = await ex.button_down("VolumeUp")
    await ex.button_up("VolumeUp")
    assert r.sent == ["avr.VolumeUp"] and ex.sends == before + 1
    assert (ex.history[-1].command, ex.history[-1].ok) == ("VolumeUp", True)

    async def broken(*_args, **_kw):
        raise DriverError("the IR device is offline")
    drv.hold_start = broken
    assert not (await ex.button_down("VolumeUp")).ok
    assert (ex.history[-1].ok, ex.history[-1].error) == (False, "the IR device is offline")


async def test_an_activity_that_vanished_while_the_server_was_off():
    _cfg, _drv, state, ex = make()
    state.current_activity = "gone"
    assert ex.current is None
    assert (await ex.fix()).ok
    assert (await ex.press("VolumeUp")).sent == []


async def test_an_input_is_chosen_again_after_an_activity_without_one(basic_raw):
    """In "Smart TV" the owner opens the TV's own apps, so the TV may show anything."""
    basic_raw["activities"]["smart_tv"] = {"name": "Smart TV", "devices": {"tv": {"power": "on"}}}
    basic_raw["devices"]["avr"]["power"]["warmup_ms"] = 0
    cfg = Config.model_validate(basic_raw)
    ex = Executor(cfg, DriverRegistry([FakeDriver()]), StateStore(None))
    for activity in ("watch_appletv", "smart_tv"):
        assert (await ex.start_activity(activity)).ok
    assert "tv: InputHdmi2" in switch_lines(cfg, "smart_tv", "watch_appletv")
    assert "tv.InputHdmi2" in (await ex.start_activity("watch_appletv")).sent


HOLD = CommandStep(device="appletv", command="Menu", hold_ms=60)


async def test_a_step_can_hold_a_button():
    cfg, drv, _state, ex = make(supports_hold=True)
    cfg.activities["watch_appletv"].on_start = [HOLD]
    await ex.start_activity("watch_appletv")
    assert [c for c in drv.calls if c[1] == "appletv"] == [
        ("hold_start", "appletv", "Menu"), ("hold_stop", "appletv", "Menu")]


async def test_a_held_step_is_pressed_again_and_again_without_native_hold():
    cfg, drv, _state, ex = make()
    ex.repeat_interval_ms = 15
    cfg.activities["watch_appletv"].on_start = [HOLD]
    r = await ex.start_activity("watch_appletv")
    assert r.sent.count("appletv.Menu") == 1 and sent(drv).count("appletv.Menu") >= 3


async def test_a_held_step_stops_when_it_is_interrupted():
    cfg, drv, _state, ex = make(supports_hold=True)
    cfg.activities["watch_appletv"].on_start = [HOLD.model_copy(update={"hold_ms": 5000})]
    task = asyncio.create_task(ex.start_activity("watch_appletv"))
    while ("hold_start", "appletv", "Menu") not in drv.calls:
        await asyncio.sleep(0.005)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert drv.calls[-1] == ("hold_stop", "appletv", "Menu")
