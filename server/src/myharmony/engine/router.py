"""Which steps a button press means in the current activity."""

from __future__ import annotations

from myharmony.buttons import ROLE_BUTTONS
from myharmony.config.model import CommandStep, Config, Step


def resolve_button(config: Config, activity: str | None,
                   button: str) -> list[Step] | str | None:
    """Global button -> activity id or "off"; else activity override; else role default; else None."""
    if button in config.global_buttons:
        return config.global_buttons[button]
    act = config.activities.get(activity) if activity is not None else None
    if act is None:
        return None
    if button in act.buttons:
        return list(act.buttons[button])
    for role, buttons in ROLE_BUTTONS.items():
        if button in buttons and role in act.roles:
            dev_id = act.roles[role]
            if button in config.devices[dev_id].commands:
                return [CommandStep(device=dev_id, command=button)]
    return None
