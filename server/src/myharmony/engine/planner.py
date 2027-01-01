"""Turn "go to activity X" into the shortest list of steps (Harmony-style diff)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from myharmony.config.model import CommandStep, Config, DelayStep, Device, Step
from myharmony.engine.state import DeviceState


class PlannedStep(BaseModel):
    step: Step
    effect: dict[str, Any] = {}
    optional: bool = False  # skipped with a warning when it can't be sent


def _wanted(config: Config, target: str | None) -> dict[str, tuple[str, str | None]]:
    """device id -> (wanted power, wanted input) for every configured device."""
    act = config.activities[target] if target is not None else None
    out = {}
    for dev_id, dev in config.devices.items():
        t = act.devices.get(dev_id) if act else None
        if t is not None and t.power == "on":
            out[dev_id] = ("on", t.input)
        elif dev.power.always_on:
            out[dev_id] = ("keep", None)
        else:
            out[dev_id] = ("off", None)
    return out


def _assumed_power(always_on: bool, cur: DeviceState) -> str:
    """Unknown power counts as off, except for always-on devices, which count as on."""
    if cur.power != "unknown":
        return cur.power
    return "on" if always_on else "off"


def _cmd(dev_id: str, command: str, optional: bool = False, **effect) -> PlannedStep:
    return PlannedStep(step=CommandStep(device=dev_id, command=command),
                       effect=effect, optional=optional)


def _build(config: Config, states: dict[str, DeviceState], target: str | None,
           force: bool, include_extras: bool = True) -> list[PlannedStep]:
    wanted = _wanted(config, target)
    plan: list[PlannedStep] = []
    warmups: list[int] = []

    for dev_id, (power, _) in wanted.items():
        if power != "on":
            continue
        dev, cur = config.devices[dev_id], states.get(dev_id, DeviceState())
        if cur.power == "on" and not force:
            continue
        if dev.power.on:
            plan.append(_cmd(dev_id, dev.power.on, power="on"))
        elif (dev.power.toggle and not force
              and _assumed_power(dev.power.always_on, cur) == "off"):
            plan.append(_cmd(dev_id, dev.power.toggle, power="on"))
        else:
            continue
        warmups.append(dev.power.warmup_ms)

    if warmups and max(warmups) > 0:
        plan.append(PlannedStep(step=DelayStep(delay_ms=max(warmups))))

    for dev_id, (power, inp) in wanted.items():
        if power != "on" or inp is None:
            continue
        cur = states.get(dev_id, DeviceState())
        if cur.input == inp and not force:
            continue
        plan.append(_cmd(dev_id, config.devices[dev_id].inputs[inp], input=inp))

    for dev_id, (power, _) in wanted.items():
        if power != "off":
            continue
        dev, cur = config.devices[dev_id], states.get(dev_id, DeviceState())
        if cur.power == "off" and not force:
            continue
        if dev.power.off:
            plan.append(_cmd(dev_id, dev.power.off, optional=True, power="off", input=None))
        elif dev.power.toggle and cur.power == "on" and not force:
            plan.append(_cmd(dev_id, dev.power.toggle, optional=True, power="off", input=None))
        # toggle-only and unknown: never guess, leave it alone

    if include_extras:
        extra = config.activities[target].on_start if target is not None else config.off_steps
        plan += [PlannedStep(step=s) for s in extra]
    return plan


def plan_switch(config: Config, states: dict[str, DeviceState], target: str | None,
                include_extras: bool = True, resend: bool = False) -> list[PlannedStep]:
    """include_extras=False leaves out on_start/off_steps (used when re-entering the same target).
    resend=True trusts no memory: everything is sent, except toggles (see toggle_only)."""
    return _build(config, states, target, force=resend, include_extras=include_extras or resend)


def toggle_only(config: Config, target: str | None) -> list[str]:
    """Names of devices whose power can't be set for the target without knowing their state."""
    return [dev.name for dev_id, (power, _) in _wanted(config, target).items()
            if (dev := config.devices[dev_id]).power.toggle
            and ((power == "on" and not dev.power.on) or (power == "off" and not dev.power.off))]


def assumed_states(config: Config, target: str | None) -> dict[str, dict[str, Any]]:
    """device id -> what its state is when the target runs, started by someone else."""
    return {dev_id: {"power": power, "input": inp}
            for dev_id, (power, inp) in _wanted(config, target).items() if power != "keep"}


def effect_of(planned: PlannedStep, dev: Device, cur: DeviceState) -> dict[str, Any]:
    """What sending a command once changes: as planned, or, for a button or a step that someone
    set up, what the command is known for."""
    if planned.effect:
        return planned.effect
    command = planned.step.command
    if command == dev.power.on:
        return {"power": "on"}
    if command == dev.power.off or (command == dev.power.toggle and cur.power == "on"):
        return {"power": "off", "input": None}
    if command == dev.power.toggle and cur.power == "off":
        return {"power": "on"}
    inp = next((name for name, cmd in dev.inputs.items() if cmd == command), None)
    return {"input": inp} if inp is not None else {}


def plan_fix(config: Config, target: str | None) -> list[PlannedStep]:
    """Harmony's "Help": resend the whole target state; toggle-only power is never resent."""
    return _build(config, {}, target, force=True, include_extras=False)
