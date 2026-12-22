"""Local MCP server: lets Claude Code configure myharmony by conversation.

It talks to the myharmony server's HTTP API only. Start it with MYHARMONY_URL and
MYHARMONY_SECRET_FILE set; Claude Code launches it from the repo's .mcp.json.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from myharmony.ids import slug

INSTRUCTIONS = """\
myharmony replaces a Logitech Harmony Hub. You change its setup for the owner, who
never edits configuration files: they say what they want, you make it happen.

The setup:
- Devices (TV, AV receiver, Apple TV, ...) have named commands, named inputs (each
  mapped to a command) and power behaviour (on/off commands, or one toggle, a warm-up
  time, or always_on).
- An activity (e.g. "Watch Apple TV") is a target state: which devices are on and which
  input each uses. Switching activities only changes what differs.
- Roles route groups of remote buttons to a device in that activity: volume, channel,
  navigation, transport, numbers, ... (describe_setup lists them and their buttons).
- Activities can also have on_start steps and per-button sequences. A step is a command
  {device, command, repeat?}, a delay {delay_ms}, or a wait {device, state, equals,
  timeout_ms?}.
- Global buttons start an activity from anywhere; the target "off" turns everything off.
  off_steps run after everything is switched off.

How to work:
- Call describe_setup first, and use the device, input and command names it shows.
- Save directly, then tell the owner in plain words what changed (the summary) and that
  you can undo it. Preview with dry_run first only when the request is ambiguous or
  deletes something.
- save_activity with mode "create" refuses an existing id; then ask the owner whether to
  change the existing activity or use another name. Renaming keeps the id.
- If a save says the setup changed meanwhile, call describe_setup again and re-plan.
- Opening apps (e.g. Netflix on the Apple TV) is not possible yet; it needs the Apple TV
  network driver. Build the activity (devices, inputs, roles) and say so plainly.
- start_activity and press_button control real devices. Use them only when the owner
  asks to try something.
"""

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
DELETE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)
DEVICES = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True)


class Api:
    """The myharmony HTTP API. Writes carry If-Match with the revision Claude last read
    through describe_setup (or its own last save); without one they are refused, so a
    change made meanwhile by someone else is never silently overwritten."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.revision: str | None = None

    async def call(self, method: str, path: str, *, json: Any = None,
                   params: dict | None = None, write: bool = False,
                   headers: dict | None = None) -> Any:
        headers = dict(headers or {})
        if write:
            if self.revision is None:
                raise ToolError("I don't know the current setup yet (or it changed). "
                                "Call describe_setup first, then make the change.")
            headers["If-Match"] = self.revision
        try:
            r = await self.client.request(method, path, json=json, params=params,
                                          headers=headers)
        except httpx.TransportError:
            raise ToolError(f"Cannot reach the myharmony server at {self.client.base_url}. "
                            "Check MYHARMONY_URL and that the server is running.") from None
        if r.status_code == 401:
            raise ToolError("The server refused the secret. Check MYHARMONY_SECRET_FILE.")
        body = _json(r)
        detail = body.get("detail") if isinstance(body, dict) else None
        if r.status_code == 409 and str(detail).startswith("the setup changed meanwhile"):
            self.revision = None
            current = str(detail).rsplit(" ", 1)[-1].rstrip(")")
            raise ToolError(f"The setup changed since I last read it (now revision {current}). "
                            "Read it again with describe_setup and re-plan.")
        if r.status_code == 422 and isinstance(body, dict) and body.get("problems"):
            raise ToolError("The server refused the change:\n"
                            + "\n".join(f"- {p}" for p in body["problems"]))
        if r.status_code >= 400:
            raise ToolError(str(detail or f"HTTP {r.status_code}"))
        if write and isinstance(body, dict) and body.get("revision") \
                and not (params or {}).get("dry_run"):
            self.revision = body["revision"]  # our own save: the setup we now know
        return body


def _json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        return r.text


def _dry(dry_run: bool) -> dict | None:
    return {"dry_run": "true"} if dry_run else None


