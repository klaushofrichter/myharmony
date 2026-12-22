"""What a configuration change does: revision, diff, affected activities, write result."""

from __future__ import annotations

import difflib
import hashlib

from pydantic import BaseModel

from myharmony.config.model import Activity, Config, DelayStep
from myharmony.config.store import dump_config_yaml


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


def yaml_diff(before: Config, after: Config) -> str:
    return "".join(difflib.unified_diff(
        dump_config_yaml(before).splitlines(keepends=True),
        dump_config_yaml(after).splitlines(keepends=True),
        fromfile="before", tofile="after"))


def devices_used(activity: Activity) -> set[str]:
    """Every device an activity mentions: targets, roles and steps."""
    used = set(activity.devices) | set(activity.roles.values())
    for steps in (activity.on_start, *activity.buttons.values()):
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
    if before.off_steps != after.off_steps:
        parts.append("off steps changed")
    return "; ".join(parts) or "no change"
