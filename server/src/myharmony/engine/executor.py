"""Runs planned steps against drivers, one run at a time, and keeps state up to date."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from myharmony.buttons import REPEATING_BUTTONS
from myharmony.config.model import CommandStep, Config, DelayStep, WaitForStep
from myharmony.drivers.base import Driver, DriverError, DriverRegistry
from myharmony.engine.planner import PlannedStep, plan_fix, plan_switch
from myharmony.engine.router import resolve_button
from myharmony.engine.state import StateStore

log = logging.getLogger(__name__)
WAIT_POLL_MS = 200


class RunResult(BaseModel):
    ok: bool
    sent: list[str] = []
    error: str | None = None


class _Abort(Exception):
    pass


@dataclass
class _Hold:
    device: str
    command: str
    driver: Driver
    action: dict[str, Any]
    native: bool
    task: asyncio.Task | None = None
    sent: list[str] = field(default_factory=list)


class Executor:
    def __init__(self, config: Config, registry: DriverRegistry, state: StateStore,
                 repeat_interval_ms: int = 150, max_hold_ms: int = 10000):
        self.config = config
        self.registry = registry
        self.state = state
        self.repeat_interval_ms = repeat_interval_ms
        self.max_hold_ms = max_hold_ms
        self._lock = asyncio.Lock()
        self._holds: dict[str, _Hold] = {}

    def reload(self, config: Config) -> None:
        self.config = config

    # ---- public API -------------------------------------------------------

    async def start_activity(self, target: str | None) -> RunResult:
        async with self._lock:
            return await self._start_locked(target)

    async def fix(self) -> RunResult:
        async with self._lock:
            result = await self._run(plan_fix(self.config, self.state.current_activity))
            self.state.save()
            return result

    async def press(self, button: str) -> RunResult:
        async with self._lock:
            return await self._press_locked(button)

    async def button_down(self, button: str) -> RunResult:
        await self.button_up(button)  # a repeated "down" restarts the hold
        async with self._lock:
            resolved = resolve_button(self.config, self.state.current_activity, button)
            single = (isinstance(resolved, list) and len(resolved) == 1
                      and isinstance(resolved[0], CommandStep) and resolved[0].repeat == 1)
            if button not in REPEATING_BUTTONS or not single:
                return await self._press_locked(button)
            step = resolved[0]
            try:
                drv, action = self.registry.resolve(
                    step.device, self.config.devices[step.device], step.command)
                hold = _Hold(step.device, step.command, drv, action, native=False)
                name = f"{step.device}.{step.command}"
                if await drv.hold_start(step.device, action, command=step.command):
                    hold.native = True
                else:
                    await drv.send(step.device, action, command=step.command)
                    hold.sent.append(name)
            except DriverError as e:
                return RunResult(ok=False, error=str(e))
            hold.task = asyncio.create_task(self._hold_loop(button, hold))
            self._holds[button] = hold
            return RunResult(ok=True, sent=list(hold.sent))

    async def button_up(self, button: str) -> RunResult:
        hold = self._holds.pop(button, None)
        if hold is None:
            return RunResult(ok=True)
        if hold.task is not None:
            hold.task.cancel()
        if hold.native:
            try:
                await hold.driver.hold_stop(hold.device, hold.action, command=hold.command)
            except DriverError as e:
                return RunResult(ok=False, error=str(e))
        return RunResult(ok=True)

    # ---- internals ----------------------------------------------------------

    async def _press_locked(self, button: str) -> RunResult:
        resolved = resolve_button(self.config, self.state.current_activity, button)
        if resolved is None:
            return RunResult(ok=True)
        if isinstance(resolved, str):
            return await self._start_locked(None if resolved == "off" else resolved)
        result = await self._run([PlannedStep(step=s) for s in resolved])
        self.state.save()
        return result

    async def _start_locked(self, target: str | None) -> RunResult:
        result = await self._run(plan_switch(self.config, self.state.all(), target))
        if result.ok:
            self.state.current_activity = target
        self.state.save()
        return result

    async def _hold_loop(self, button: str, hold: _Hold) -> None:
        started = time.monotonic()
        try:
            while True:
                await asyncio.sleep(self.repeat_interval_ms / 1000)
                if (time.monotonic() - started) * 1000 >= self.max_hold_ms:
                    break
                if hold.native:
                    continue
                async with self._lock:
                    await hold.driver.send(hold.device, hold.action, command=hold.command)
        except asyncio.CancelledError:
            return
        except DriverError as e:
            log.warning("hold of %s stopped: %s", button, e)
        # safety limit reached (or driver failed): release as if the button came up
        if self._holds.get(button) is hold:
            self._holds.pop(button)
            if hold.native:
                await hold.driver.hold_stop(hold.device, hold.action, command=hold.command)

    async def _run(self, plan: list[PlannedStep]) -> RunResult:
        sent: list[str] = []
        try:
            for planned in plan:
                step = planned.step
                if isinstance(step, DelayStep):
                    await asyncio.sleep(step.delay_ms / 1000)
                elif isinstance(step, WaitForStep):
                    await self._wait_for(step)
                else:
                    dev = self.config.devices[step.device]
                    drv, action = self.registry.resolve(step.device, dev, step.command)
                    for _ in range(step.repeat):
                        await drv.send(step.device, action, command=step.command)
                        sent.append(f"{step.device}.{step.command}")
                    if planned.effect_device is not None:
                        self.state.set(planned.effect_device, source="assumed", **planned.effect)
        except (DriverError, _Abort) as e:
            return RunResult(ok=False, sent=sent, error=str(e))
        return RunResult(ok=True, sent=sent)

    async def _wait_for(self, step: WaitForStep) -> None:
        deadline = time.monotonic() + step.timeout_ms / 1000
        drivers = self.registry.state_drivers(self.config.devices[step.device])
        while True:
            for drv in drivers:
                st = await drv.get_state(step.device)
                if st is not None and st.get(step.state) == step.equals:
                    return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            await asyncio.sleep(min(WAIT_POLL_MS / 1000, remaining))
        if step.on_timeout == "abort":
            raise _Abort(f"timeout waiting for {step.device}.{step.state} == {step.equals}")
