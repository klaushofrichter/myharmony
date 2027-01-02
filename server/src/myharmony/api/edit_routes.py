"""Focused configuration changes, history and undo: thin HTTP wrappers around ConfigService."""

from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel

from myharmony.buttons import BUTTONS, ROLE_BUTTONS
from myharmony.config.edit import WriteResult, device_uses, devices_used
from myharmony.config.model import Activity, Config, Device, ir_codes, missing_codes
from myharmony.config.service import Change, ConfigService, EditError, invalid
from myharmony.config.store import dump_config_yaml
from myharmony.drivers.denon_avr import DenonAvrDriver, action_for
from myharmony.ids import ID_PATTERN
from myharmony.simulate import check_data

SOURCES = {"api", "web", "import", "mcp"}


def write_params(request: Request) -> dict:
    """If-Match, the caller's source and ?dry_run, as ConfigService.write keywords."""
    source = request.headers.get("x-myharmony-source", "api")
    if_match = request.headers.get("if-match")
    if if_match is not None:  # accept "rev" and W/"rev" as proxies may rewrite it
        if_match = if_match.removeprefix("W/").strip('"')
    return {"if_match": if_match,
            "source": source if source in SOURCES else "api",
            "dry_run": request.query_params.get("dry_run", "").lower() in ("1", "true", "yes")}


def replace_with(config: Config):
    """A change that swaps the whole setup for `config`."""
    def change(raw: dict) -> None:
        raw.clear()
        raw.update(config.model_dump(mode="json"))
    return change


def tagged(service: ConfigService, body: dict) -> JSONResponse:
    """An answer about the setup, with the revision that a later write names in If-Match."""
    rev = service.revision
    return JSONResponse({**body, "revision": rev}, headers={"ETag": rev})


async def json_body(request: Request) -> Any:
    try:
        return json.loads(await request.body())
    except ValueError:
        raise invalid("the body is not valid JSON") from None


def mapping(body: Any) -> dict:
    if not isinstance(body, dict):
        raise invalid("the body must be a JSON object")
    return body


def check_id(kind: str, item_id: str) -> None:
    if not ID_PATTERN.match(item_id):
        raise invalid(f"invalid id '{item_id}': use lowercase letters, digits and _ only")


def put_item(section: str, kind: str, item_id: str, body: dict, create_only: bool) -> Change:
    """Create or replace one entry of `section` (activities, devices)."""
    def change(raw: dict) -> None:
        items = raw.setdefault(section, {})
        if create_only and item_id in items:
            raise EditError(409, f"{kind} '{item_id}' already exists")
        items[item_id] = body
    return change


def patch_item(section: str, kind: str, model: type[BaseModel], item_id: str, body: dict,
               merge: frozenset[str] = frozenset()) -> Change:
    """Replace the given top-level fields of one entry; fields in `merge` are merged by key
    instead, and a key set to null is removed."""
    unknown = [k for k in body if k not in model.model_fields]
    if unknown:
        raise invalid(*(f"unknown field '{k}'" for k in unknown))

    def change(raw: dict) -> None:
        item = raw.get(section, {}).get(item_id)
        if item is None:
            raise EditError(404, f"unknown {kind} '{item_id}'")
        for field, value in body.items():
            if field in merge and isinstance(value, dict) and isinstance(item.get(field), dict):
                merged = {**item[field], **value}
                item[field] = {k: v for k, v in merged.items() if v is not None}
            else:
                item[field] = value
    return change


