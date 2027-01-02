"""Which steps a button press means in the current activity."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from myharmony.buttons import REPEATING_BUTTONS, ROLE_BUTTONS
from myharmony.config.model import Activity, CommandStep, Config, Step


def resolve_button(config: Config, activity: str | None,
                   button: str) -> list[Step] | str | None:
    """Global button -> activity id or OFF; else activity override; else role default; else None."""
    if button in config.global_buttons:
        return config.global_buttons[button]
    act = config.activities.get(activity) if activity is not None else None
    if act is None:
        return None
    if button in act.buttons:
        return list(act.buttons[button])
    found = _role_default(config, act, button)
    return found[1] if found else None


def _role_default(config: Config, act: Activity, button: str) -> tuple[str, list[Step]] | None:
    for role, buttons in ROLE_BUTTONS.items():
        if button in buttons and role in act.roles:
            dev_id = act.roles[role]
            if button in config.devices[dev_id].commands:
                return role, [CommandStep(device=dev_id, command=button)]
    return None


class Origin(BaseModel):
    """What a button does in an activity, and why; `default` is what it would do without an
    entry of its own."""
    source: Literal["own", "role", "global", "none"]
    role: str | None = None
    steps: list[Step] = []
    target: str | None = None  # of a global button: an activity id or OFF
    default: list[Step] = []


def button_origin(config: Config, activity: str, button: str) -> Origin:
    act = config.activities[activity]
    role, default = _role_default(config, act, button) or (None, [])
    if button in config.global_buttons:
        return Origin(source="global", target=config.global_buttons[button], default=default)
    if button in act.buttons:
        return Origin(source="own", steps=act.buttons[button], default=default)
    return Origin(source="role" if role else "none", role=role, steps=default, default=default)


def repeats_while_held(button: str, steps: list[Step]) -> bool:
    """A held button repeats only when it means one plain command on a repeating button."""
    return (button in REPEATING_BUTTONS and len(steps) == 1
            and isinstance(steps[0], CommandStep) and steps[0].repeat == 1
            and steps[0].hold_ms is None)
