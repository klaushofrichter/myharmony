"""Focused configuration changes, history and undo: thin HTTP wrappers around ConfigService."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

from myharmony.config.edit import WriteResult
from myharmony.config.model import Config
from myharmony.config.service import ConfigService, EditError
from myharmony.config.store import dump_config_yaml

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


def add_edit_routes(app: FastAPI, service: ConfigService, auth: list) -> None:
    history = service.history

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
