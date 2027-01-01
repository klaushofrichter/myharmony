"""HTTP API: activities, buttons, state, config and Harmony import. Auth on every /api route."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel

from myharmony.api.edit_routes import add_edit_routes, replace_with, write_params
from myharmony.api.ir_routes import add_ir_routes
from myharmony.api.remote_routes import add_remote_routes
from myharmony.buttons import BUTTONS
from myharmony.config.edit import WriteResult
from myharmony.config.history import History
from myharmony.config.model import OFF, Config, ConfigError
from myharmony.config.service import ConfigService, EditError
from myharmony.config.store import dump_config_yaml, load_config, load_yaml
from myharmony.drivers.base import Driver, DriverRegistry
from myharmony.drivers.simulated import SimulatedDriver
from myharmony.engine.executor import Executor, RunResult
from myharmony.engine.state import StateStore
from myharmony.importer.harmony import ImportReport, import_harmony
from myharmony.ir.link import IrLink
from myharmony.simulate import button_actions, check_data, screen_entries

COOKIE = "mh_session"
IMMUTABLE = "public, max-age=31536000, immutable"
COOKIE_MAX_AGE = 400 * 24 * 3600
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def cross_site_write(request: Request) -> bool:
    """A cookie-authenticated write sent by a page on another site (CSRF).

    SameSite=Lax already stops other *sites*, but not sibling hosts under the same
    parent domain. Browsers say where a request came from (Sec-Fetch-Site, Origin);
    clients without those headers (curl, the ESP32) are not browsers and pass.
    """
    if request.method in SAFE_METHODS or not request.url.path.startswith("/api/"):
        return False
    if request.headers.get("authorization", "").startswith("Bearer "):
        return False
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None and fetch_site not in ("same-origin", "none"):
        return True
    origin = request.headers.get("origin")
    if origin is not None:
        host = request.headers.get("host", "")
        return origin.split("://", 1)[-1] != host
    return False


class Login(BaseModel):
    secret: str


class ButtonEvent(BaseModel):
    event: Literal["press", "down", "hold", "up"] = "press"


def _same(a: str, b: str) -> bool:
    """Constant-time compare that also works for non-ASCII text."""
    return hmac.compare_digest(a.encode(), b.encode())


def session_value(secret: str) -> str:
    return hmac.new(secret.encode(), b"mh-session-v1", hashlib.sha256).hexdigest()


def create_app(config_path: Path, state_path: Path, secret: str, drivers: Iterable[Driver],
               *, cookie_secure: bool = False, simulate: bool = False,
               web_dir: Path | None = None,
               ir_link: IrLink | None = None) -> FastAPI:
    """simulate=True: every configured command succeeds without hardware (SimulatedDriver).
    web_dir: the built web app, served without login (the API keeps its auth).
    ir_link: the IR device's connection, kept open while the app runs."""
    config_path, state_path = Path(config_path), Path(state_path)
    config = load_config(config_path) if config_path.exists() else Config(devices={})
    registry = DriverRegistry(drivers, simulated=SimulatedDriver() if simulate else None)
    executor = Executor(config, registry, StateStore.load(state_path))
    history = History(config_path.with_name(config_path.name + ".history"))
    service = ConfigService(config_path, executor, history)
    expected_session = session_value(secret)

    def require_auth(request: Request) -> None:
        auth = request.headers.get("authorization", "")
        if auth.startswith("Bearer ") and _same(auth[7:], secret):
            return
        cookie = request.cookies.get(COOKIE, "")
        if cookie and _same(cookie, expected_session):
            return
        raise HTTPException(status_code=401, detail="login required")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if ir_link is not None:
            await ir_link.start()
        try:
            yield
        finally:
            if ir_link is not None:
                await ir_link.stop()

    app = FastAPI(title="myharmony", lifespan=lifespan)

    @app.exception_handler(EditError)
    async def edit_error(request: Request, e: EditError):
        return JSONResponse({"detail": e.detail, "problems": e.problems}, status_code=e.status)

    @app.middleware("http")
    async def refuse_cross_site_writes(request: Request, call_next):
        if cross_site_write(request):
            return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
        return await call_next(request)
    auth = [Depends(require_auth)]

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.post("/api/login", status_code=204)
    async def login(body: Login, response: Response):
        if not _same(body.secret, secret):
            raise HTTPException(status_code=401, detail="wrong secret")
        response.set_cookie(COOKIE, expected_session, max_age=COOKIE_MAX_AGE, httponly=True,
                            samesite="lax", secure=cookie_secure)

    @app.get("/api/activities", dependencies=auth)
    async def activities():
        cfg = executor.config
        return JSONResponse(
            {"activities": [{"id": k, "name": a.name} for k, a in cfg.activities.items()],
             "current": executor.state.current_activity, "revision": service.revision},
            headers={"ETag": service.revision})

    @app.post("/api/activities/{activity_id}/start", dependencies=auth)
    async def start(activity_id: str) -> RunResult:
        if activity_id == OFF:
            return await executor.start_activity(None)
        if activity_id not in executor.config.activities:
            raise HTTPException(status_code=404, detail=f"unknown activity '{activity_id}'")
        return await executor.start_activity(activity_id)

    @app.post("/api/activities/{activity_id}/assume", dependencies=auth)
    async def assume(activity_id: str) -> RunResult:
        """It is already running: a real remote started it."""
        if activity_id not in executor.config.activities:
            raise HTTPException(status_code=404, detail=f"unknown activity '{activity_id}'")
        return await executor.assume(activity_id)

    @app.post("/api/fix", dependencies=auth)
    async def fix() -> RunResult:
        return await executor.fix()

    @app.post("/api/buttons/{name}", dependencies=auth)
    async def button(name: str, body: ButtonEvent | None = None) -> RunResult:
        if name not in BUTTONS:
            raise HTTPException(status_code=404, detail=f"unknown button '{name}'")
        event = body.event if body else "press"
        if event == "down":
            return await executor.button_down(name)
        if event == "hold":
            return await executor.button_hold(name)
        if event == "up":
            return await executor.button_up(name)
        return await executor.press(name)

    @app.get("/api/state", dependencies=auth)
    async def state():
        return {"current_activity": executor.state.current_activity,
                "devices": {k: v.model_dump() for k, v in executor.state.all().items()}}

    @app.get("/api/remote", dependencies=auth)
    async def remote():
        cfg, current = executor.config, executor.state.current_activity
        buttons = {b: {"does": a[0], "repeats": a[1]}
                   for b, a in button_actions(cfg, current).items() if a is not None}
        return {"simulate": simulate, "current": current,
                "activities": [{"id": k, "name": a.name, "short_name": a.short_name}
                               for k, a in cfg.activities.items()],
                "buttons": buttons, "screen": screen_entries(cfg, current),
                "revision": service.revision,
                # when a real remote was last loaded; null = the server alone switches devices
                "loaded_at": max((r.at for r in executor.state.loaded.values()), default=None)}

    @app.get("/api/ir", dependencies=auth)
    async def ir_status():
        return ir_link.status() if ir_link is not None else {"configured": False}

    @app.get("/api/check", dependencies=auth)
    async def check():
        return check_data(executor.config)

    @app.get("/api/log", dependencies=auth)
    async def send_log():
        return {"entries": [r.model_dump() for r in executor.history], "total": executor.sends}

    @app.get("/api/config", dependencies=auth, response_class=PlainTextResponse)
    async def get_config():
        return PlainTextResponse(dump_config_yaml(executor.config), media_type="text/yaml",
                                 headers={"ETag": service.revision})

    @app.put("/api/config", dependencies=auth)
    async def put_config(request: Request) -> WriteResult:
        try:
            new_raw = load_yaml((await request.body()).decode())
        except ConfigError as e:
            raise EditError(422, str(e), [str(e)]) from e
        if not isinstance(new_raw, dict):
            raise EditError(422, "the setup must be a mapping", ["the setup must be a mapping"])

        def replace(raw: dict) -> None:
            raw.clear()
            raw.update(new_raw)
        return await service.write(replace, **write_params(request))

    @app.post("/api/import/harmony", dependencies=auth)
    async def import_hub(request: Request, apply: bool = False) -> ImportReport:
        try:
            report = import_harmony(await request.json())
        except (ConfigError, KeyError, TypeError, ValueError) as e:
            raise HTTPException(status_code=422, detail=f"cannot import: {e}") from e
        if apply:
            await service.write(replace_with(report.config),
                                **write_params(request) | {"source": "import"},
                                summary="imported Harmony setup")
        return report

    add_edit_routes(app, service, auth)
    add_ir_routes(app, service, ir_link, auth)
    add_remote_routes(app, service, executor, auth)

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "DELETE"])
    async def api_not_found(rest: str):
        raise HTTPException(status_code=404, detail="not found")

    if web_dir is not None:
        root = Path(web_dir).resolve()

        @app.get("/{path:path}", include_in_schema=False)
        async def web_app(path: str):
            target = (root / path).resolve()
            if path and target.is_relative_to(root) and target.is_file():
                if path.startswith("assets/"):  # Vite names these by content hash
                    return FileResponse(target, headers={"Cache-Control": IMMUTABLE})
                return FileResponse(target)
            # client-side routes and anything unknown get the app shell, never a file outside
            return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})

    return app
