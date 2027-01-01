"""Loading a remote: nothing is written without a backup, nothing is claimed unchecked."""

import asyncio
import fcntl
import json
import signal
import stat
import sys
from pathlib import Path

import anyio
import httpx
import pytest
import yaml

from myharmony import loader
from myharmony.api.app import create_app
from myharmony.drivers.fake import FakeDriver
from myharmony.loader import load, restore

OURS = {"model": "Harmony 550", "skin": 41, "firmware": "2.6", "profile": "harmony-550"}
CHECKS = ["setup", "build", "describe"]
NORMAL = [*CHECKS, "identify", "backup", "backup", "same", "identify",
          "write", "backup", "same"]


class Bench:
    """A server, a stand-in bridge, a folder for backups, and what was printed."""

    def __init__(self, tmp_path, client):
        self.client, self.backups, self.lines = client, tmp_path / "backups", []
        self.file = tmp_path / "bridge.json"
        self.set(remote="what was there", remotes=[OURS], calls=[])
        self.bridge = [sys.executable, str(Path(__file__).with_name("fake_bridge.py")),
                       str(self.file)]

    def get(self):
        return json.loads(self.file.read_text())

    def set(self, **changes):
        old = self.get() if self.file.exists() else {}
        self.file.write_text(json.dumps(old | changes))

    async def load(self, **options):
        return await load(self.client, "harmony-550", self.bridge, self.backups,
                          say=self.lines.append, **options)

    async def restore(self, file):
        return await restore(self.client, "harmony-550", file, self.bridge, self.backups,
                             say=self.lines.append)

    async def status(self):
        remotes = (await self.client.get("/api/remotes")).json()["remotes"]
        return next(r for r in remotes if r["id"] == "harmony-550")["load"]["status"]

    @property
    def text(self):
        return "\n".join(self.lines)

    def files(self):
        return sorted(self.backups.glob("*.ezhex"))


@pytest.fixture
async def bench(tmp_path, basic_raw):
    n = 0
    for dev in basic_raw["devices"].values():
        dev["drivers"] = ["esp_ir"]
        for cmd in dev["commands"]:
            n += 1
            dev["commands"][cmd] = {"esp_ir": {"protocol": "nec", "address": 1, "command": n}}
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump(basic_raw, sort_keys=False))
    app = create_app(config, tmp_path / "state.json", "s", [FakeDriver()])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t",
                                 headers={"Authorization": "Bearer s"}) as client:
        yield Bench(tmp_path, client)


async def test_the_normal_order(bench):
    assert await bench.load() is True
    assert bench.get()["calls"] == NORMAL
    assert await bench.status() == "current"
    before, after = bench.files()
    assert before.read_text() == "what was there" and "fingerprint" in after.read_text()
    assert stat.S_IMODE(bench.backups.stat().st_mode) == 0o700
    assert "Watch Apple TV, Play PS5" in bench.text
    assert "Every activity: Off" in bench.text  # left out, and said
    assert str(before) in bench.text


async def test_dry_run_never_touches_the_remote(bench):
    assert await bench.load(dry_run=True) is True
    assert bench.get()["calls"] == CHECKS
    assert await bench.status() == "never" and not bench.backups.exists()


async def test_labels_that_were_shortened_are_no_difference(bench):
    bench.set(cut={"Watch Apple TV": "Watch Ap.."})
    assert await bench.load(dry_run=True) is True
    assert "“Watch Apple TV” shows as “Watch Ap..”" in bench.text


async def test_codes_that_are_equal_are_no_difference(bench):
    """A reader cannot tell two names of one code apart."""
    r = await bench.client.get("/api/config")
    raw = yaml.safe_load(r.text)
    commands = raw["devices"]["appletv"]["commands"]
    commands["Aaa"] = commands["Select"]
    raw["activities"]["watch_appletv"]["buttons"] = {"Guide": [{"device": "appletv", "command": "Aaa"}]}
    await bench.client.put("/api/config", content=yaml.safe_dump(raw))
    assert await bench.load(dry_run=True) is True


