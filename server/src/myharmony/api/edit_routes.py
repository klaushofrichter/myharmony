"""Focused configuration changes, history and undo: thin HTTP wrappers around ConfigService."""

from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel

from myharmony.config.edit import WriteResult
from myharmony.config.model import Activity, Config
from myharmony.config.service import Change, ConfigService, EditError
from myharmony.config.store import dump_config_yaml
from myharmony.ids import ID_PATTERN
from myharmony.simulate import check_data

SOURCES = {"api", "web", "import", "mcp"}


def write_params(request: Request) -> dict:
    """If-Match, the caller's source and ?dry_run, as ConfigService.write keywords."""
    source = request.headers.get("x-myharmony-source", "api")
    return {"if_match": request.headers.get("if-match"),
            "source": source if source in SOURCES else "api",
            "dry_run": request.query_params.get("dry_run", "").lower() in ("1", "true", "yes")}


def replace_with(config: Config):
    """A change that swaps the whole setup for `config`."""
    def change(raw: dict) -> None:
        raw.clear()
        raw.update(config.model_dump(mode="json"))
    return change


async def json_body(request: Request) -> Any:
    try:
        return json.loads(await request.body())
    except ValueError:
        raise EditError(422, "the body is not valid JSON", ["the body is not valid JSON"]) from None


def mapping(body: Any) -> dict:
    if not isinstance(body, dict):
        raise EditError(422, "the body must be a JSON object", ["the body must be a JSON object"])
    return body


def check_id(kind: str, item_id: str) -> None:
    if not ID_PATTERN.match(item_id):
        msg = f"invalid id '{item_id}': use lowercase letters, digits and _ only"
        raise EditError(422, msg, [msg])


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
        msgs = [f"unknown field '{k}'" for k in unknown]
        raise EditError(422, "\n".join(msgs), msgs)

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

    def tagged(body: dict) -> JSONResponse:
        rev = service.revision
        return JSONResponse({**body, "revision": rev}, headers={"ETag": rev})

    # ---- activities ----------------------------------------------------------

    @app.get("/api/activities/{act_id}", dependencies=auth)
    async def get_activity(act_id: str):
        cfg = service.config
        if act_id not in cfg.activities:
            raise HTTPException(status_code=404, detail=f"unknown activity '{act_id}'")
        return tagged({"id": act_id,
                       "activity": cfg.activities[act_id].model_dump(mode="json"),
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
            return [f"global button '{b}' removed" for b in gone]
        return await service.write(change, **write_params(request))

    # ---- history -------------------------------------------------------------

    @app.get("/api/history", dependencies=auth)
    async def list_history():
        entries = history.entries() if history else []
        newest = entries[-1].seq if entries else None
        return {"entries": [{**e.model_dump(), "current": e.seq == newest}
                            for e in reversed(entries)]}

    @app.post("/api/history/undo", dependencies=auth)
    async def undo(request: Request) -> WriteResult:
        found = history.undo_target() if history else None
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
            if history is None:
                raise KeyError(seq)
            return history.load(seq)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no saved version {seq}") from None
