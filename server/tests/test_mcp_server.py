import json
import sys
from pathlib import Path

import httpx
import pytest
from conftest import FIX
from mcp.server.mcpserver.exceptions import ToolError

from myharmony.api.app import create_app
from myharmony.drivers.fake import FakeDriver
from myharmony.mcp_server import Api, build_server, main

SECRET = "s3cret-for-tests"

NETFLIX_DEVICES = {"tv": {"power": "on", "input": "HDMI2"},
                   "avr": {"power": "on", "input": "MediaPlayer"},
                   "appletv": {"power": "on"}}
NETFLIX_ROLES = {"volume": "avr", "navigation": "appletv", "transport": "appletv"}


@pytest.fixture
def app(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text((FIX / "config-basic.yaml").read_text().replace("warmup_ms: 3000", "warmup_ms: 0"))
    return create_app(cfg, tmp_path / "state.json", SECRET, [FakeDriver()])


def http(app, secret=SECRET) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t",
                             headers={"Authorization": f"Bearer {secret}",
                                      "X-Myharmony-Source": "mcp"})


@pytest.fixture
async def server(app):
    async with http(app) as client:
        yield build_server(Api(client))


async def call(server, tool, **args):
    result = await server.call_tool(tool, args)
    if result.structured_content is not None:
        return result.structured_content.get("result", result.structured_content)
    return json.loads(result.content[0].text)


async def test_tools_listed(server):
    names = {t.name for t in await server.list_tools()}
    assert names == {"describe_setup", "get_activity", "save_activity", "delete_activity",
                     "save_device", "set_global_button", "set_off_steps", "check", "history",
                     "undo", "restore", "start_activity", "press_button", "learn_command",
                     "find_models", "import_codes", "test_command", "save_remote",
                     "load_remote", "use_denon_network"}
    tools = {t.name: t for t in await server.list_tools()}
    assert tools["start_activity"].description.startswith("Controls real devices")
    assert tools["describe_setup"].annotations.read_only_hint is True


async def test_describe_setup_has_no_payloads_and_reports_simulate(server):
    setup = await call(server, "describe_setup")
    assert setup["simulate"] is False and len(setup["revision"]) == 16
    assert {d["id"] for d in setup["devices"]} == {"tv", "avr", "appletv", "ps5"}
    assert "command_mappings" not in json.dumps(setup)
    assert "volume" in setup["roles"] and "Mute" in setup["buttons"]


async def test_create_netflix_activity(server, app):
    await call(server, "describe_setup")
    result = await call(server, "save_activity", mode="create", name="Netflix",
                        devices=NETFLIX_DEVICES, roles=NETFLIX_ROLES)
    assert result["id"] == "netflix" and result["summary"] == "activity 'netflix' added"
    async with http(app) as c:
        entries = (await c.get("/api/history")).json()["entries"]
    assert entries[0]["source"] == "mcp"


async def test_create_existing_name_reports_conflict(server):
    await call(server, "describe_setup")
    with pytest.raises(ToolError, match="already exists"):
        await call(server, "save_activity", mode="create", name="Watch Apple TV",
                   id="watch_appletv", devices=NETFLIX_DEVICES)


async def test_update_sends_if_match_and_conflict_is_explained(server, app):
    await call(server, "describe_setup")
    async with http(app) as c:  # someone else saves meanwhile
        r = await c.patch("/api/activities/play_ps5", json={"name": "Games"})
        assert r.status_code == 200
    with pytest.raises(ToolError, match="changed since I last read it"):
        await call(server, "save_activity", mode="update", id="watch_appletv", name="TV")
    await call(server, "describe_setup")
    result = await call(server, "save_activity", mode="update", id="watch_appletv", name="TV")
    assert result["saved"] is True


async def test_update_needs_id(server):
    with pytest.raises(ToolError, match="id"):
        await call(server, "save_activity", mode="update", name="TV")


async def test_invalid_change_lists_problems(server):
    await call(server, "describe_setup")
    with pytest.raises(ToolError, match="unknown device 'nope'"):
        await call(server, "save_activity", mode="update", id="watch_appletv",
                   name="Watch Apple TV", roles={"volume": "nope"})


