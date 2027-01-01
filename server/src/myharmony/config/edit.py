"""What a configuration change does: revision, diff, affected activities, write result."""

from __future__ import annotations

import difflib
import hashlib
import json

from pydantic import BaseModel

from myharmony.config.model import IR_DRIVER, Activity, Config, DelayStep
from myharmony.config.store import dump_config_yaml
from myharmony.ir import codes


class WriteResult(BaseModel):
    saved: bool
    revision: str
    previous_revision: str
    summary: str
    diff: str
    affected_activities: dict[str, dict] = {}
    notes: list[str] = []
    history_error: str | None = None


def revision(config: Config) -> str:
    return hashlib.sha256(dump_config_yaml(config).encode()).hexdigest()[:16]


def _without_codes(config: Config) -> Config:
    """IR codes as a short name: enough to see that one changed, without the code itself."""
    copy = config.model_copy(deep=True)
    for dev in copy.devices.values():
        for mapping in dev.commands.values():
            if action := mapping.get(IR_DRIVER):
                mark = hashlib.sha256(json.dumps(action, sort_keys=True).encode()).hexdigest()[:4]
                mapping[IR_DRIVER] = f"<{codes.label(action)} code {mark}>"
    return copy


def yaml_diff(before: Config, after: Config) -> str:
    before, after = _without_codes(before), _without_codes(after)
    return "".join(difflib.unified_diff(
        dump_config_yaml(before).splitlines(keepends=True),
        dump_config_yaml(after).splitlines(keepends=True),
        fromfile="before", tofile="after"))


def devices_used(activity: Activity) -> set[str]:
    """Every device an activity mentions: targets, roles and steps."""
    used = set(activity.devices) | set(activity.roles.values())
    for steps in (activity.on_start, *activity.buttons.values(),
                  *(entry.steps for entry in activity.screen)):
        used |= {s.device for s in steps if not isinstance(s, DelayStep)}
    return used


def affected_activities(before: Config, after: Config) -> list[str]:
    changed_devices = {d for d in set(before.devices) | set(after.devices)
                       if before.devices.get(d) != after.devices.get(d)}
    return [a for a, act in after.activities.items()
            if before.activities.get(a) != act or devices_used(act) & changed_devices]


def _section(kind: str, before: dict[str, BaseModel], after: dict[str, BaseModel]) -> list[str]:
    parts = []
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if old is None:
            parts.append(f"{kind} '{key}' added")
        elif new is None:
            parts.append(f"{kind} '{key}' removed")
        elif old != new:
            fields = [f for f in type(new).model_fields if getattr(old, f) != getattr(new, f)]
            parts.append(f"{kind} '{key}' changed ({', '.join(fields)})")
    return parts


def summarize(before: Config, after: Config) -> str:
    """One plain line saying what changed, e.g. "activity 'netflix' added"."""
    parts = _section("activity", before.activities, after.activities)
    parts += _section("device", before.devices, after.devices)
    for button in sorted(set(before.global_buttons) | set(after.global_buttons)):
        target = after.global_buttons.get(button)
        if target is None:
            parts.append(f"global button '{button}' removed")
        elif before.global_buttons.get(button) != target:
            parts.append(f"global button '{button}' set to '{target}'")
    parts += _section("remote", before.remotes, after.remotes)
    if before.off_steps != after.off_steps:
        parts.append("off steps changed")
    return "; ".join(parts) or "no change"


def device_uses(config: Config, dev_id: str) -> list[str]:
    """Where a device is mentioned, e.g. "activity 'tv' role volume" or "off_steps"."""
    def in_steps(steps) -> bool:
        return any(not isinstance(s, DelayStep) and s.device == dev_id for s in steps)
    uses = []
    for a, act in config.activities.items():
        where = f"activity '{a}'"
        if dev_id in act.devices:
            uses.append(f"{where} devices")
        uses += [f"{where} role {r}" for r, d in act.roles.items() if d == dev_id]
        if in_steps(act.on_start):
            uses.append(f"{where} on_start")
        uses += [f"{where} button '{b}'" for b, steps in act.buttons.items() if in_steps(steps)]
        uses += [f"{where} screen '{e.label}'" for e in act.screen if in_steps(e.steps)]
    if in_steps(config.off_steps):
        uses.append("off_steps")
    return uses
