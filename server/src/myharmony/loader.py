"""Loads the setup onto a remote connected to this computer: `tools/load-remote harmony-550`.

The work on the remote is done by a bridge, a separate program that answers in JSON
(tools/afterglow-bridge). The order here is what keeps the remote safe: build, read the
build back and compare it, back up what is on the remote, and only then write; then read
the remote and compare again. The server is told only what was checked.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shlex
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import httpx

from myharmony import remotes

BACKUPS = Path.home() / ".local/share/myharmony/backups"
BRIDGE = Path(__file__).parents[3] / "tools/afterglow-bridge/bridge.py"
COMMAND_SECONDS = 15 * 60
NOTE = ("fingerprint", "parts", "names")  # what the server remembers of a load

Say = Callable[[str], Any]


class Stop(Exception):
    """Something the person can read; the load ends here."""


# ---- the two others: server and bridge ---------------------------------------------


async def _api(client: httpx.AsyncClient, method: str, path: str, body: Any = None) -> Any:
    try:
        r = await client.request(method, path, json=body)
    except httpx.TransportError:
        raise Stop(f"Cannot reach the myharmony server at {client.base_url}.") from None
    if r.status_code == 401:
        raise Stop("The server refused the secret. Check MYHARMONY_SECRET_FILE.")
    try:
        answer = r.json()
    except ValueError:
        answer = None
    if r.status_code >= 400 or answer is None:
        detail = answer.get("detail") if isinstance(answer, dict) else None
        raise Stop(f"The server says: {detail or f'HTTP {r.status_code}'}")
    return answer


class _Bridge:
    def __init__(self, command: list[str], say: Say):
        self.command, self.say = command, say
        self.must_finish = False  # set once the remote is being changed

    async def __call__(self, name: str, *args: Any) -> dict:
        """One command's answer. Its progress goes straight to stderr."""
        # A session of its own, so that Ctrl-C only reaches us.
        process = await asyncio.create_subprocess_exec(
            *self.command, name, *map(str, args), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, start_new_session=True)
        work = asyncio.ensure_future(asyncio.wait_for(process.communicate(), COMMAND_SECONDS))
        while True:
            try:
                out, _ = await asyncio.shield(work)
                break
            except TimeoutError:
                process.kill()
                raise Stop(f"'{name}' took too long.") from None
            except asyncio.CancelledError:
                if not self.must_finish:
                    process.kill()
                    raise
                asyncio.current_task().uncancel()
                self.say("Not stopping now: leave the remote connected until this is done.")
        try:
            answer = json.loads(out)
        except ValueError:
            raise Stop(f"'{name}' gave no answer.") from None
        if "error" in answer or process.returncode:
            raise Stop(answer.get("error") or f"'{name}' failed.")
        return answer


# ---- is the built file what the server meant? ---------------------------------------


def _expected(export: dict, cut: dict[str, str]) -> dict:
    """The export in the words of the bridge's `describe`."""
    devices = {d["id"]: d for d in export["devices"]}
    name = {i: cut.get(d["name"], d["name"]) for i, d in devices.items()}

    def switched(dev_id: str) -> bool:
        power = devices[dev_id]["power"]
        return not power["always_on"] and any(power[k] for k in ("on", "off", "toggle"))

    def sends(steps: list[dict]) -> list[list[str]]:
        return [[name[s["device"]], s["command"]] for s in steps if s["kind"] == "command"
                for _ in range(s["repeat"])]

    return {"devices": list(name.values()), "activities": [{
        "label": cut.get(a["label"], a["label"]),
        "on": [name[d] for d in a["devices"] if switched(d)],
        "start": [[name[d], f"input {t['input']}"] for d, t in a["devices"].items()
                  if t["input"] is not None] + sends(a["on_start"]),
        "screen": [cut.get(e["label"], e["label"]) for e in a["screen"]],
        "buttons": {key: sends(steps) for key, steps in a["buttons"].items()}}
        for a in export["activities"]]}


