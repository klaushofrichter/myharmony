"""Dry-run a configuration without hardware: what every activity start, switch and
button press would send, plus warnings about likely mistakes.

Uses the same planner and router as the live engine, so what you see here is what
the server would do. Simulation starts from "everything off" and assumes every
command works.
"""

from __future__ import annotations

from myharmony.buttons import BUTTONS, ROLE_BUTTONS
from myharmony.config.model import (
    OFF,
    CommandStep,
    Config,
    DelayStep,
    Step,
    WaitForStep,
    missing_codes,
)
from myharmony.engine.planner import effect_of, plan_switch
from myharmony.engine.router import repeats_while_held, resolve_button
from myharmony.engine.state import DeviceState
from myharmony.remotes import label_warnings


def _seconds(ms: int) -> str:
    return f"{ms / 1000:.1f} s"


def describe_step(step: Step) -> str:
    if isinstance(step, CommandStep):
        times = f" ×{step.repeat}" if step.repeat > 1 else ""
        held = f" held for {_seconds(step.hold_ms)}" if step.hold_ms else ""
        return f"{step.device}: {step.command}{held}{times}"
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
        if isinstance(step := planned.step, CommandStep):
            for _ in range(step.repeat):
                cur = states[step.device]
                states[step.device] = cur.model_copy(
                    update=effect_of(planned, config.devices[step.device], cur))
    return states


def switch_lines(config: Config, source: str | None, target: str | None,
                 source_states: dict[str, DeviceState] | None = None) -> list[str]:
    """Steps sent when going from `source` to `target` (None = all off)."""
    if source_states is None:
        source_states = _states_at(config, source)
    plan = plan_switch(config, source_states, target, include_extras=source != target)
    return [describe_step(p.step) for p in plan]


HOLD_SUFFIX = " (repeats while held)"


def button_actions(config: Config, activity: str | None) -> dict[str, tuple[str, bool] | None]:
    """Every remote button -> (what it does, whether holding it repeats), or None for nothing.
    With no activity only the global buttons do something."""
    out: dict[str, tuple[str, bool] | None] = {}
    for button in BUTTONS:
        r = resolve_button(config, activity, button)
        if r is None:
            out[button] = None
        elif isinstance(r, str):
            out[button] = ("→ all off" if r == OFF
                           else f"→ start {config.activities[r].name}", False)
        else:
            out[button] = (", ".join(describe_step(s) for s in r), repeats_while_held(button, r))
    return out


def screen_entries(config: Config, activity: str | None) -> list[dict[str, str]]:
    """The entries on a remote's screen while `activity` runs."""
    if activity not in config.activities:
        return []
    return [{"label": e.label, "does": ", ".join(describe_step(s) for s in e.steps)}
            for e in config.activities[activity].screen]


def button_map(config: Config, activity: str | None) -> dict[str, str | None]:
    """button_actions() as one line of text per button."""
    return {b: None if a is None else a[0] + (HOLD_SUFFIX if a[1] else "")
            for b, a in button_actions(config, activity).items()}


def check_activities(config: Config) -> list[str]:
    """Things that are valid but probably not what you want."""
    warnings: list[str] = []
    for act in config.activities.values():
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
        if dev_id in needed_by and (missing := missing_codes(dev)):
            warnings.append(f"{dev_id}: no code yet for {', '.join(missing)}")
        if dev_id not in needed_by:
            warnings.append(f"{dev_id}: not used by any activity")
        if dev.power.toggle and not (dev.power.on and dev.power.off) and not dev.power.always_on:
            warnings.append(
                f"{dev_id}: power is a single toggle, so its state is only assumed; if it is "
                "switched by hand, the next activity change may turn it the wrong way. "
                "Discrete on/off codes or a network driver avoid this.")
    return warnings + label_warnings(config)


def check_data(config: Config, only: str | None = None) -> dict:
    """Every activity (or just `only`): what starting it, switching to it and turning it
    off would send, and what each button does; plus warnings."""
    states = {a: _states_at(config, a) for a in (None, *config.activities)}
    acts = []
    for act_id in [only] if only is not None else config.activities:
        acts.append({
            "id": act_id,
            "name": config.activities[act_id].name,
            "from_off": switch_lines(config, None, act_id, states[None]),
            "switch_from": {o: switch_lines(config, o, act_id, states[o])
                            for o in config.activities if o != act_id},
            "to_off": switch_lines(config, act_id, None, states[act_id]),
            "buttons": button_map(config, act_id),
            "screen": screen_entries(config, act_id),
        })
    return {"activities": acts, "warnings": check_activities(config)}


def _numbered(lines: list[str], indent: str = "    ") -> list[str]:
    if not lines:
        return [f"{indent}(nothing to send)"]
    return [f"{indent}{i}. {line}" for i, line in enumerate(lines, 1)]


def report(config: Config, only: str | None = None) -> str:
    """check_data() as plain text."""
    data = check_data(config, only)
    out: list[str] = []
    for act in data["activities"]:
        out.append(f"== {act['name']} ({act['id']}) ==")
        out.append("  Start from all off:")
        out += _numbered(act["from_off"])
        for other_id, lines in act["switch_from"].items():
            out.append(f"  Switch from {config.activities[other_id].name}:")
            out += _numbered(lines)
        out.append("  Off from here:")
        out += _numbered(act["to_off"])
        out.append("  Buttons:")
        unmapped = [b for b, text in act["buttons"].items() if text is None]
        out += [f"    {b:<15} {text}" for b, text in act["buttons"].items() if text is not None]
        out.append("  Not mapped: " + (", ".join(unmapped) if unmapped else "(none)"))
        if act["screen"]:
            out.append("  On the remote's screen:")
            out += [f"    {e['label']:<15} {e['does']}" for e in act["screen"]]
        out.append("")
    out.append("== Warnings ==")
    out += [f"  - {w}" for w in data["warnings"]] or ["  (none)"]
    return "\n".join(out) + "\n"
