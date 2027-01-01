"""The denon_avr driver: commands over the network, through the real engine."""

import asyncio
import socket

import pytest
from fake_denon import FakeDenon

from myharmony.config.store import validate_raw
from myharmony.drivers import denon_avr
from myharmony.drivers.base import DriverRegistry
from myharmony.drivers.denon_avr import DenonAvrDriver
from myharmony.engine.executor import Executor
from myharmony.engine.state import StateStore


@pytest.fixture
async def rig(basic_raw, monkeypatch):
    """(receiver, executor) with the receiver on the network, in Watch Apple TV."""
    monkeypatch.setattr(denon_avr, "AFTER_ON_S", 0.1)
    monkeypatch.setattr(denon_avr, "LIMIT_S", 0.5)
    monkeypatch.setattr(denon_avr, "ANSWER_S", 0.15)
    avr = basic_raw["devices"]["avr"]
    avr["drivers"] = ["denon_avr"]
    avr["power"]["warmup_ms"] = 0
    avr["commands"] = {c: {"denon_avr": denon_avr.action_for(c)} for c in avr["commands"]}
    async with FakeDenon() as box:
        ex = Executor(validate_raw(basic_raw),
                      DriverRegistry([DenonAvrDriver("127.0.0.1", box.port)]), StateStore(None))
        ex.state.current_activity = "watch_appletv"
        yield box, ex


async def test_one_press_is_one_command(rig):
    box, ex = rig
    assert (await ex.press("VolumeUp")).ok
    assert box.got == ["MVUP"] and box.state["MV"] == "51"


async def test_holding_repeats_on_one_connection_and_stops(rig):
    box, ex = rig
    ex.repeat_interval_ms = 20
    assert (await ex.button_down("VolumeUp")).ok
    await asyncio.sleep(0.5)
    assert (await ex.button_up("VolumeUp")).ok
    count = len(box.got)
    assert count >= 3 and set(box.got) == {"MVUP"} and box.connections == 1
    await asyncio.sleep(0.15)
    assert len(box.got) == count


async def test_messages_keep_their_distance(rig):
    box, ex = rig
    await ex.press("VolumeUp")
    await ex.press("VolumeDown")
    gaps = [b - a for a, b in zip(box.times, box.times[1:], strict=False)]
    assert len(gaps) == 3 and min(gaps) > 0.04


async def test_mute_goes_by_what_the_receiver_says_now(rig):
    box, ex = rig
    await ex.press("Mute")
    assert box.got == ["MUON"]
    box.knob("MU", "OFF")  # someone else turned the sound on again
    await asyncio.sleep(0.05)
    await ex.press("Mute")
    assert box.got == ["MUON", "MUON"]


async def test_switching_on_waits_before_the_input(rig):
    box, ex = rig
    box.state["PW"] = "STANDBY"
    assert (await ex.send_command("avr", "PowerOn")).ok
    done = box.times[-1]
    assert (await ex.send_command("avr", "InputMediaPlayer")).ok
    assert box.got == ["PWON", "SIMPLAY"] and box.state["SI"] == "MPLAY"
    assert box.times[box.times.index(done) + 1] - box.times[0] >= 0.1


async def test_an_input_it_missed_while_waking_up_is_sent_again(rig):
    box, ex = rig
    box.deaf = 1
    assert (await ex.send_command("avr", "InputMediaPlayer")).ok
    assert box.got == ["SIMPLAY", "SIMPLAY"] and box.state["SI"] == "MPLAY"


async def test_it_may_be_quiet_while_it_changes_the_input(rig, monkeypatch):
    monkeypatch.undo()  # with the real times
    box, ex = rig
    box.busy_s = 2.1
    assert (await ex.send_command("avr", "InputMediaPlayer")).ok
    assert box.got == ["SIMPLAY"]


async def test_volume_right_after_an_input_change(rig, monkeypatch):
    monkeypatch.undo()
    box, ex = rig
    box.busy_s = 1.5
    box._do("SIMPLAY")
    assert (await ex.press("VolumeUp")).ok and box.state["MV"] == "51"


async def test_a_command_it_does_not_follow_is_an_error(rig):
    box, ex = rig
    box.deaf = 100
    r = await ex.send_command("avr", "InputMediaPlayer")
    assert not r.ok and "avr.InputMediaPlayer" in r.error and "did not" in r.error


async def test_volume_while_it_is_off_is_an_error(rig):
    box, ex = rig
    box.state["PW"] = "STANDBY"
    r = await ex.press("VolumeUp")
    assert not r.ok and "is off" in r.error and box.got == ["MVUP"]


async def test_no_answer_is_an_error_in_time(rig):
    box, ex = rig
    box.silent = True
    async with asyncio.timeout(1.5):
        for command in ("VolumeUp", "Mute", "PowerOff"):
            r = await ex.send_command("avr", command)
            assert not r.ok and "did not answer" in r.error


async def test_a_lost_connection_is_made_again(rig):
    box, ex = rig
    await ex.press("VolumeUp")
    box.drop()
    await asyncio.sleep(0.05)
    assert (await ex.press("VolumeUp")).ok
    assert box.got == ["MVUP", "MVUP"] and box.connections == 2


async def test_the_connection_is_not_kept_for_long(rig, monkeypatch):
    monkeypatch.setattr(denon_avr, "IDLE_S", 0.05)
    box, ex = rig
    await ex.press("VolumeUp")
    async with asyncio.timeout(1):
        while not box._writer.is_closing():
            await asyncio.sleep(0.01)


async def test_an_unreachable_receiver_says_what_to_check(rig):
    _box, ex = rig
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))  # not listening: refused
        ex.registry = DriverRegistry([DenonAvrDriver("127.0.0.1", s.getsockname()[1])])
        r = await ex.press("VolumeUp")
    assert not r.ok and "cannot reach" in r.error and "Always On" in r.error
    assert "127.0.0.1" not in r.error


async def test_steps_can_wait_for_its_state(rig):
    box, _ex = rig
    drv = DenonAvrDriver("127.0.0.1", box.port)
    assert await drv.get_state("avr") == {"power": "on", "input": "GAME", "mute": "off"}
    box.state["PW"] = "STANDBY"
    assert (await drv.get_state("avr"))["power"] == "off"
    box.silent = True
    assert await drv.get_state("avr") is None


@pytest.mark.parametrize("action", [
    {"send": "PWON\rSYPANEL LOCK ON"}, {"send": "SYREMOTE LOCK ON"}, {"send": "UGIDN"},
    {"send": "PW?"}, {"send": ""}, {"send": 5}, {"toggle": "PW"}, {"send": "PWON", "x": 1}])
def test_other_actions_are_refused(action):
    assert "avr.X" in DenonAvrDriver("h").problem("avr", action, command="X")


def test_problems():
    drv = DenonAvrDriver("h")
    assert "no network command yet" in drv.problem("avr", {}, command="Mute")
    for action in denon_avr.COMMANDS.values():
        assert drv.problem("avr", action, command="X") is None


def test_names_are_found_however_they_are_written():
    assert denon_avr.action_for("InputBlu-ray") == denon_avr.action_for("InputBluRay") \
        == {"send": "SIBD"}
    assert denon_avr.action_for("Netflix") is None
