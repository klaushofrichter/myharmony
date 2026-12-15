"""Dry-run a configuration without hardware: what every activity start, switch and
button press would send, plus warnings about likely mistakes.

Uses the same planner and router as the live engine, so what you see here is what
the server would do. Simulation starts from "everything off" and assumes every
command works.
"""

from __future__ import annotations

from myharmony.buttons import BUTTONS, REPEATING_BUTTONS, ROLE_BUTTONS
from myharmony.config.model import CommandStep, Config, DelayStep, Step, WaitForStep
from myharmony.engine.planner import plan_switch
from myharmony.engine.router import resolve_button
from myharmony.engine.state import DeviceState


def _seconds(ms: int) -> str:
    return f"{ms / 1000:.1f} s"


def describe_step(config: Config, step: Step) -> str:
    if isinstance(step, CommandStep):
        times = f" ×{step.repeat}" if step.repeat > 1 else ""
        return f"{step.device}: {step.command}{times}"
    if isinstance(step, DelayStep):
        return f"wait {_seconds(step.delay_ms)}"
    if isinstance(step, WaitForStep):
        return (f"wait until {step.device} {step.state} = {step.equals} "
                f"(max {_seconds(step.timeout_ms)}, then {step.on_timeout})")
    return repr(step)


def _all_off(config: Config) -> dict[str, DeviceState]:
    return {d: DeviceState() if dev.power.always_on else DeviceState(power="off")
            for d, dev in config.devices.items()}


def _states_at(config: Config, activity: str | None) -> dict[str, DeviceState]:
    states = _all_off(config)
    if activity is None:
        return states
    for planned in plan_switch(config, states, activity):
        if planned.effect_device is not None:
            states[planned.effect_device] = states[planned.effect_device].model_copy(
                update=planned.effect)
    return states


def switch_lines(config: Config, source: str | None, target: str | None) -> list[str]:
    """Steps sent when going from `source` to `target` (None = all off)."""
    plan = plan_switch(config, _states_at(config, source), target,
                       include_extras=source != target)
    return [describe_step(config, p.step) for p in plan]


HOLD_SUFFIX = " (repeats while held)"


def repeats_while_held(button: str, steps: list[Step]) -> bool:
    """Same rule as Executor.button_down: one plain command on a repeating button."""
    return (button in REPEATING_BUTTONS and len(steps) == 1
            and isinstance(steps[0], CommandStep) and steps[0].repeat == 1)


def button_map(config: Config, activity: str | None) -> dict[str, str | None]:
    """Every remote button -> what it does in this activity (None = nothing).
    With no activity only the global buttons do something."""
    out: dict[str, str | None] = {}
    for button in BUTTONS:
        r = resolve_button(config, activity, button)
        if r is None:
            out[button] = None
        elif isinstance(r, str):
            out[button] = ("→ all off" if r == "off"
                           else f"→ start {config.activities[r].name}")
        else:
            text = ", ".join(describe_step(config, s) for s in r)
            if repeats_while_held(button, r):
                text += HOLD_SUFFIX
            out[button] = text
    return out


def check_activities(config: Config) -> list[str]:
    """Things that are valid but probably not what you want."""
    warnings: list[str] = []
    used: set[str] = set()
    for act in config.activities.values():
        used.update(d for d, t in act.devices.items() if t.power == "on")
        for dev_id, t in act.devices.items():
            if t.power == "on" and t.input is None and config.devices[dev_id].inputs:
                warnings.append(f"{act.name}: {dev_id} is on but no input is chosen "
                                "(it keeps whatever it had)")
        if "volume" not in act.roles and not {"VolumeUp", "VolumeDown"} & act.buttons.keys():
            warnings.append(f"{act.name}: volume buttons do nothing (no volume device)")
        nav = set(ROLE_BUTTONS["navigation"][:5])
        if "navigation" not in act.roles and not nav & act.buttons.keys():
            warnings.append(f"{act.name}: arrows/Select do nothing (no navigation device)")
    needed_by: dict[str, list[str]] = {}
    with_input: set[str] = set()
    for act in config.activities.values():
        for dev_id, t in act.devices.items():
            if t.power == "on":
                needed_by.setdefault(dev_id, []).append(act.name)
                if t.input is not None:
                    with_input.add(dev_id)
    for dev_id, dev in config.devices.items():
        p = dev.power
        if dev_id in needed_by and not (p.on or p.toggle or p.always_on):
            warnings.append(f"{dev_id}: {', '.join(needed_by[dev_id])} needs it on, "
                            "but it has no power-on command")
        if dev_id in with_input and (p.on or p.toggle) and p.warmup_ms == 0:
            warnings.append(f"{dev_id}: no warm-up time after power-on, so the input command "
                            "follows immediately and may be ignored (set power.warmup_ms)")
        if dev_id not in used:
            warnings.append(f"{dev_id}: not used by any activity")
        if dev.power.toggle and not (dev.power.on and dev.power.off) and not dev.power.always_on:
            warnings.append(
                f"{dev_id}: power is a single toggle, so its state is only assumed; if it is "
                "switched by hand, the next activity change may turn it the wrong way. "
                "Discrete on/off codes or a network driver avoid this.")
    return warnings


def check_data(config: Config) -> dict:
    """The same content as report(), as data for the web app."""
    acts = []
    for act_id, act in config.activities.items():
        acts.append({
            "id": act_id,
            "name": act.name,
            "from_off": switch_lines(config, None, act_id),
            "switch_from": {o: switch_lines(config, o, act_id)
                            for o in config.activities if o != act_id},
            "to_off": switch_lines(config, act_id, None),
            "buttons": button_map(config, act_id),
        })
    return {"activities": acts, "warnings": check_activities(config)}


def _numbered(lines: list[str], indent: str = "    ") -> list[str]:
    if not lines:
        return [f"{indent}(nothing to send)"]
    return [f"{indent}{i}. {line}" for i, line in enumerate(lines, 1)]


def report(config: Config, only: str | None = None) -> str:
    out: list[str] = []
    ids = [only] if only is not None else list(config.activities)
    for act_id in ids:
        act = config.activities[act_id]
        out.append(f"== {act.name} ({act_id}) ==")
        out.append("  Start from all off:")
        out += _numbered(switch_lines(config, None, act_id))
        for other_id, other in config.activities.items():
            if other_id != act_id:
                out.append(f"  Switch from {other.name}:")
                out += _numbered(switch_lines(config, other_id, act_id))
        out.append("  Off from here:")
        out += _numbered(switch_lines(config, act_id, None))
        out.append("  Buttons:")
        unmapped = []
        for button, text in button_map(config, act_id).items():
            if text is None:
                unmapped.append(button)
            else:
                out.append(f"    {button:<15} {text}")
        out.append("  Not mapped: " + (", ".join(unmapped) if unmapped else "(none)"))
        out.append("")
    warnings = check_activities(config)
    out.append("== Warnings ==")
    out += [f"  - {w}" for w in warnings] or ["  (none)"]
    return "\n".join(out) + "\n"