def _differences(export: dict, cut: dict[str, str], read: dict, labels: dict[str, str]) -> list[str]:
    """What is not the same, by activity and key."""
    # Two commands with one code cannot be told apart in the file: compare the first name.
    first: dict[tuple[str, str], str] = {}
    for dev in export["devices"]:
        seen: dict[str, str] = {}
        for command, code in sorted(dev["commands"].items()):
            same = json.dumps([code["carrier"], code["intro"], code["repeat"]])
            first[cut.get(dev["name"], dev["name"]), command] = seen.setdefault(same, command)

    def plain(sends: list[list[str]]) -> list[list[str]]:
        return [[device, first.get((device, did), did)] for device, did in sends]

    wanted = _expected(export, cut)
    if sorted(read["devices"]) != sorted(wanted["devices"]):
        return ["the devices"]
    if [a["label"] for a in read["activities"]] != [a["label"] for a in wanted["activities"]]:
        return ["the activities or their order"]
    wrong = []
    for want, got in zip(wanted["activities"], read["activities"], strict=True):
        where = want["label"]
        if sorted(want["on"]) != sorted(got["on"]):
            wrong.append(f"{where}: the devices it turns on")
        if plain(want["start"]) != plain(got["start"]):
            wrong.append(f"{where}: what it sends at the start")
        if want["screen"] != got["screen"]:
            wrong.append(f"{where}: the screen")
        for key in dict.fromkeys([*want["buttons"], *got["buttons"]]):
            if plain(want["buttons"].get(key, [])) != plain(got["buttons"].get(key, [])):
                wrong.append(f"{where}: {labels.get(key, key)}")
    return wrong


# ---- backups --------------------------------------------------------------------------


def _note_file(backup: Path) -> Path:
    return backup.with_suffix(".json")


def _note(backup: Path) -> dict:
    try:
        return json.loads(_note_file(backup).read_text())
    except (OSError, ValueError):
        return {}


def _known(folder: Path, sha256: str) -> dict:
    """What a setup with this checksum was loaded from, if one of the notes says so."""
    for file in sorted(folder.glob("*.json"), reverse=True):
        note = _note(file)
        if note.get("sha256") == sha256 and note.get("fingerprint"):
            return {k: note[k] for k in NOTE if k in note}
    return {}


def _write_note(backup: Path, sha256: str, loaded: dict) -> None:
    _note_file(backup).write_text(json.dumps({"sha256": sha256, **loaded}, indent=1))