@pytest.mark.parametrize("trouble, says, calls", [
    ({"fail": {"setup": "no network"}}, "no network", ["setup"]),
    ({"fail": {"build": "too much"}}, "too much", ["setup", "build"]),
    ({"lose_button": True}, "Watch Apple TV: OK", CHECKS),
    ({"remotes": []}, "No Harmony 550 is connected", [*CHECKS, "identify"]),
    ({"remotes": [OURS, OURS]}, "2 remotes are connected", [*CHECKS, "identify"]),
    ({"remotes": [OURS | {"model": "Harmony One", "profile": None}]}, "Harmony One",
     [*CHECKS, "identify"]),
    ({"fail": {"backup": "cable"}}, "cable", [*CHECKS, "identify", "backup"]),
    ({"empty_backup": True}, "empty", [*CHECKS, "identify", "backup"]),
    ({"flaky_backup": True}, "twice", [*CHECKS, "identify", "backup", "backup", "same"])])
async def test_nothing_is_written_when_something_is_wrong(bench, trouble, says, calls):
    bench.set(**trouble)
    assert await bench.load() is False
    assert bench.get()["calls"] == calls
    assert says in bench.text and "Nothing was written" in bench.text
    assert await bench.status() == "never"


@pytest.mark.parametrize("trouble", [{"fail": {"write": "it stopped"}}, {"bad_write": True},
                                     {"no_object": "write"}])
async def test_a_write_that_went_wrong_says_how_to_go_back(bench, trouble):
    bench.set(**trouble)
    assert await bench.load() is False
    assert await bench.status() == "unknown"  # it may hold anything now
    assert f"tools/load-remote harmony-550 --restore {bench.files()[0]}" in bench.text


async def test_server_gone_after_a_good_write(bench):
    real = bench.client.request

    async def request(method, url, **kw):
        if str(url).endswith("/loaded"):
            raise httpx.ConnectError("gone")
        return await real(method, url, **kw)
    bench.client.request = request
    assert await bench.load() is True
    assert "The remote is fine" in bench.text and "status" in bench.text


async def test_server_problems_before(bench):
    for headers, says in (({"Authorization": "Bearer wrong"}, "secret"), (None, "Cannot reach")):
        bench.lines.clear()
        if headers:
            bench.client.headers.update(headers)
        else:
            async def gone(*_, **__):
                raise httpx.ConnectError("gone")
            bench.client.request = gone
        assert await bench.load() is False
        assert says in bench.text and bench.get()["calls"] == []


async def test_restore_reports_what_the_backup_was(bench):
    await bench.load()
    original, loaded = bench.files()
    await bench.client.patch("/api/activities/play_ps5", json={"short_name": "Games"})
    await bench.load()
    assert await bench.restore(original) is True
    assert bench.get()["remote"] == "what was there" and await bench.status() == "unknown"
    assert await bench.restore(loaded) is True
    assert await bench.status() == "changed"  # the first setup, and "Games" came later
    bench.set(calls=[])
    assert await bench.restore(bench.backups / "none.ezhex") is False
    assert bench.get()["calls"] == []


async def test_a_backup_of_a_known_setup_is_recognized(bench):
    await bench.load()
    await bench.load()
    third = bench.files()[2]  # taken before the second load: what the first one wrote
    assert await bench.restore(third) is True and await bench.status() == "current"


async def test_nothing_printed_or_noted_contains_codes(bench):
    await bench.load()
    notes = "".join(f.read_text() for f in bench.backups.glob("*.json"))
    for text in (bench.text, notes):
        assert not any(word in text for word in ("4500", '"nec"', "'nec'", "intro"))


async def test_ctrl_c_during_a_write_does_not_stop_it(bench):
    bench.set(slow_write=1.0)
    task = asyncio.create_task(bench.load())
    while not any("Writing" in line for line in bench.lines):
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.3)
    task.cancel()  # what asyncio.run does on Ctrl-C
    assert await task is True
    assert "leave the remote connected" in bench.text and await bench.status() == "current"


@pytest.mark.parametrize("stop_at, finished", [("backup", False), ("check", True)])
async def test_ctrl_c_before_and_after_the_write(bench, stop_at, finished):
    """Before: nothing is written. After: the check still runs, so the answer is known."""
    bench.set(slow_backup=0.5)
    task = asyncio.create_task(bench.load())
    wanted = len(NORMAL) - 1 if finished else NORMAL.index("identify") + 1
    while len(bench.get()["calls"]) < wanted:
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.2)
    task.cancel()
    if finished:
        assert await task is True and await bench.status() == "current"
    else:
        with pytest.raises(asyncio.CancelledError):
            await task
        assert "Nothing was written" in bench.text and "write" not in bench.get()["calls"]


