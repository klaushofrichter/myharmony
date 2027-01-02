"""Runs planned steps against drivers, one run at a time, and keeps state up to date.

Every driver call happens while holding one lock, so commands never interleave:
activity switches, presses, hold repeats, hold stops and config reloads all queue.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

from myharmony.config.model import OFF, CommandStep, Config, DelayStep, WaitForStep
from myharmony.drivers.base import Driver, DriverError, DriverRegistry, MissingCode
from myharmony.engine.planner import (
    PlannedStep,
    assumed_states,
    effect_of,
    plan_fix,
    plan_switch,
    toggle_only,
)
from myharmony.engine.router import repeats_while_held, resolve_button
from myharmony.engine.state import StateStore

log = logging.getLogger(__name__)
WAIT_POLL_MS = 200


class RunResult(BaseModel):
    ok: bool
    sent: list[str] = []
    error: str | None = None
    warnings: list[str] = []


class SendRecord(BaseModel):
    at: str  # ISO-8601 UTC, ends in "Z"
    device: str
    command: str
    driver: str
    ok: bool
    error: str | None = None


HISTORY_SIZE = 200


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class _Abort(Exception):
    pass


class ScreenChanged(Exception):
    """The tapped entry is no longer what the remote's screen shows."""


@dataclass
class _Hold:
    device: str
    command: str
    driver: Driver
    action: dict[str, Any]
    native: bool
    started: float
    confirmed: float  # when the button was last known to be held
    task: asyncio.Task | None = None