def add_edit_routes(app: FastAPI, service: ConfigService, auth: list) -> None:
    history = service.history

    # ---- activities ----------------------------------------------------------

    @app.get("/api/activities/{act_id}", dependencies=auth)
    async def get_activity(act_id: str):
        cfg = service.config
        if act_id not in cfg.activities:
            raise HTTPException(status_code=404, detail=f"unknown activity '{act_id}'")
        return tagged(service, {
            "id": act_id, "activity": cfg.activities[act_id].model_dump(mode="json"),
            "check": check_data(cfg, only=act_id)["activities"][0]})

    @app.put("/api/activities/{act_id}", dependencies=auth)
    async def put_activity(act_id: str, request: Request) -> WriteResult:
        check_id("activity", act_id)
        body = mapping(await json_body(request))
        create_only = request.headers.get("if-none-match") == "*"
        return await service.write(put_item("activities", "activity", act_id, body, create_only),
                                   **write_params(request))

    @app.patch("/api/activities/{act_id}", dependencies=auth)
    async def patch_activity(act_id: str, request: Request) -> WriteResult:
        body = mapping(await json_body(request))
        return await service.write(patch_item("activities", "activity", Activity, act_id, body),
                                   **write_params(request))

    @app.delete("/api/activities/{act_id}", dependencies=auth)
    async def delete_activity(act_id: str, request: Request) -> WriteResult:
        def change(raw: dict) -> list[str]:
            if act_id not in raw.get("activities", {}):
                raise EditError(404, f"unknown activity '{act_id}'")
            del raw["activities"][act_id]
            buttons = raw.get("global_buttons", {})
            gone = [b for b, target in buttons.items() if target == act_id]
            for b in gone:
                del buttons[b]
            notes = [f"global button '{b}' removed" for b in gone]
            for remote_id, remote in raw.get("remotes", {}).items():
                if act_id in (remote.get("activities") or []):
                    remote["activities"].remove(act_id)
                    notes.append(f"removed from remote '{remote_id}'")
            return notes
        return await service.write(change, **write_params(request))

    # ---- devices -------------------------------------------------------------

    def describe(cfg: Config, dev_id: str) -> dict:
        dev = cfg.devices[dev_id]
        return {"id": dev_id, "name": dev.name, "drivers": dev.drivers,
                "inputs": list(dev.inputs), "commands": list(dev.commands),
                "missing_codes": missing_codes(dev), "ir_commands": list(ir_codes(dev)),
                "power": dev.power.model_dump(),
                "used_by": [a for a, act in cfg.activities.items() if dev_id in devices_used(act)]}

    @app.get("/api/devices", dependencies=auth)
    async def list_devices():
        cfg = service.config
        return tagged(service, {"devices": [describe(cfg, d) for d in cfg.devices]})

    @app.get("/api/devices/{dev_id}", dependencies=auth)
    async def get_device(dev_id: str):
        cfg = service.config
        if dev_id not in cfg.devices:
            raise HTTPException(status_code=404, detail=f"unknown device '{dev_id}'")
        return tagged(service, {
            **describe(cfg, dev_id),
            "command_mappings": cfg.devices[dev_id].model_dump(mode="json")["commands"]})

    @app.put("/api/devices/{dev_id}", dependencies=auth)
    async def put_device(dev_id: str, request: Request) -> WriteResult:
        check_id("device", dev_id)
        body = mapping(await json_body(request))
        create_only = request.headers.get("if-none-match") == "*"
        return await service.write(put_item("devices", "device", dev_id, body, create_only),
                                   **write_params(request))

    @app.patch("/api/devices/{dev_id}", dependencies=auth)
    async def patch_device(dev_id: str, request: Request) -> WriteResult:
        body = mapping(await json_body(request))
        return await service.write(
            patch_item("devices", "device", Device, dev_id, body, merge=frozenset({"commands"})),
            **write_params(request))

    @app.delete("/api/devices/{dev_id}", dependencies=auth)
    async def delete_device(dev_id: str, request: Request) -> WriteResult:
        def change(raw: dict) -> None:
            if dev_id not in raw.get("devices", {}):
                raise EditError(404, f"unknown device '{dev_id}'")
            uses = [f"device '{dev_id}' is used by {u}" for u in device_uses(service.config, dev_id)]
            if uses:
                raise invalid(*uses)
            del raw["devices"][dev_id]
        return await service.write(change, **write_params(request))

    @app.post("/api/devices/{dev_id}/denon", dependencies=auth)
    async def control_over_network(dev_id: str, request: Request) -> WriteResult:
        """A receiver's commands also go over the network, and there first."""
        def change(raw: dict) -> list[str]:
            dev = raw["devices"].get(dev_id)
            if dev is None:
                raise EditError(404, f"unknown device '{dev_id}'")
            name = DenonAvrDriver.name
            for other, its in raw["devices"].items():
                if other != dev_id and name in its["drivers"]:
                    raise EditError(409, f"'{other}' is already the receiver on the network")
            actions = {c: a for c in dev["commands"] if (a := action_for(c))}
            if not actions:
                raise invalid(f"'{dev_id}' has no command that a Denon receiver knows")
            for command, action in actions.items():
                dev["commands"][command].setdefault(name, action)
            if name not in dev["drivers"]:
                dev["drivers"].insert(0, name)
            others = sorted(set(dev["commands"]) - set(actions))
            return [f"not over the network: {', '.join(others)}"] if others else []
        return await service.write(change, **write_params(request))

    # ---- global buttons, off steps, button names --------------------------------

    @app.get("/api/global-buttons", dependencies=auth)
    async def list_global_buttons():
        return tagged(service, {"global_buttons": dict(service.config.global_buttons)})

    @app.put("/api/global-buttons/{button}", dependencies=auth)
    async def put_global_button(button: str, request: Request) -> WriteResult:
        body = mapping(await json_body(request))
        target = body.get("target")
        if set(body) != {"target"} or not isinstance(target, str):
            raise invalid('the body must be {"target": "<activity id or off>"}')

        def change(raw: dict) -> None:
            raw.setdefault("global_buttons", {})[button] = target
        return await service.write(change, **write_params(request))

    @app.delete("/api/global-buttons/{button}", dependencies=auth)
    async def delete_global_button(button: str, request: Request) -> WriteResult:
        def change(raw: dict) -> None:
            if button not in raw.get("global_buttons", {}):
                raise EditError(404, f"global button '{button}' is not set")
            del raw["global_buttons"][button]
        return await service.write(change, **write_params(request))

    @app.put("/api/off-steps", dependencies=auth)
    async def put_off_steps(request: Request) -> WriteResult:
        steps = await json_body(request)
        if not isinstance(steps, list):
            raise invalid("the body must be a list of steps")

        def change(raw: dict) -> None:
            raw["off_steps"] = steps
        return await service.write(change, **write_params(request))

    @app.get("/api/buttons", dependencies=auth)
    async def button_names():
        return {"buttons": list(BUTTONS), "roles": {r: list(b) for r, b in ROLE_BUTTONS.items()}}

    # ---- history -------------------------------------------------------------

    @app.get("/api/history", dependencies=auth)
    async def list_history():
        entries = history.entries()
        newest = entries[-1].seq if entries else None
        return {"entries": [{**e.model_dump(), "current": e.seq == newest}
                            for e in reversed(entries)]}

    @app.post("/api/history/undo", dependencies=auth)
    async def undo(request: Request) -> WriteResult:
        found = history.undo_target()
        if found is None:
            raise EditError(409, "nothing to undo")
        target, previous = found
        params = write_params(request) | {"source": "restore"}
        return await service.write(replace_with(history.load(previous.seq)),
                                   summary=f"undid: {target.summary}", undoes=target.seq,
                                   force_record=True, **params)

    @app.get("/api/history/{seq}", dependencies=auth, response_class=PlainTextResponse)
    async def history_version(seq: int):
        return PlainTextResponse(dump_config_yaml(_load(seq)), media_type="text/yaml")

    @app.post("/api/history/{seq}/restore", dependencies=auth)
    async def restore(seq: int, request: Request) -> WriteResult:
        config = _load(seq)
        when = next(e.time for e in history.entries() if e.seq == seq)
        params = write_params(request) | {"source": "restore"}
        return await service.write(replace_with(config),
                                   summary=f"restored version from {when}", **params)

    def _load(seq: int) -> Config:
        try:
            return history.load(seq)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no saved version {seq}") from None
