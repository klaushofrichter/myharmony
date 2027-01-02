"""Local MCP server: lets Claude Code configure myharmony by conversation.

It talks to the myharmony server's HTTP API only. Start it with MYHARMONY_URL and
MYHARMONY_SECRET_FILE set; Claude Code launches it from the repo's .mcp.json.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from myharmony.archive import Archive, ArchiveError
from myharmony.ids import slug
from myharmony.loader import BACKUPS, bridge_command, load, server_access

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
  {device, command, repeat?, hold_ms?}, a delay {delay_ms}, or a wait {device, state, equals,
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
- Opening an app by its name (e.g. Netflix on the Apple TV) is not possible yet; it needs
  the Apple TV network driver. Say so plainly. By infrared, a screen entry can open an app
  by its place on the Apple TV's home screen: hold Menu (hold_ms 1500), wait 2000, hold
  Menu again, wait 2000, DirectionDown, wait 2000, Menu, wait 1500. That selects the first
  app, from wherever the Apple TV was. Then move to the app and press Select. It opens the
  wrong app if the owner rearranges the home screen, and the server cannot see the result.
- start_activity, press_button and test_command control real devices. Use them only when
  the owner asks to try something.

Infrared codes (describe_setup shows each device's missing_codes and the ir_device):
- To learn a code, first tell the owner to point the old remote at the IR device from
  about 10 cm and to press the button once as soon as you start; then call
  learn_command, which listens for 15 seconds. The owner's equipment may react to the
  press too. On "again" ask for another press and call it again; on "timeout" ask whether
  they want to retry.
- Learn one command per call. If same_as names another command, the remote probably has
  one button for both (often power): say so, and prefer separate on and off codes from a
  code file, or set the device's power to a toggle with save_device.
- To fill many codes at once, look the model up with find_models (a public archive of
  Logitech's own database) and pass manufacturer and model to import_codes: first without
  mapping to see the names, then with one. If the model is not there, get a Flipper .ir
  file for it (for example from the public Flipper-IRDB collection on GitHub), save it on
  this computer and pass its path instead. Such codes are unproven: offer to try them with
  test_command.
- You never see or write codes yourself, only their format's name.

Remotes (describe_setup lists them; the web page shows pictures of them):
- They share the one setup: what a button does is saved on the activity, not the remote.
  Short names and screen entries (save_activity) are for a remote's small screen.
- Some can be loaded with the setup and then work without the server: describe_setup shows
  their status. Changing the setup does not change such a remote: when it says "changed",
  tell the owner and offer load_remote. It needs the remote on this computer's USB.
"""

MAX_CODE_FILE = 1_000_000
READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
LOOKUP = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
DELETE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)
DEVICES = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True)

SLOW = httpx.Timeout(30, read=600)