class Executor:
    def __init__(self, config: Config, registry: DriverRegistry, state: StateStore,
                 repeat_interval_ms: int = 150, max_hold_ms: int = 10000,
                 hold_timeout_ms: int = 2500):
        self.config = config
        self.registry = registry
        self.state = state
        self.repeat_interval_ms = repeat_interval_ms
        self.max_hold_ms = max_hold_ms
        self.hold_timeout_ms = hold_timeout_ms
        self._lock = asyncio.Lock()
        self._holds: dict[str, _Hold] = {}
        self.history: deque[SendRecord] = deque(maxlen=HISTORY_SIZE)
        self.sends = 0  # all of them, also those the history dropped

    @property
    def current(self) -> str | None:
        """The running activity; None if everything is off, or it was deleted meanwhile."""
        current = self.state.current_activity
        return current if current in self.config.activities else None

    # ---- public API -------------------------------------------------------

    async def reload(self, config: Config) -> None:
        async with self._lock:
            await self._stop_all_holds_locked()
            self.config = config

    async def start_activity(self, target: str | None) -> RunResult:
        async with self._lock:
            return await self._start_locked(target)

    async def assume(self, activity: str) -> RunResult:
        """The activity was started without the server, by a real remote: send nothing."""
        async with self._lock:
            await self._stop_all_holds_locked()
            for device, state in assumed_states(self.config, activity).items():
                self.state.set(device, source="assumed", **state)
            self.state.current_activity = activity
            self.state.save()
            return RunResult(ok=True)

    async def fix(self) -> RunResult:
        async with self._lock:
            await self._stop_all_holds_locked()
            result = await self._run(plan_fix(self.config, self.current))
            self.state.save()
            return result

    async def press(self, button: str) -> RunResult:
        async with self._lock:
            return await self._press_locked(button)

    async def press_screen(self, activity: str, index: int, label: str) -> RunResult:
        """An entry on the remote's screen; ScreenChanged if it is not there any more."""
        async with self._lock:
            act = self.config.activities.get(activity)
            if act is None or activity != self.current \
                    or not 0 <= index < len(act.screen) or act.screen[index].label != label:
                raise ScreenChanged
            return await self._run([PlannedStep(step=s) for s in act.screen[index].steps])

    async def send_command(self, device: str, command: str) -> RunResult:
        """One command of one device, once: for trying it out."""
        async with self._lock:
            return await self._run([PlannedStep(step=CommandStep(device=device, command=command))])

    async def button_down(self, button: str) -> RunResult:
        async with self._lock:
            # One at a time, like a real remote; a repeated "down" restarts the hold.
            await self._stop_all_holds_locked()
            resolved = resolve_button(self.config, self.current, button)
            if not isinstance(resolved, list) or not repeats_while_held(button, resolved):
                return await self._press_locked(button)
            step = resolved[0]
            sent = [f"{step.device}.{step.command}"]
            try:
                drv, action = self._resolve(step)
                now = time.monotonic()
                hold = _Hold(step.device, step.command, drv, action, native=False,
                             started=now, confirmed=now)
                hold.native = await self._hold_start(drv, step.device, action, step.command)
                if not hold.native:
                    await self._send(drv, step.device, action, step.command)
            except DriverError as e:
                return RunResult(ok=False, error=str(e))
            hold.task = asyncio.create_task(self._hold_loop(button, hold))
            self._holds[button] = hold
            return RunResult(ok=True, sent=sent)

    async def button_hold(self, button: str) -> RunResult:
        """"Still held": without this every hold_timeout_ms the hold ends, in case the phone
        went away. Takes no lock, so a slow send can't delay it; never starts a hold."""
        hold = self._holds.get(button)
        if hold is not None:
            hold.confirmed = time.monotonic()
        return RunResult(ok=True)

    async def button_up(self, button: str) -> RunResult:
        async with self._lock:
            error = await self._stop_hold_locked(button)
        return RunResult(ok=error is None, error=error)

    # ---- internals (call only while holding the lock) -----------------------

    async def _stop_hold_locked(self, button: str) -> str | None:
        hold = self._holds.pop(button, None)
        if hold is None:
            return None
        if hold.task is not None and hold.task is not asyncio.current_task():
            hold.task.cancel()
        if hold.native:
            try:
                await hold.driver.hold_stop(hold.device, hold.action, command=hold.command)
            except DriverError as e:
                log.warning("stopping hold of %s failed: %s", button, e)
                return str(e)
        return None

    async def _stop_all_holds_locked(self) -> None:
        for button in list(self._holds):
            await self._stop_hold_locked(button)

    async def _press_locked(self, button: str) -> RunResult:
        resolved = resolve_button(self.config, self.current, button)
        if resolved is None:
            return RunResult(ok=True)
        if isinstance(resolved, str):
            return await self._start_locked(None if resolved == OFF else resolved)
        return await self._run([PlannedStep(step=s) for s in resolved])

    async def _start_locked(self, target: str | None) -> RunResult:
        await self._stop_all_holds_locked()
        # Not self.current: a deleted activity was never turned off, so "off" is a change.
        same = target == self.state.current_activity
        # A remote that was loaded switches devices by itself, so memory may be wrong.
        resend = bool(self.state.loaded)
        plan = plan_switch(self.config, self.state.all(), target, include_extras=not same,
                           resend=resend)
        for device, wanted in (self.config.activities[target].devices if target else {}).items():
            if wanted.power == "on" and wanted.input is None:
                self.state.set(device, input=None)  # may show anything from now on
        result = await self._run(plan)
        if resend:
            result.warnings += [f"{name} was left alone: it has only a power toggle"
                                for name in toggle_only(self.config, target)]
        if result.ok:
            self.state.current_activity = target
        self.state.save()
        return result

    def _hold_ends(self, hold: _Hold) -> float:
        return min(hold.started + self.max_hold_ms / 1000,
                   hold.confirmed + self.hold_timeout_ms / 1000)

    async def _hold_loop(self, button: str, hold: _Hold) -> None:
        try:
            while True:
                delay = self.repeat_interval_ms / 1000
                if hold.native:  # nothing to repeat: just wake when it may have to end
                    delay = max(self._hold_ends(hold) - time.monotonic(), 0.001)
                await asyncio.sleep(delay)
                async with self._lock:
                    if self._holds.get(button) is not hold:
                        return  # replaced or released meanwhile
                    if time.monotonic() >= self._hold_ends(hold):  # the release got lost
                        await self._stop_hold_locked(button)
                        return
                    if not hold.native:
                        await self._send(hold.driver, hold.device, hold.action, hold.command)
        except asyncio.CancelledError:
            return
        except Exception as e:  # noqa: BLE001 - never leave a hold running after an error
            log.warning("hold of %s stopped: %s", button, e)
            async with self._lock:
                if self._holds.get(button) is hold:
                    await self._stop_hold_locked(button)

    async def _send(self, drv: Driver, device: str, action: dict[str, Any],
                    command: str) -> None:
        """Every driver send goes through here or _hold_start, so the history sees them all."""
        at = _now()
        try:
            await drv.send(device, action, command=command)
        except DriverError as e:
            self._record(at, drv, device, command, e)
            raise
        self._record(at, drv, device, command)

    async def _hold_start(self, drv: Driver, device: str, action: dict[str, Any],
                          command: str) -> bool:
        at = _now()
        try:
            native = await drv.hold_start(device, action, command=command)
        except DriverError as e:
            self._record(at, drv, device, command, e)
            raise
        if native:
            self._record(at, drv, device, command)
        return native

    async def _hold(self, drv: Driver, device: str, action: dict[str, Any], command: str,
                    hold_ms: int) -> None:
        """Press, wait, release: a step that holds a button."""
        end = time.monotonic() + hold_ms / 1000
        if await self._hold_start(drv, device, action, command):
            try:
                await asyncio.sleep(hold_ms / 1000)
            finally:
                await drv.hold_stop(device, action, command=command)
            return
        while True:
            await self._send(drv, device, action, command)
            if time.monotonic() + self.repeat_interval_ms / 1000 >= end:
                return
            await asyncio.sleep(self.repeat_interval_ms / 1000)

    def _record(self, at: str, drv: Driver, device: str, command: str,
                failure: DriverError | None = None) -> None:
        self.sends += 1
        self.history.append(SendRecord(at=at, device=device, command=command, driver=drv.name,
                                       ok=failure is None,
                                       error=None if failure is None else str(failure)))

    def _resolve(self, step: CommandStep) -> tuple[Driver, dict[str, Any]]:
        """The driver and action for a command; DriverError if it can't be sent as configured."""
        drv, action = self.registry.resolve(
            step.device, self.config.devices[step.device], step.command)
        if p := drv.problem(step.device, action, command=step.command):
            raise DriverError(p) if action else MissingCode(p)
        return drv, action

    def _check(self, plan: list[PlannedStep]) -> tuple[list[PlannedStep], list[str], list[str]]:
        """Before anything is sent: (steps to run, problems, warnings)."""
        run, problems, warnings = [], [], []
        for planned in plan:
            if isinstance(planned.step, CommandStep):
                try:
                    self._resolve(planned.step)
                except DriverError as e:
                    if planned.optional and isinstance(e, MissingCode):
                        warnings.append(f"{planned.step.device} was not turned off: {e}")
                    else:
                        problems.append(str(e))
                    continue
            run.append(planned)
        return run, list(dict.fromkeys(problems)), warnings

    async def _run(self, plan: list[PlannedStep]) -> RunResult:
        sent: list[str] = []
        plan, problems, warnings = self._check(plan)
        if problems:
            return RunResult(ok=False, error="; ".join(problems), warnings=warnings)
        try:
            for planned in plan:
                step = planned.step
                if isinstance(step, DelayStep):
                    await asyncio.sleep(step.delay_ms / 1000)
                elif isinstance(step, WaitForStep):
                    await self._wait_for(step)
                else:
                    drv, action = self._resolve(step)
                    for _ in range(step.repeat):
                        if step.hold_ms is None:
                            await self._send(drv, step.device, action, step.command)
                        else:
                            await self._hold(drv, step.device, action, step.command, step.hold_ms)
                        sent.append(f"{step.device}.{step.command}")
                        self._remember(step.device, effect_of(
                            planned, self.config.devices[step.device], self.state.get(step.device)))
        except (DriverError, _Abort) as e:
            return RunResult(ok=False, sent=sent, error=str(e), warnings=warnings)
        return RunResult(ok=True, sent=sent, warnings=warnings)

    def _remember(self, device: str, effect: dict[str, Any]) -> None:
        if effect:
            self.state.set(device, source="assumed", **effect)
            self.state.save()

    async def _wait_for(self, step: WaitForStep) -> None:
        deadline = time.monotonic() + step.timeout_ms / 1000
        device = self.config.devices[step.device]
        if self.registry.simulated is not None:
            return  # no real state to wait for, so it counts as reached
        drivers = self.registry.state_drivers(device)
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
