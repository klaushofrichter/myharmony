"""Simulation mode (any configured command succeeds) and the log of sent commands."""

import pytest
from conftest import esp_only
from test_executor import make

from myharmony.config.model import Config
from myharmony.drivers.base import DriverError, DriverRegistry
from myharmony.drivers.fake import FakeDriver
from myharmony.drivers.simulated import SimulatedDriver


def test_simulation_resolves_any_configured_command(basic_raw):
    cfg = esp_only(basic_raw)
    sim = SimulatedDriver()
    drv, action = DriverRegistry([], simulated=sim).resolve("avr", cfg.devices["avr"], "PowerOn")
    assert drv is sim and action == {"protocol": "nec", "address": 1, "command": 0}


def test_simulation_still_rejects_unknown_command(basic_raw):
    cfg = esp_only(basic_raw)
    with pytest.raises(DriverError):
        DriverRegistry([], simulated=SimulatedDriver()).resolve("avr", cfg.devices["avr"], "Nope")


def test_simulation_replaces_registered_drivers(basic_raw):
    cfg = Config.model_validate(basic_raw)
    sim = SimulatedDriver()
    reg = DriverRegistry([FakeDriver()], simulated=sim)
    drv, _ = reg.resolve("avr", cfg.devices["avr"], "PowerOn")
    assert drv is sim
    assert reg.state_drivers(cfg.devices["avr"]) == []


async def test_history_records_sends_and_failures():
    _cfg, _drv, _state, ex = make(fail_on={"avr.InputMediaPlayer"})
    result = await ex.start_activity("watch_appletv")
    assert not result.ok
    rows = [(r.device, r.command, r.ok) for r in ex.history]
    assert rows == [("tv", "PowerToggle", True), ("avr", "PowerOn", True),
                    ("tv", "InputHdmi2", True), ("avr", "InputMediaPlayer", False)]
    last = ex.history[-1]
    assert "fake failure" in last.error and last.driver == "fake"
    assert last.at.endswith("Z")


async def test_history_records_presses_and_hold_repeats():
    _cfg, _drv, _state, ex = make()
    ex.repeat_interval_ms = 20
    await ex.start_activity("watch_appletv")
    n = len(ex.history)
    await ex.press("Mute")
    assert [(r.device, r.command) for r in list(ex.history)[n:]] == [("avr", "Mute")]
    await ex.button_down("VolumeUp")
    import asyncio
    await asyncio.sleep(0.07)
    await ex.button_up("VolumeUp")
    ups = [r for r in ex.history if r.command == "VolumeUp"]
    assert len(ups) >= 2


async def test_history_is_bounded():
    _cfg, _drv, _state, ex = make()
    await ex.start_activity("watch_appletv")
    for _ in range(300):
        await ex.press("Mute")
    assert len(ex.history) == 200


async def test_simulation_satisfies_wait_for_without_state_driver(basic_raw):
    """A real config's wait_for steps must not hang or abort in simulation mode."""
    import time

    from myharmony.engine.executor import Executor
    from myharmony.engine.state import StateStore
    basic_raw["activities"]["watch_appletv"]["on_start"] = [
        {"device": "avr", "state": "power", "equals": "on", "timeout_ms": 3000}]
    cfg = esp_only(basic_raw)
    for d in cfg.devices.values():
        d.power.warmup_ms = 0
    ex = Executor(cfg, DriverRegistry([], simulated=SimulatedDriver()), StateStore(None))
    t0 = time.monotonic()
    result = await ex.start_activity("watch_appletv")
    assert result.ok, result.error
    assert time.monotonic() - t0 < 1