class Api:
    """The myharmony HTTP API. Writes carry If-Match with the revision Claude last read
    through describe_setup (or its own last save); without one they are refused, so a
    change made meanwhile by someone else is never silently overwritten."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.revision: str | None = None

    async def call(self, method: str, path: str, *, json: Any = None,
                   params: dict | None = None, write: bool = False,
                   headers: dict | None = None, slow: bool = False) -> Any:
        """slow: the answer comes only when the devices are done, waits included."""
        headers = dict(headers or {})
        timeout = SLOW if slow else httpx.USE_CLIENT_DEFAULT
        if write:
            if self.revision is None:
                raise ToolError("I don't know the current setup yet (or it changed). "
                                "Call describe_setup first, then make the change.")
            headers["If-Match"] = self.revision
        try:
            r = await self.client.request(method, path, json=json, params=params,
                                          headers=headers, timeout=timeout)
        except httpx.ReadTimeout:
            raise ToolError("The server has not answered in time, but it may still be working "
                            "on this. Look with describe_setup before trying again.") from None
        except httpx.TransportError:
            raise ToolError(f"Cannot reach the myharmony server at {self.client.base_url}. "
                            "Check MYHARMONY_URL and that the server is running.") from None
        if r.status_code == 401:
            raise ToolError("The server refused the secret. Check MYHARMONY_SECRET_FILE.")
        body = _json(r)
        detail = body.get("detail") if isinstance(body, dict) else None
        current = body.get("revision") if isinstance(body, dict) else None
        if r.status_code == 409 and current:
            self.revision = None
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


def _code_file(path: str) -> str:
    try:
        with Path(path).expanduser().open(encoding="utf-8", errors="replace") as f:
            text = f.read(MAX_CODE_FILE + 1)
    except OSError as e:
        raise ToolError(f"cannot read {path}: {e.strerror}") from None
    if len(text) > MAX_CODE_FILE:
        raise ToolError(f"{path} is too large for a code file")
    return text


def _dry(dry_run: bool) -> dict | None:
    return {"dry_run": "true"} if dry_run else None


def build_server(api: Api, archive: Archive | None = None, bridge: list[str] | None = None,
                 backups: Path = BACKUPS) -> MCPServer:
    archive = archive or Archive()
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
        ir_device = await api.call("GET", "/api/ir")
        remotes = [{k: r[k] for k in ("id", "name", "activities", "load")}
                   | {"screen_characters": r["screen"]["chars"] if r["screen"] else None}
                   for r in (await api.call("GET", "/api/remotes"))["remotes"]]
        api.revision = devices["revision"]
        return {"simulate": remote["simulate"], "revision": devices["revision"],
                "ir_device": ir_device, "remotes": remotes,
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
                            short_name: str | None = None, screen: list | None = None,
                            dry_run: bool = False) -> dict[str, Any]:
        """Create an activity, or change one.

        create: a new activity; `id` defaults to one made from `name`. Refused if the id
        exists. devices: {device_id: {power: "on"|"off", input?: input_name}}.
        roles: {role: device_id}. on_start: steps. buttons: {button: steps}.
        short_name: for a remote's small screen. screen: entries on that screen while the
        activity runs, [{label, steps}] (replaces the whole list).
        update: change an existing activity by `id`; only the fields given are replaced
        (renaming keeps the id). dry_run: check and preview without saving."""
        given = {k: v for k, v in (
            ("name", name), ("devices", devices), ("roles", roles), ("on_start", on_start),
            ("buttons", buttons), ("short_name", short_name), ("screen", screen))
            if v is not None}
        if mode == "create":
            act_id = id or slug(name)
            result = await api.call("PUT", f"/api/activities/{act_id}",
                                    json={"devices": {}} | given, write=True,
                                    params=_dry(dry_run), headers={"If-None-Match": "*"})
        else:
            if not id:
                raise ToolError("update needs the id of the activity to change")
            act_id = id
            result = await api.call("PATCH", f"/api/activities/{act_id}", json=given,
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
        (IR codes, network commands) can't be changed here; see learn_command and
        import_codes."""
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
        return await api.call("POST", f"/api/activities/{id}/start", slow=True)

    @server.tool(annotations=DEVICES)
    async def press_button(name: str) -> dict[str, Any]:
        """Controls real devices (unless the server is in simulation mode): presses a
        remote button in the current activity. Only when the owner asks to try it."""
        return await api.call("POST", f"/api/buttons/{name}", json={"event": "press"},
                              slow=True)

    @server.tool(annotations=WRITE)
    async def learn_command(device: str, command: str, replace: bool = False) -> dict[str, Any]:
        """Listen for 15 seconds for one button press on an old remote pointed at the IR
        device, and store it as this command. Tell the owner to press before calling.
        status: learned, again (press once more, call again) or timeout. replace: overwrite
        an existing code. Sends nothing."""
        return await api.call("POST", f"/api/devices/{device}/learn", write=True,
                              json={"command": command, "replace": replace})

    @server.tool(annotations=WRITE)
    async def use_denon_network(device: str, dry_run: bool = False) -> dict[str, Any]:
        """Let the server control a Denon or Marantz receiver over the network, for every
        command it knows by name; infrared codes stay, for remotes and for commands the
        network lacks. Takes effect once the server is started with MYHARMONY_DENON_HOST;
        until then it goes on using infrared. Only for the receiver itself. Sends nothing."""
        return await api.call("POST", f"/api/devices/{device}/denon", write=True,
                              params=_dry(dry_run))

    async def looked_up(search: Any) -> Any:
        try:
            return await search
        except ArchiveError as e:
            raise ToolError(str(e)) from None

    @server.tool(annotations=LOOKUP)
    async def find_models(manufacturer: str, text: str) -> dict[str, Any]:
        """Models of a brand in the public code archive whose name contains `text`, best match
        first. Reads public files on the internet; sends nothing to any device."""
        return {"models": await looked_up(archive.models(manufacturer, text))}

    @server.tool(annotations=WRITE)
    async def import_codes(device: str, path: str | None = None,
                           manufacturer: str | None = None, model: str | None = None,
                           mapping: dict[str, str] | None = None,
                           replace: bool = False) -> dict[str, Any]:
        """Take IR codes for a device, from the public archive (manufacturer and model, as
        find_models shows them) or from a Flipper .ir file on this computer (path). Without
        mapping: lists the names and changes nothing. mapping: {command: name in the
        source}; new commands are created. replace: overwrite existing codes. Sends
        nothing."""
        if path is not None and manufacturer is None and model is None:
            source: dict[str, Any] = {"file": _code_file(path)}
        elif path is None and manufacturer and model:
            source = {"commands": await looked_up(archive.commands(manufacturer, model))}
        else:
            raise ToolError("give either path, or manufacturer and model")
        body = source | {"replace": replace}
        if mapping is not None:
            body["mapping"] = mapping
        return await api.call("POST", f"/api/devices/{device}/codes", json=body,
                              write=mapping is not None)

    @server.tool(annotations=DEVICES)
    async def test_command(device: str, command: str) -> dict[str, Any]:
        """Controls a real device (unless the server is in simulation mode): sends one
        command once. Only when the owner asks to try it."""
        return await api.call("POST", f"/api/devices/{device}/test",
                              json={"command": command}, slow=True)

    @server.tool(annotations=WRITE)
    async def save_remote(id: str, activities: list[str] | None) -> dict[str, Any]:
        """Which activities a remote has, and their order; null = all of them."""
        return await api.call("PATCH", f"/api/remotes/{id}", json={"activities": activities},
                              write=True)

    @server.tool(annotations=DEVICES)
    async def load_remote(id: str, dry_run: bool = False) -> dict[str, Any]:
        """Writes the setup onto a real remote connected to this computer by USB, after a
        backup, and checks it. Takes a minute or two. dry_run: build and check only, the
        remote is not touched. Only when the owner asks for it. Tell the owner what it says,
        above all what is not on the remote."""
        said: list[str] = []
        ok = await load(api.client, id, bridge or bridge_command(), backups, dry_run, said.append)
        return {"ok": ok, "said": said}

    return server


def main() -> None:
    url, secret = server_access("myharmony-mcp")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # no line per request on stderr
    client = httpx.AsyncClient(base_url=url, timeout=30,
                               headers={"Authorization": f"Bearer {secret}",
                                        "X-Myharmony-Source": "mcp"})
    build_server(Api(client)).run("stdio")
