"""Remotes on screen: their descriptions and drawings, their activities, and what buttons do."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from myharmony import remotes
from myharmony.api.edit_routes import json_body, mapping, patch_item, write_params
from myharmony.buttons import BUTTONS
from myharmony.config.edit import WriteResult
from myharmony.config.model import RemoteSetup
from myharmony.config.service import ConfigService, EditError
from myharmony.engine.executor import Executor, RunResult, ScreenChanged
from myharmony.engine.router import button_origin
from myharmony.simulate import button_actions

# The drawing is only ever shown inside our page; opened by itself it may do nothing else.
DRAWING_HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
                   "Cache-Control": "no-cache"}


class ScreenTap(BaseModel):
    activity: str
    label: str


def add_remote_routes(app: FastAPI, service: ConfigService, executor: Executor,
                      auth: list) -> None:
    def known(remote_id: str) -> remotes.Remote:
        found = remotes.load_all().get(remote_id)
        if found is None:
            raise HTTPException(status_code=404, detail=f"unknown remote '{remote_id}'")
        return found

    @app.get("/api/remotes", dependencies=auth)
    async def list_remotes():
        cfg = service.config
        return JSONResponse(
            {"remotes": [{**r.model_dump(by_alias=True),
                          "activities": remotes.activities_of(cfg, r.id), "load": None}
                         for r in remotes.load_all().values()],
             "revision": service.revision}, headers={"ETag": service.revision})

    @app.get("/api/remotes/{remote_id}/drawing", dependencies=auth)
    async def drawing(remote_id: str):
        return Response(remotes.drawing(known(remote_id).id), media_type="image/svg+xml",
                        headers=DRAWING_HEADERS)

    @app.patch("/api/remotes/{remote_id}", dependencies=auth)
    async def patch_remote(remote_id: str, request: Request) -> WriteResult:
        known(remote_id)
        body = mapping(await json_body(request))
        if set(body) != {"activities"}:
            msg = 'the body must be {"activities": [activity ids] or null}'
            raise EditError(422, msg, [msg])
        patch = patch_item("remotes", "remote", RemoteSetup, remote_id, body)

        def change(raw: dict) -> None:
            raw.setdefault("remotes", {}).setdefault(remote_id, {})
            patch(raw)
        return await service.write(change, **write_params(request))

    @app.get("/api/activities/{act_id}/buttons", dependencies=auth)
    async def activity_buttons(act_id: str):
        cfg = service.config
        if act_id not in cfg.activities:
            raise HTTPException(status_code=404, detail=f"unknown activity '{act_id}'")
        does = button_actions(cfg, act_id)
        return JSONResponse(
            {"buttons": {b: {**button_origin(cfg, act_id, b).model_dump(mode="json"),
                             "does": does[b][0] if does[b] else None} for b in BUTTONS},
             "revision": service.revision}, headers={"ETag": service.revision})

    @app.post("/api/screen/{index}", dependencies=auth)
    async def press_screen(index: int, body: ScreenTap) -> RunResult:
        try:
            return await executor.press_screen(body.activity, index, body.label)
        except ScreenChanged:
            raise HTTPException(status_code=409, detail="the screen has changed; nothing was "
                                                        "sent") from None