def build_server(api: Api) -> MCPServer:
    server = MCPServer("myharmony", instructions=INSTRUCTIONS)

    @server.tool(annotations=READ)
    async def describe_setup() -> dict[str, Any]:
        """The whole setup in one call: devices (inputs, command names, power, which
        activities use them), activities, global buttons, button roles, and whether the
        server is in simulation mode. Call this first."""
        devices = await api.call("GET", "/api/devices")
        activities = await api.call("GET", "/api/activities")
        buttons = await api.call("GET", "/api/buttons")
        globals_ = await api.call("GET", "/api/global-buttons")
        remote = await api.call("GET", "/api/remote")
        api.revision = devices["revision"]
        return {"simulate": remote["simulate"], "revision": devices["revision"],
                "devices": devices["devices"], "activities": activities["activities"],
                "current_activity": activities["current"],
                "global_buttons": globals_["global_buttons"],
                "roles": buttons["roles"], "buttons": buttons["buttons"]}

    @server.tool(annotations=READ)
    async def get_activity(id: str) -> dict[str, Any]:
        """One activity in full, with what starting, switching to and stopping it does."""
        return await api.call("GET", f"/api/activities/{id}")

    @server.tool(annotations=WRITE)
    async def save_activity(mode: Literal["create", "update"], name: str,
                            id: str | None = None, devices: dict | None = None,
                            roles: dict | None = None, on_start: list | None = None,
                            buttons: dict | None = None,
                            dry_run: bool = False) -> dict[str, Any]:
        """Create an activity, or change one.

        create: a new activity; `id` defaults to one made from `name`. Refused if the id
        exists. devices: {device_id: {power: "on"|"off", input?: input_name}}.
        roles: {role: device_id}. on_start: steps. buttons: {button: steps}.
        update: change an existing activity by `id`; only the fields given are replaced
        (renaming keeps the id). dry_run: check and preview without saving."""
        if mode == "create":
            act_id = id or slug(name)
            body = {"name": name, "devices": devices or {}}
            for key, value in (("roles", roles), ("on_start", on_start), ("buttons", buttons)):
                if value is not None:
                    body[key] = value
            result = await api.call("PUT", f"/api/activities/{act_id}", json=body, write=True,
                                    params=_dry(dry_run), headers={"If-None-Match": "*"})
        else:
            if not id:
                raise ToolError("update needs the id of the activity to change")
            act_id = id
            body = {"name": name}
            for key, value in (("devices", devices), ("roles", roles),
                               ("on_start", on_start), ("buttons", buttons)):
                if value is not None:
                    body[key] = value
            result = await api.call("PATCH", f"/api/activities/{act_id}", json=body,
                                    write=True, params=_dry(dry_run))
        return {"id": act_id, **result}

    @server.tool(annotations=DELETE)
    async def delete_activity(id: str, dry_run: bool = False) -> dict[str, Any]:
        """Delete an activity; global buttons that started it are removed too."""
        return await api.call("DELETE", f"/api/activities/{id}", write=True,
                              params=_dry(dry_run))

    @server.tool(annotations=WRITE)
    async def save_device(id: str, name: str | None = None, inputs: dict | None = None,
                          power: dict | None = None, drivers: list | None = None,
                          dry_run: bool = False) -> dict[str, Any]:
        """Change a device: its name, inputs ({input_name: command}), power
        ({on?, off?, toggle?, warmup_ms?, always_on?}) or drivers. Commands themselves
        (IR codes, network commands) can't be changed here."""
        body = {k: v for k, v in (("name", name), ("inputs", inputs), ("power", power),
                                  ("drivers", drivers)) if v is not None}
        return await api.call("PATCH", f"/api/devices/{id}", json=body, write=True,
                              params=_dry(dry_run))

    @server.tool(annotations=WRITE)
    async def set_global_button(button: str, target: str | None) -> dict[str, Any]:
        """Make a remote button start an activity from anywhere (target: activity id, or
        "off" for everything off); target null removes the assignment."""
        if target is None:
            return await api.call("DELETE", f"/api/global-buttons/{button}", write=True)
        return await api.call("PUT", f"/api/global-buttons/{button}",
                              json={"target": target}, write=True)

    @server.tool(annotations=WRITE)
    async def set_off_steps(steps: list) -> dict[str, Any]:
        """Steps run after everything is switched off (replaces the current list)."""
        return await api.call("PUT", "/api/off-steps", json=steps, write=True)

    @server.tool(annotations=READ)
    async def check(activity: str | None = None) -> dict[str, Any]:
        """What each activity would send when started, switched to or stopped, what every
        button does, and warnings. Sends nothing to any device."""
        data = await api.call("GET", "/api/check")
        if activity is not None:
            data["activities"] = [a for a in data["activities"] if a["id"] == activity]
        return data

    @server.tool(annotations=READ)
    async def history() -> dict[str, Any]:
        """Saved versions of the setup, newest first, with what each change did."""
        return await api.call("GET", "/api/history")

    @server.tool(annotations=WRITE)
    async def undo(dry_run: bool = False) -> dict[str, Any]:
        """Undo the most recent change; call again to step further back."""
        return await api.call("POST", "/api/history/undo", write=True, params=_dry(dry_run))

    @server.tool(annotations=WRITE)
    async def restore(seq: int) -> dict[str, Any]:
        """Bring back a saved version (by its seq from history) as a new change."""
        return await api.call("POST", f"/api/history/{seq}/restore", write=True)

    @server.tool(annotations=DEVICES)
    async def start_activity(id: str) -> dict[str, Any]:
        """Controls real devices (unless the server is in simulation mode): starts an
        activity, or "off" to turn everything off. Only when the owner asks to try it."""
        return await api.call("POST", f"/api/activities/{id}/start")

    @server.tool(annotations=DEVICES)
    async def press_button(name: str) -> dict[str, Any]:
        """Controls real devices (unless the server is in simulation mode): presses a
        remote button in the current activity. Only when the owner asks to try it."""
        return await api.call("POST", f"/api/buttons/{name}", json={"event": "press"})

    return server


def main() -> None:
    url = os.environ.get("MYHARMONY_URL")
    secret_file = os.environ.get("MYHARMONY_SECRET_FILE")
    if not url or not secret_file:
        print("myharmony-mcp: set MYHARMONY_URL and MYHARMONY_SECRET_FILE", file=sys.stderr)
        sys.exit(2)
    try:
        secret = Path(secret_file).expanduser().read_text().strip()
    except OSError as e:
        print(f"myharmony-mcp: cannot read MYHARMONY_SECRET_FILE: {e.strerror}", file=sys.stderr)
        sys.exit(2)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # no line per request on stderr
    client = httpx.AsyncClient(base_url=url, timeout=30,
                               headers={"Authorization": f"Bearer {secret}",
                                        "X-Myharmony-Source": "mcp"})
    build_server(Api(client)).run("stdio")