async def test_unknown_remotes(bench):
    for remote_id in ("nope", "harmony-smart-control"):
        bench.lines.clear()
        assert await load(bench.client, remote_id, bench.bridge, bench.backups,
                          say=bench.lines.append) is False
        assert remote_id in bench.text or "cannot be loaded" in bench.text


async def test_a_setup_without_activities_is_not_loaded(bench):
    await bench.client.patch("/api/remotes/harmony-550", json={"activities": []})
    assert await bench.load() is False
    assert "no activities" in bench.text and bench.get()["calls"] == []


async def test_a_remote_exchanged_after_the_backup_is_not_written(bench):
    for later in ([], [OURS, OURS]):
        bench.lines.clear()
        bench.set(calls=[], remotes=[OURS], remotes_after_backup=later)
        assert await bench.load() is False
        assert "write" not in bench.get()["calls"] and await bench.status() == "never"
        assert "Nothing was written" in bench.text


async def test_a_problem_of_our_own_after_the_write_still_says_how_to_go_back(bench, monkeypatch):
    real, calls = loader._new_backup, []

    def full(*args):
        calls.append(args)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(*args)
    monkeypatch.setattr(loader, "_new_backup", full)
    assert await bench.load() is False
    assert "disk full" in bench.text and "--restore" in bench.text
    assert "Nothing was written" not in bench.text and await bench.status() == "unknown"


async def test_two_loads_at_once(bench):
    bench.backups.mkdir()
    with (bench.backups / ".lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert await bench.load() is False
    assert "Another load" in bench.text and "Nothing was written" in bench.text
    assert bench.get()["calls"] == CHECKS
    assert await bench.load() is True


async def writing(bench):
    async with asyncio.timeout(10):
        while "Writing" not in bench.text:
            await asyncio.sleep(0.02)
    await asyncio.sleep(0.2)


@pytest.mark.parametrize("good", [True, False])
async def test_cancelled_again_and_again_while_writing(bench, good):
    """As the MCP server does it: the cancellation comes back at every wait."""
    bench.set(slow_write=0.5, bad_write=not good)
    async with anyio.create_task_group() as group:
        group.start_soon(bench.load)
        await writing(bench)
        group.cancel_scope.cancel()
        with anyio.CancelScope(shield=True):
            while len(bench.get()["calls"]) < len(NORMAL):
                await asyncio.sleep(0.02)
    assert bench.get()["calls"] == NORMAL
    assert "Nothing was written" not in bench.text
    assert await bench.status() == ("current" if good else "unknown")


@pytest.mark.parametrize("good", [True, False])
async def test_cancelled_while_the_server_is_told(bench, good):
    bench.set(bad_write=not good)
    real, telling = bench.client.request, asyncio.Event()

    async def request(method, url, **kw):
        if str(url).endswith("/loaded"):
            telling.set()
            await asyncio.sleep(0.3)
        return await real(method, url, **kw)
    bench.client.request = request
    task = asyncio.create_task(bench.load())
    await telling.wait()
    task.cancel()
    await asyncio.sleep(0.05)
    task.cancel()
    assert await task is good
    assert "Nothing was written" not in bench.text
    assert await bench.status() == ("current" if good else "unknown")


CTRL_C = """
import asyncio, sys
from pathlib import Path
import httpx
from myharmony.api.app import create_app
from myharmony.loader import load
folder = Path(sys.argv[1])

async def main():
    app = create_app(folder / "config.yaml", folder / "state.json", "s", [])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t",
                                 headers={"Authorization": "Bearer s"}) as client:
        return await load(client, "harmony-550", sys.argv[2:], folder / "backups",
                          say=lambda line: print(line, flush=True))

print("RESULT", asyncio.run(main()))
"""


async def test_pressing_ctrl_c_three_times_while_writing(bench, tmp_path):
    bench.set(slow_write=1.5)
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", CTRL_C, str(tmp_path), *bench.bridge,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out = b""
    try:
        async with asyncio.timeout(20):
            while b"Writing" not in out:
                out += await process.stdout.readline()
            for _ in range(3):
                await asyncio.sleep(0.2)
                process.send_signal(signal.SIGINT)
            while len(out) < 100_000 and (line := await process.stdout.readline()):
                out += line
    finally:
        if process.returncode is None:
            process.kill()
    text = out.decode()
    assert "RESULT True" in text and "identical" in text
    assert text.count("leave the remote connected") == 1
    assert bench.get()["calls"] == NORMAL
