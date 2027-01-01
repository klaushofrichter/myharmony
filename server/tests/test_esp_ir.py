"""The esp_ir driver: stored codes become signals on the IR device."""

import asyncio
import itertools

import pytest
from fake_board import FakeBoard
from test_ir_link import link_to, until

from myharmony.config.store import validate_raw
from myharmony.drivers.base import DriverError, DriverRegistry
from myharmony.drivers.esp_ir import EspIrDriver
from myharmony.engine.executor import Executor
from myharmony.engine.state import StateStore
from myharmony.ir.codes import encode

CODE = {"protocol": "nec", "address": 4, "command": 8}


@pytest.fixture
async def rig(basic_raw):
    """(board, link, executor) with IR codes for the receiver, in Watch Apple TV."""
    avr = basic_raw["devices"]["avr"]
    avr["drivers"] = ["esp_ir"]
    avr["commands"] = {k: {"esp_ir": CODE | {"command": i}} for i, k in enumerate(avr["commands"])}
    async with FakeBoard() as board:
        link = link_to(board)
        await link.start()
        await until(lambda: link.status()["connected"])
        ex = Executor(validate_raw(basic_raw), DriverRegistry([EspIrDriver(link)]),
                      StateStore(None))
        ex.state.current_activity = "watch_appletv"
        yield board, link, ex
        await link.stop()


def signals(board):
    return [(kind, m["intro"]) for kind, m in board.played]


def intro(command):
    return encode(CODE | {"command": command}).intro


async def test_press_plays_the_code_once(rig):
    board, _link, ex = rig
    assert (await ex.press("Mute")).ok
    (kind, msg), = board.played
    assert kind == "send" and msg["count"] == 0 and msg["carrier"] == 38000
    assert msg["intro"] == intro(6)


async def test_hold_is_native_and_stops(rig):
    board, _link, ex = rig
    assert (await ex.button_down("VolumeUp")).ok
    assert (await ex.button_up("VolumeUp")).ok
    assert signals(board) == [("hold", intro(4))] and board.hold_ends == ["stop"]


async def test_quick_holds_and_a_press_in_between(rig):
    board, _link, ex = rig
    await asyncio.gather(ex.button_down("VolumeUp"), ex.button_down("VolumeDown"),
                         ex.press("Mute"))
    assert signals(board) == [("hold", intro(4)), ("hold", intro(5)), ("send", intro(6))]
    assert board.hold_ends == ["stop", "new signal"]
    assert (await ex.button_up("VolumeUp")).ok and (await ex.button_up("VolumeDown")).ok


async def test_release_after_the_link_dropped(rig):
    board, link, ex = rig
    await ex.button_down("VolumeUp")
    await board.drop()
    await until(lambda: board.hold_ends == ["link lost"])
    assert (await ex.button_up("VolumeUp")).ok
    await until(lambda: link.status()["connected"])
    assert (await ex.press("Mute")).ok


async def test_no_answer_names_the_command(rig, monkeypatch):
    monkeypatch.setattr("myharmony.drivers.esp_ir.ANSWER_S", 0.1)
    board, _link, ex = rig
    board.silent = True
    r = await ex.press("Mute")
    assert not r.ok and "avr.Mute" in r.error


async def test_off_without_an_ir_device_is_an_error(rig):
    """Only a missing code may be skipped: otherwise "off" does nothing and looks fine."""
    _board, _link, ex = rig
    ex.registry = DriverRegistry([EspIrDriver(None)])
    ex.state.set("avr", source="assumed", power="on")
    r = await ex.start_activity(None)
    assert not r.ok and "no IR device" in r.error
    assert ex.state.current_activity == "watch_appletv"


async def test_off_without_a_driver_is_an_error(rig):
    _board, _link, ex = rig
    ex.registry = DriverRegistry([])
    r = await ex.start_activity(None)
    assert not r.ok and "no driver" in r.error


def test_problems():
    assert EspIrDriver(None).problem("avr", CODE, command="Mute") == "no IR device is configured"
    online = EspIrDriver(object())
    assert online.problem("avr", {}, command="Mute") == "no code yet for avr.Mute"
    assert online.problem("avr", CODE, command="Mute") is None


async def test_without_a_device_sending_is_an_error():
    with pytest.raises(DriverError):
        await EspIrDriver(None).send("avr", CODE, command="Mute")


KASEIKYO = {"protocol": "kaseikyo", "genre1": 4, "genre2": 1, "data": 5, "id": 0}


@pytest.mark.parametrize("code", [{"protocol": "denon", "address": 2, "command": 79},
                                  KASEIKYO | {"vendor": 0x3254}])
async def test_holding_a_denon_button_is_separate_presses(rig, code):
    """Held without a break, an AVR-X2700H raises the volume by 4 dB nine times a second.
    It takes presses for separate ones if they start at least 200 ms apart."""
    board, _link, ex = rig
    times = []
    board.played = type("Log", (list,), {"append": lambda self, x: (
        times.append(asyncio.get_running_loop().time()), list.append(self, x))})()
    ex.config.devices["avr"].commands["VolumeUp"]["esp_ir"] = code
    assert (await ex.button_down("VolumeUp")).ok
    await until(lambda: len(board.played) >= 3)
    assert (await ex.button_up("VolumeUp")).ok
    assert {kind for kind, _ in board.played} == {"send"}
    assert min(b - a for a, b in itertools.pairwise(times)) >= 0.2


async def test_others_with_denons_kind_of_code_hold_as_usual(rig):
    board, _link, ex = rig
    ex.config.devices["avr"].commands["VolumeUp"]["esp_ir"] = KASEIKYO | {"vendor": 0x2002}
    await ex.button_down("VolumeUp")
    await ex.button_up("VolumeUp")
    assert [kind for kind, _ in board.played] == ["hold"]
