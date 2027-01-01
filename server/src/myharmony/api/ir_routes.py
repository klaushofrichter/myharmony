"""Getting IR codes into the setup: learn one from a remote, take some from a code file,
and try one out. Learning and importing never send anything to a device."""

from __future__ import annotations

import re
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from myharmony.api.edit_routes import write_params
from myharmony.config.model import IR_DRIVER
from myharmony.config.service import Change, ConfigService, EditError
from myharmony.engine.executor import RunResult
from myharmony.ir import codes, flipper, pronto
from myharmony.ir.link import IrLink, LinkError

COMMAND = r"^[A-Za-z0-9_+-]{1,40}$"
SECOND_PRESS_S = 60  # how long a first unknown recording waits for its second press
NOISE_TIMES = 6  # shorter than any button's signal
MAX_FILE = 1_000_000


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Learn(_Body):
    command: str = Field(pattern=COMMAND)
    timeout_ms: int = Field(default=15000, ge=1000, le=20000)
    replace: bool = False


class CodeFile(_Body):
    """Either a Flipper file, or commands with Pronto timings as in the public archive."""
    file: str | None = Field(default=None, max_length=MAX_FILE)
    commands: list[dict[str, Any]] | None = None
    mapping: dict[str, str] | None = None  # our command -> name in the source
    replace: bool = False


class TryCommand(_Body):
    command: str


def _store(dev_id: str, new: dict[str, dict]) -> Change:
    def change(raw: dict) -> None:
        dev = raw["devices"].get(dev_id)
        if dev is None:  # deleted while someone was looking for the button
            raise EditError(404, f"unknown device '{dev_id}'")
        for command, action in new.items():
            dev["commands"].setdefault(command, {})[IR_DRIVER] = action
        if IR_DRIVER not in dev["drivers"]:
            dev["drivers"].append(IR_DRIVER)
    return change


def add_ir_routes(app: FastAPI, service: ConfigService, link: IrLink | None, auth: list) -> None:
    first_press: dict[tuple[str, str], tuple[float, dict]] = {}
    learning = False

    def ir_codes(dev_id: str) -> dict[str, dict]:
        """Codes this device already has; 404 if there is no such device."""
        dev = service.config.devices.get(dev_id)
        if dev is None:
            raise HTTPException(status_code=404, detail=f"unknown device '{dev_id}'")
        return {c: m[IR_DRIVER] for c, m in dev.commands.items() if m.get(IR_DRIVER)}

    def refuse_existing(dev_id: str, commands: list[str], have: dict) -> None:
        if taken := [c for c in commands if c in have]:
            names = ", ".join(f"{dev_id}.{c}" for c in taken)
            raise EditError(409, f"already has a code: {names}. Use replace to overwrite it")

    async def record(timeout_ms: int) -> dict | None:
        """One button press from the IR device, or None if nobody pressed."""
        nonlocal learning
        if link is None:
            raise EditError(409, "no IR device is configured")
        if learning:
            raise EditError(409, "already learning another command")
        learning = True
        try:
            return await link.request("ir.learn", timeout_ms=timeout_ms,
                                      answer_s=timeout_ms / 1000 + 3)
        except LinkError as e:
            if e.code == "timeout":
                return None
            raise EditError(409, f"cannot learn: {e}") from e
        finally:
            learning = False

    def confirmed(key: tuple[str, str], action: dict) -> str | None:
        """Unknown formats count only when two presses agree; why not yet, or None."""
        now = time.monotonic()
        then, first = first_press.pop(key, (0.0, None))
        fresh = first is not None and now - then <= SECOND_PRESS_S
        if fresh and codes.same_raw(first, action):
            return None
        first_press[key] = (now, action)
        return "the two presses differed" if fresh else "unknown kind of code: press once more"

    @app.post("/api/devices/{dev_id}/learn", dependencies=auth)
    async def learn(dev_id: str, body: Learn, request: Request) -> dict:
        have = ir_codes(dev_id)
        if not body.replace:
            refuse_existing(dev_id, [body.command], have)
        params = write_params(request)
        if params["if_match"] not in (None, service.revision):  # before anyone has to press
            raise EditError(409, f"the setup changed meanwhile (now revision {service.revision})")
        heard = await record(body.timeout_ms)
        if heard is None:
            return {"status": "timeout"}
        frames, gaps = heard["frames"], heard["gaps"]
        if not frames or len(frames[0]) < NOISE_TIMES:
            return {"status": "again", "reason": "only noise was received"}
        action = codes.decode(frames, gaps)
        if action is None:
            action = codes.raw_action(frames, gaps)
            if codes.problem(action):
                return {"status": "again", "reason": "the signal was incomplete or too long"}
            if reason := confirmed((dev_id, body.command), action):
                return {"status": "again", "reason": reason}

        def same(other: dict) -> bool:
            if action["protocol"] == other["protocol"] == "raw":
                return codes.same_raw(other, action)
            return other == action
        result = await service.write(_store(dev_id, {body.command: action}), **params)
        return {"status": "learned", "format": codes.label(action),
                "same_as": [c for c, other in have.items() if c != body.command and same(other)],
                **result.model_dump()}

    @app.post("/api/devices/{dev_id}/codes", dependencies=auth)
    async def import_codes(dev_id: str, body: CodeFile, request: Request) -> dict:
        have = ir_codes(dev_id)
        try:
            if (body.file is None) == (body.commands is None):
                raise ValueError("give either a code file or commands")
            usable, unusable = (pronto.actions(body.commands) if body.file is None
                                else flipper.parse(body.file))
        except ValueError as e:
            raise EditError(422, str(e), [str(e)]) from e
        if body.mapping is None:
            return {"names": list(usable), "unusable": unusable}
        problems = [f"'{name}': {unusable.get(name, 'not among the codes')}"
                    for name in body.mapping.values() if name not in usable]
        problems += [f"'{c}' is not a valid command name" for c in body.mapping
                     if not re.fullmatch(COMMAND, c)]
        if not body.mapping:
            problems = ["the mapping is empty"]
        if problems:
            raise EditError(422, "\n".join(problems), problems)
        if not body.replace:
            refuse_existing(dev_id, list(body.mapping), have)
        new = {command: usable[name] for command, name in body.mapping.items()}
        result = await service.write(_store(dev_id, new), **write_params(request))
        return {"stored": list(new), **result.model_dump()}

    @app.post("/api/devices/{dev_id}/test", dependencies=auth)
    async def try_command(dev_id: str, body: TryCommand) -> RunResult:
        ir_codes(dev_id)
        if body.command not in service.config.devices[dev_id].commands:
            raise HTTPException(status_code=404,
                                detail=f"unknown command '{dev_id}.{body.command}'")
        return await service.executor.send_command(dev_id, body.command)