async def test_undo_tool(server):
    await call(server, "describe_setup")
    await call(server, "save_activity", mode="update", id="watch_appletv", name="TV")
    result = await call(server, "undo")
    assert result["summary"].startswith("undid: ")
    activity = await call(server, "get_activity", id="watch_appletv")
    assert activity["activity"]["name"] == "Watch Apple TV"
    with pytest.raises(ToolError, match="nothing to undo"):
        await call(server, "undo")


async def test_dry_run_saves_nothing(server):
    await call(server, "describe_setup")
    result = await call(server, "delete_activity", id="play_ps5", dry_run=True)
    assert result["saved"] is False
    assert (await call(server, "get_activity", id="play_ps5"))["id"] == "play_ps5"


async def test_save_device_has_no_commands_parameter(server):
    tools = {t.name: t for t in await server.list_tools()}
    assert "commands" not in tools["save_device"].input_schema["properties"]
    await call(server, "describe_setup")
    result = await call(server, "save_device", id="avr",
                        power={"on": "PowerOn", "off": "PowerOff", "warmup_ms": 100})
    assert result["summary"] == "device 'avr' changed (power)"


async def test_wrong_secret_message_has_no_secret(app):
    async with http(app, secret="not-the-secret") as client:
        server = build_server(Api(client))
        with pytest.raises(ToolError) as e:
            await call(server, "describe_setup")
    assert "MYHARMONY_SECRET_FILE" in str(e.value)
    assert "not-the-secret" not in str(e.value) and SECRET not in str(e.value)


async def test_unreachable_server_is_explained():
    async with httpx.AsyncClient(base_url="http://127.0.0.1:9") as client:
        server = build_server(Api(client))
        with pytest.raises(ToolError, match="MYHARMONY_URL"):
            await call(server, "history")


def test_main_without_env_exits_2(monkeypatch, capsys):
    monkeypatch.delenv("MYHARMONY_URL", raising=False)
    monkeypatch.delenv("MYHARMONY_SECRET_FILE", raising=False)
    with pytest.raises(SystemExit) as e:
        main()
    assert e.value.code == 2
    assert "MYHARMONY_URL" in capsys.readouterr().err


async def test_retry_after_conflict_is_not_last_write_wins(server, app):
    await call(server, "describe_setup")
    async with http(app) as c:
        assert (await c.patch("/api/activities/play_ps5", json={"name": "Games"})).status_code == 200
    with pytest.raises(ToolError, match="changed since I last read it"):
        await call(server, "save_activity", mode="update", id="watch_appletv", name="TV")
    with pytest.raises(ToolError, match="describe_setup"):
        await call(server, "save_activity", mode="update", id="watch_appletv", name="TV")
    act = await call(server, "get_activity", id="watch_appletv")
    assert act["activity"]["name"] == "Watch Apple TV"


async def test_reading_one_activity_does_not_adopt_other_changes(server, app):
    await call(server, "describe_setup")
    async with http(app) as c:
        assert (await c.patch("/api/activities/play_ps5", json={"name": "Games"})).status_code == 200
    await call(server, "get_activity", id="watch_appletv")
    with pytest.raises(ToolError, match="changed since I last read it"):
        await call(server, "save_device", id="avr", name="Receiver")


async def test_write_before_reading_the_setup_is_refused(server):
    with pytest.raises(ToolError, match="describe_setup"):
        await call(server, "undo")


async def test_revision_comes_from_the_body_not_the_etag_header(app):
    # a proxy may rewrite ETags (e.g. weak W/"..."); the MCP must not depend on them
    async def weaken(response):
        if "etag" in response.headers:
            response.headers["etag"] = f'W/"{response.headers["etag"]}-gzip"'
    async with http(app) as client:
        client.event_hooks["response"].append(weaken)
        server = build_server(Api(client))
        await call(server, "describe_setup")
        result = await call(server, "save_activity", mode="update", id="watch_appletv", name="TV")
        assert result["saved"] is True