def _new_backup(folder: Path, remote_id: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    for n in range(1000):
        file = folder / f"{remote_id}-{stamp}-{n:03}.ezhex"
        if not file.exists():
            return file
    raise Stop(f"no free name for a backup in {folder}")


async def _check_connected(bridge: _Bridge, remote: remotes.Remote) -> None:
    connected = (await bridge("identify"))["remotes"]
    if not connected:
        raise Stop(f"No {remote.name} is connected. Connect it with its USB cable.")
    if len(connected) > 1:
        raise Stop(f"{len(connected)} remotes are connected; leave only the {remote.name}.")
    if connected[0].get("profile") != remote.loader.profile:
        raise Stop(f"The connected remote is a {connected[0]['model']}, not a {remote.name}.")


async def _back_up(bridge: _Bridge, remote: remotes.Remote, backups: Path, tmp: Path) -> Path:
    """Read twice, because a bad copy would only be noticed when it is needed."""
    file = _new_backup(backups, remote.id)
    made = await bridge("backup", file)
    if not made["bytes"]:
        raise Stop("The backup is empty.")
    await bridge("backup", tmp / "again.ezhex")
    if not (await bridge("same", file, tmp / "again.ezhex"))["same"]:
        raise Stop("The remote was read twice, and the copies differ.")
    _write_note(file, made["sha256"], _known(backups, made["sha256"]))
    return file


# ---- writing ----------------------------------------------------------------------------


async def _report(client: httpx.AsyncClient, remote_id: str, loaded: dict) -> None:
    body = {k: loaded[k] for k in NOTE if k in loaded} or {"fingerprint": None}
    await _api(client, "POST", f"/api/remotes/{remote_id}/loaded", body)


async def _put(client: httpx.AsyncClient, bridge: _Bridge, remote: remotes.Remote, file: Path,
               loaded: dict, backups: Path, tmp: Path, say: Say) -> bool:
    """Back up, write, read back, compare, report."""
    await _check_connected(bridge, remote)
    say("Saving what is on the remote…")
    old = await _back_up(bridge, remote, backups, tmp)
    say(f"Backup: {old}")
    say("Writing. Leave the remote connected…")
    bridge.must_finish = True
    try:
        await bridge("write", file)
        now = _new_backup(backups, remote.id)
        made = await bridge("backup", now)
        if not (await bridge("same", file, now))["same"]:
            raise Stop("What is on the remote now is not what was written.")
    except Stop as e:
        say(f"{e}")
        say("The remote may not work now. To put back what was on it:")
        say(f"  tools/load-remote {remote.id} --restore {shlex.quote(str(old))}")
        try:
            await _report(client, remote.id, {})  # it may hold anything
        except Stop as gone:
            say(f"{gone}")
        return False
    _write_note(now, made["sha256"], loaded)
    say(f"Done: the {remote.name} was written, read back, and is identical.")
    try:
        await _report(client, remote.id, loaded)
    except Stop as e:
        say(f"The remote is fine, only its status on the web page is out of date: {e}")
    return True


def _remote(remote_id: str) -> remotes.Remote:
    remote = remotes.load_all().get(remote_id)
    if remote is None:
        raise Stop(f"There is no remote '{remote_id}'.")
    if remote.loader is None:
        raise Stop(f"The {remote.name} cannot be loaded.")
    return remote


async def _guarded(job: Any, say: Say) -> bool:
    try:
        return await job
    except Stop as e:
        say(f"{e}")
        say("Nothing was written to a remote.")
        return False
    except asyncio.CancelledError:  # only gets through before a write
        say("Stopped. Nothing was written to a remote.")
        raise


async def load(client: httpx.AsyncClient, remote_id: str, bridge: list[str], backups: Path,
               dry_run: bool = False, say: Say = print) -> bool:
    """Put the server's setup on the connected remote. True when that is checked."""
    async def job() -> bool:
        remote = _remote(remote_id)
        export = await _api(client, "GET", f"/api/remotes/{remote.id}/export")
        if not export["activities"]:
            raise Stop(f"The setup has no activities for the {remote.name}.")
        run = _Bridge(bridge, say)
        say(f"For the {remote.name}: "
            + ", ".join(a["label"] for a in export["activities"]))
        for item in export["left_out"]:
            say(f"  Not on it: {item['where']} ({item['reason']})")
        await run("setup")
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            (tmp / "export.json").write_text(json.dumps(export))
            file = tmp / "built.ezhex"
            built = await run("build", tmp / "export.json", file)
            cut = built.get("cut", {})
            for label, short in cut.items():
                say(f"  “{label}” shows as “{short}”")
            labels = {k.key: k.label for k in remote.buttons}
            if wrong := _differences(export, cut, await run("describe", file), labels):
                raise Stop("The built file is not what the setup says: " + ", ".join(wrong))
            say(f"Built and checked: {built['bytes']} of {built['limit']} bytes.")
            if dry_run:
                say("Only a try: the remote was not touched.")
                return True
            return await _put(client, run, remote, file, {k: export[k] for k in NOTE}, backups,
                              tmp, say)
    return await _guarded(job(), say)


async def restore(client: httpx.AsyncClient, remote_id: str, file: Path, bridge: list[str],
                  backups: Path, say: Say = print) -> bool:
    """Put a saved file back on the connected remote."""
    async def job() -> bool:
        remote = _remote(remote_id)
        if not Path(file).is_file():
            raise Stop(f"There is no file {file}.")
        run = _Bridge(bridge, say)
        await run("setup")
        loaded = {k: v for k, v in _note(Path(file)).items() if k in NOTE}
        with tempfile.TemporaryDirectory() as folder:
            return await _put(client, run, remote, Path(file).resolve(), loaded, backups,
                              Path(folder), say)
    return await _guarded(job(), say)


def bridge_command() -> list[str]:
    return [sys.executable, os.environ.get("MYHARMONY_BRIDGE", str(BRIDGE))]


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="load-remote", description="Load the myharmony setup onto a remote connected by USB.")
    parser.add_argument("remote", help="for example harmony-550")
    parser.add_argument("--dry-run", action="store_true",
                        help="build and check only; the remote is not touched")
    parser.add_argument("--restore", metavar="BACKUP", type=Path,
                        help="put a saved file back instead")
    args = parser.parse_args()
    if args.dry_run and args.restore:
        parser.error("--dry-run and --restore do not go together")
    url, secret_file = (os.environ.get(k) for k in ("MYHARMONY_URL", "MYHARMONY_SECRET_FILE"))
    if not url or not secret_file:
        parser.exit(2, "load-remote: set MYHARMONY_URL and MYHARMONY_SECRET_FILE\n")
    try:
        secret = Path(secret_file).expanduser().read_text().strip()
    except OSError as e:
        parser.exit(2, f"load-remote: cannot read MYHARMONY_SECRET_FILE: {e.strerror}\n")

    say = partial(print, flush=True)  # in order with the bridge's progress

    async def run() -> bool:
        async with httpx.AsyncClient(base_url=url, timeout=30,
                                     headers={"Authorization": f"Bearer {secret}"}) as client:
            if args.restore:
                return await restore(client, args.remote, args.restore, bridge_command(), BACKUPS,
                                     say)
            return await load(client, args.remote, bridge_command(), BACKUPS, args.dry_run, say)
    try:
        ok = asyncio.run(run())
    except KeyboardInterrupt:
        sys.exit(130)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
