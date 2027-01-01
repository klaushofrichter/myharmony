"""Configuration model: devices, activities, steps; with cross-reference checks."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag, model_validator

from myharmony.buttons import BUTTONS, ROLE_BUTTONS
from myharmony.ir import codes

IR_DRIVER = "esp_ir"
MAX_WAIT_MS = 60_000  # nothing else can be sent during a step, not even "off"
MAX_REPEAT = 50


class ConfigError(ValueError):
    """Configuration is invalid; message lists every problem, one per line."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CommandStep(_Model):
    kind: Literal["command"] = "command"
    device: str
    command: str
    repeat: int = Field(default=1, ge=1, le=MAX_REPEAT)


class DelayStep(_Model):
    kind: Literal["delay"] = "delay"
    delay_ms: int = Field(ge=0, le=MAX_WAIT_MS)


class WaitForStep(_Model):
    kind: Literal["wait_for"] = "wait_for"
    device: str
    state: str
    equals: str
    timeout_ms: int = Field(default=5000, ge=0, le=MAX_WAIT_MS)
    on_timeout: Literal["abort", "continue"] = "abort"


def _step_kind(value: Any) -> str:
    """Steps may omit `kind` in YAML; infer it from the fields present."""
    if isinstance(value, BaseModel):
        return value.kind  # type: ignore[attr-defined]
    if isinstance(value, dict):
        if "kind" in value:
            return value["kind"]
        if "delay_ms" in value:
            return "delay"
        if "state" in value or "equals" in value:
            return "wait_for"
    return "command"


Step = Annotated[
    Annotated[CommandStep, Tag("command")]
    | Annotated[DelayStep, Tag("delay")]
    | Annotated[WaitForStep, Tag("wait_for")],
    Discriminator(_step_kind),
]


class PowerSpec(_Model):
    on: str | None = None
    off: str | None = None
    toggle: str | None = None
    warmup_ms: int = Field(default=0, ge=0, le=MAX_WAIT_MS)
    always_on: bool = False


class Device(_Model):
    name: str
    drivers: list[str]
    power: PowerSpec = PowerSpec()
    inputs: dict[str, str] = {}
    commands: dict[str, dict[str, Any]] = {}


def _by_infrared(dev: Device) -> dict[str, dict[str, Any]]:
    """Commands that go out as IR, with their codes ({} = none yet)."""
    def preferred(mapping: dict[str, Any]) -> str | None:
        return next((d for d in dev.drivers if d in mapping), None)
    return {cmd: mapping[IR_DRIVER] for cmd, mapping in dev.commands.items()
            if preferred(mapping) == IR_DRIVER}


def missing_codes(dev: Device) -> list[str]:
    """Commands that would go out as IR but have no code yet."""
    return [cmd for cmd, code in _by_infrared(dev).items() if not code]


def ir_codes(dev: Device) -> dict[str, dict[str, Any]]:
    """Commands that go out as IR and have a code: what a remote with only IR can send."""
    return {cmd: code for cmd, code in _by_infrared(dev).items() if code}


class DeviceTarget(_Model):
    power: Literal["on", "off"] = "on"
    input: str | None = None


Label = Annotated[str, Field(min_length=1, max_length=40)]


class ScreenEntry(_Model):
    """One line on a remote's screen while the activity runs."""
    label: Label
    steps: list[Step]


class RemoteSetup(_Model):
    activities: list[str] | None = None  # in the remote's order; None = all


class Activity(_Model):
    name: str
    short_name: Label | None = None  # for small screens
    devices: dict[str, DeviceTarget]
    roles: dict[str, str] = {}
    on_start: list[Step] = []
    buttons: dict[str, list[Step]] = {}
    screen: list[ScreenEntry] = []


OFF = "off"  # activity id / global-button target meaning "everything off"


class Config(_Model):
    version: Literal[1] = 1
    devices: dict[str, Device]
    activities: dict[str, Activity] = {}
    global_buttons: dict[str, str] = {}
    off_steps: list[Step] = []
    remotes: dict[str, RemoteSetup] = {}

    @model_validator(mode="after")
    def _check_references(self) -> Config:
        problems = self.problems()
        if problems:
            raise ConfigError("\n".join(problems))
        return self

    def problems(self) -> list[str]:
        p: list[str] = []
        for dev_id, dev in self.devices.items():
            if not dev.drivers:
                p.append(f"device '{dev_id}': no drivers")
            for cmd, mapping in dev.commands.items():
                if dev.drivers and not any(d in mapping for d in dev.drivers):
                    p.append(f"device '{dev_id}' command '{cmd}': no action for its drivers "
                             f"{dev.drivers}")
                action = mapping.get(IR_DRIVER)
                if action and (bad := codes.problem(action)
                               if isinstance(action, dict) else "a code must be a mapping"):
                    p.append(f"device '{dev_id}' command '{cmd}': {bad}")
            for field in ("on", "off", "toggle"):
                cmd = getattr(dev.power, field)
                if cmd is not None and cmd not in dev.commands:
                    p.append(f"device '{dev_id}' power.{field}: unknown command '{dev_id}.{cmd}'")
            for name, cmd in dev.inputs.items():
                if cmd not in dev.commands:
                    p.append(f"device '{dev_id}' input '{name}': unknown command '{dev_id}.{cmd}'")
        for act_id, act in self.activities.items():
            where = f"activity '{act_id}'"
            if act_id == OFF:
                p.append(f"{where}: the id '{OFF}' is reserved for turning everything off")
            for dev_id, target in act.devices.items():
                dev = self.devices.get(dev_id)
                if dev is None:
                    p.append(f"{where}: unknown device '{dev_id}'")
                elif target.input is not None and target.input not in dev.inputs:
                    p.append(f"{where} device '{dev_id}': unknown input '{target.input}'")
            for role, dev_id in act.roles.items():
                if role not in ROLE_BUTTONS:
                    p.append(f"{where}: unknown role '{role}'")
                if dev_id not in self.devices:
                    p.append(f"{where} role '{role}': unknown device '{dev_id}'")
            p += self._step_problems(f"{where} on_start", act.on_start)
            for button, steps in act.buttons.items():
                if button not in BUTTONS:
                    p.append(f"{where}: unknown button '{button}'")
                p += self._step_problems(f"{where} button '{button}'", steps)
            for entry in act.screen:
                p += self._step_problems(f"{where} screen '{entry.label}'", entry.steps)
        for button, target in self.global_buttons.items():
            if button not in BUTTONS:
                p.append(f"global_buttons: unknown button '{button}'")
            if target != OFF and target not in self.activities:
                p.append(f"global_buttons '{button}': unknown activity '{target}'")
        p += self._step_problems("off_steps", self.off_steps)
        for remote_id, remote in self.remotes.items():
            listed = remote.activities or []
            for act_id in dict.fromkeys(listed):
                if act_id not in self.activities:
                    p.append(f"remote '{remote_id}': unknown activity '{act_id}'")
                elif listed.count(act_id) > 1:
                    p.append(f"remote '{remote_id}': activity '{act_id}' is listed twice")
        return p

    def _step_problems(self, where: str, steps: list) -> list[str]:
        p: list[str] = []
        for step in steps:
            if isinstance(step, DelayStep):
                continue
            dev = self.devices.get(step.device)
            if dev is None:
                p.append(f"{where}: unknown device '{step.device}'")
            elif isinstance(step, CommandStep) and step.command not in dev.commands:
                p.append(f"{where}: unknown command '{step.device}.{step.command}'")
        return p