async def test_codes_by_brand_and_model(app):
    from test_archive import FILES, served
    from test_ir_pronto import written

    from myharmony.ir.codes import encode
    record = {"Name": "Off"} | written(encode({"protocol": "nec", "address": 4, "command": 8}))
    files = FILES | {"codesets/abc.json.gz": {"abcdef0123456789": [record]}}
    async with http(app) as client:
        claude = build_server(Api(client), served(files))
        await call(claude, "describe_setup")
        assert (await call(claude, "find_models", manufacturer="acme", text="tv-100"))["models"][0] \
            == "TV-100"
        source = {"device": "tv", "manufacturer": "Acme", "model": "TV-100"}
        assert (await call(claude, "import_codes", **source))["names"] == ["Off"]
        r = await call(claude, "import_codes", **source, mapping={"PowerOff": "Off"})
        assert r["stored"] == ["PowerOff"]
        assert "0156" not in json.dumps(r) and "address" not in json.dumps(r)
        for bad in ({"path": "x.ir"} | source, {"device": "tv"}, {"device": "tv", "model": "x"}):
            with pytest.raises(ToolError, match="give either"):
                await call(claude, "import_codes", **bad)
        with pytest.raises(ToolError, match="no brand"):
            await call(claude, "find_models", manufacturer="qqqq", text="x")


async def test_screen_and_short_name(server):
    await call(server, "describe_setup")
    screen = [{"label": "Game", "steps": [{"device": "avr", "command": "InputGame"}]}]
    r = await call(server, "save_activity", mode="update", id="play_ps5", name="Play PS5",
                   short_name="PS5", screen=screen)
    assert r["summary"] == "activity 'play_ps5' changed (short_name, screen)"
    got = (await call(server, "get_activity", id="play_ps5"))["activity"]
    assert got["short_name"] == "PS5" and got["screen"][0]["label"] == "Game"


async def test_remotes_are_described_and_their_activities_saved(server):
    setup = await call(server, "describe_setup")
    remote = next(r for r in setup["remotes"] if r["id"] == "harmony-550")
    assert remote["load"]["status"] == "never" and remote["screen_characters"] == 9
    result = await call(server, "save_remote", id="harmony-550", activities=["play_ps5"])
    assert result["revision"] != setup["revision"]
    setup = await call(server, "describe_setup")
    assert next(r for r in setup["remotes"] if r["id"] == "harmony-550")["activities"] == ["play_ps5"]


async def test_load_remote_returns_only_what_was_said(app, tmp_path):
    state = tmp_path / "bridge.json"
    state.write_text(json.dumps({"remote": "old", "calls": [], "remotes": [
        {"model": "Harmony 550", "skin": 41, "firmware": "2.6", "profile": "harmony-550"}]}))
    bridge = [sys.executable, str(Path(__file__).with_name("fake_bridge.py")), str(state)]
    async with http(app) as client:
        server = build_server(Api(client), bridge=bridge, backups=tmp_path / "b")
        result = await call(server, "load_remote", id="harmony-550", dry_run=True)
        assert result.keys() == {"ok", "said"} and result["ok"]
        assert "write" not in json.loads(state.read_text())["calls"]
        result = await call(server, "load_remote", id="harmony-550")
        assert result["ok"] and "identical" in result["said"][-1]
        tools = {t.name: t for t in await server.list_tools()}
    assert tools["load_remote"].annotations == tools["press_button"].annotations


async def test_a_slow_start_is_not_called_unreachable():
    seen = []

    def slow(request):
        seen.append(request.extensions["timeout"]["read"])
        raise httpx.ReadTimeout("slow", request=request)
    async with httpx.AsyncClient(transport=httpx.MockTransport(slow), base_url="http://t",
                                 timeout=30) as client:
        server = build_server(Api(client))
        for tool, args in (("start_activity", {"id": "a"}), ("press_button", {"name": "Mute"})):
            with pytest.raises(ToolError, match="may still be working") as e:
                await call(server, tool, **args)
            assert "Cannot reach" not in str(e.value)
    assert min(seen) >= 300
