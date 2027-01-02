"""What a loader puts on a remote: the setup as far as the remote can do it by itself.

The remote only has infrared. What it cannot do is left out and listed with the reason;
nothing is shortened in silence. Only here do infrared codes leave the server."""

from __future__ import annotations

import json
from dataclasses import asdict
from hashlib import sha256
from typing import Any

from myharmony.config.model import (
    IR_DRIVER,
    Activity,
    CommandStep,
    Config,
    DelayStep,
    Device,
    Step,
    ir_codes,
)
from myharmony.engine.router import button_origin
from myharmony.engine.state import Loaded
from myharmony.ir import codes
from myharmony.remotes import Remote, activities_of


def _hash(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


class _Export:
    def __init__(self, config: Config):
        self.config = config
        self.sendable = {d: ir_codes(dev) for d, dev in config.devices.items()}
        self.used: dict[str, set[str]] = {}  # device id -> its commands on the remote
        self.inputs: dict[str, dict[str, str]] = {}
        self.powered: set[str] = set()
        self.left_out: list[dict[str, str]] = []

    def leave_out(self, where: str, reason: str) -> None:
        item = {"where": where, "reason": reason}
        if item not in self.left_out:
            self.left_out.append(item)

    def _why_not(self, device: str, command: str) -> str | None:
        if command in self.sendable[device]:
            return None
        dev = self.config.devices[device]
        what = f"{dev.name} – {command}"
        return f"{what} has no infrared code yet" if IR_DRIVER in dev.commands[command] \
            else f"{what} is not sent by infrared"

    def _step_problem(self, step: Step) -> str | None:
        if isinstance(step, CommandStep):
            if step.hold_ms is not None:
                return "the remote cannot hold a button by itself"
            return self._why_not(step.device, step.command)
        return None if isinstance(step, DelayStep) else "the remote cannot wait for a device's state"

    def _take(self, steps: list[Step]) -> list[dict]:
        for step in steps:
            if isinstance(step, CommandStep):
                self.used.setdefault(step.device, set()).add(step.command)
        return [s.model_dump(exclude={"hold_ms"}) for s in steps]  # never a held one

    def _whole(self, where: str, steps: list[Step]) -> list[dict]:
        """All of the steps, or none of them."""
        problems = [p for s in steps if (p := self._step_problem(s))]
        if problems:
            self.leave_out(where, problems[0])
            return []
        return self._take(steps)

    def _command(self, where: str, device: str, command: str | None) -> str | None:
        """A power or input command, or None if there is none that the remote can send."""
        if command is None:
            return None
        if problem := self._why_not(device, command):
            self.leave_out(where, problem)
            return None
        self.used.setdefault(device, set()).add(command)
        return command

    def activity(self, act_id: str, act: Activity, remote: Remote) -> dict:
        devices = {}
        for dev_id, target in act.devices.items():
            if target.power != "on":
                continue  # as if it were not in the activity
            dev = self.config.devices[dev_id]
            self.powered.add(dev_id)
            self.used.setdefault(dev_id, set())
            inp = target.input
            if inp is not None:
                sent = self._command(f"{act.name}: {dev.name} input '{inp}'", dev_id, dev.inputs[inp])
                if sent is None:
                    inp = None
                else:
                    self.inputs.setdefault(dev_id, {})[inp] = sent
            devices[dev_id] = {"input": inp}

        start = []
        for step in act.on_start:
            if problem := self._step_problem(step):
                self.leave_out(f"{act.name}: at the start", problem)
            else:
                start.append(step)

        buttons = {}
        for key in remote.buttons:
            steps = button_origin(self.config, act_id, key.function).steps  # [] if global
            if taken := self._whole(f"{act.name}: {key.label}", steps):
                buttons[key.key] = taken
        screen = []
        for entry in act.screen if remote.screen else []:
            if taken := self._whole(f"{act.name}: screen entry '{entry.label}'", entry.steps):
                screen.append({"label": entry.label, "steps": taken})
        return {"id": act_id, "label": act.short_name or act.name, "devices": devices,
                "on_start": self._take(start), "buttons": buttons, "screen": screen}

    def device(self, dev_id: str, dev: Device) -> dict:
        power: dict[str, Any] = {}
        if dev_id in self.powered:
            for field, doing in (("on", "turning on"), ("off", "turning off"),
                                 ("toggle", "turning on and off")):
                power[field] = self._command(f"{dev.name}: {doing}", dev_id,
                                             getattr(dev.power, field))
            power |= {"warmup_ms": dev.power.warmup_ms, "always_on": dev.power.always_on}
        commands = {}
        for name in sorted(self.used[dev_id]):
            action = self.sendable[dev_id][name]
            commands[name] = {"action": action, **asdict(codes.encode(action))}
        return {"id": dev_id, "name": dev.name, "power": power,
                "inputs": self.inputs.get(dev_id, {}), "commands": commands}


def export(config: Config, remote: Remote) -> dict:
    made = _Export(config)
    activities = [made.activity(a, config.activities[a], remote)
                  for a in activities_of(config, remote.id)]
    devices = [made.device(d, dev) for d, dev in config.devices.items() if d in made.used]
    devices = [d for d in devices if d["commands"]]  # such as a PS5, which has no infrared
    there = {d["id"] for d in devices}
    for act in activities:
        act["devices"] = {d: t for d, t in act["devices"].items() if d in there}
    for button in config.global_buttons:
        made.leave_out(f"Every activity: {button}",
                        "the remote starts activities and turns off with its own keys")
    if config.off_steps:
        made.leave_out("After turning off", "the remote has no steps of its own for that")

    parts = {f"activity:{a['id']}": _hash(a) for a in activities} \
        | {f"device:{d['id']}": _hash(d) for d in devices} \
        | {"order": _hash([a["id"] for a in activities])}
    names = {f"activity:{a['id']}": a["label"] for a in activities} \
        | {f"device:{d['id']}": d["name"] for d in devices}
    profile = remote.loader.profile if remote.loader else None
    return {"schema": 1, "remote": remote.id, "profile": profile,
            "fingerprint": _hash([profile, parts]), "parts": parts, "names": names,
            "activities": activities, "devices": devices, "left_out": made.left_out}


def load_status(loaded: Loaded | None, now: dict) -> dict:
    """Is what was loaded still what the setup says? `differs` names what is not."""
    if loaded is None:
        return {"status": "never", "at": None, "differs": []}
    if loaded.fingerprint is None:
        return {"status": "unknown", "at": loaded.at, "differs": []}
    if loaded.fingerprint == now["fingerprint"]:
        return {"status": "current", "at": loaded.at, "differs": []}
    names = {**loaded.names, **now["names"]}
    changed = [p for p in {**now["parts"], **loaded.parts}
               if now["parts"].get(p) != loaded.parts.get(p)]
    differs = [names.get(p, p) for p in changed if p != "order"]
    if changed == ["order"]:
        differs = ["the order of the activities"]
    return {"status": "changed", "at": loaded.at, "differs": list(dict.fromkeys(differs))}
