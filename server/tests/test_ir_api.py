"""Learning, importing and testing IR codes over the HTTP API, with a fake board."""

import asyncio

import httpx
import pytest
from conftest import FIX
from fake_board import FakeBoard
from test_ir_flipper import FILE
from test_ir_link import link_to, until
from test_ir_pronto import written

from myharmony.api.app import create_app
from myharmony.drivers.esp_ir import EspIrDriver
from myharmony.drivers.fake import FakeDriver
from myharmony.ir.codes import encode, split_frames

AUTH = {"Authorization": "Bearer s"}
NEC = {"protocol": "nec", "address": 4, "command": 8}
ODD = [[500, 700, 500, 300, 500, 700, 500]]


@pytest.fixture
async def board():
    async with FakeBoard() as b:
        yield b


@pytest.fixture
async def app(board, tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text((FIX / "config-basic.yaml").read_text())
    link = link_to(board)
    app = create_app(cfg, tmp_path / "s.json", "s", [FakeDriver(), EspIrDriver(link)], ir_link=link)
    async with app.router.lifespan_context(app):
        await until(lambda: link.status()["connected"])
        yield app


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t",
                                 headers=AUTH) as c:
        yield c


async def learn(client, board, press=None, device="tv", **body):
    """Ask to learn, then press the old remote's button."""
    asking = asyncio.create_task(client.post(f"/api/devices/{device}/learn", json=body))
    if press is not None:
        frames, gaps = split_frames(encode(press).intro) if isinstance(press, dict) \
            else (press, [90000] * len(press))
        await board.learning()
        board.press(frames, gaps)
    return await asking


async def mapping(client, command, device="tv"):
    r = await client.get(f"/api/devices/{device}")
    return r.json()["command_mappings"].get(command)


async def entries(client):
    return (await client.get("/api/history")).json()["entries"]


async def test_learn_a_known_format_and_undo_it(client, board):
    r = await learn(client, board, NEC, command="Netflix")
    body = r.json()
    assert r.status_code == 200 and body["status"] == "learned" and body["format"] == "nec"
    assert body["same_as"] == [] and "address" not in r.text
    assert body["revision"] == r.json()["revision"] and body["saved"]
    assert await mapping(client, "Netflix") == {"esp_ir": NEC}
    assert (await client.get("/api/devices/tv")).json()["drivers"] == ["fake", "esp_ir"]
    assert "device 'tv' changed" in (await entries(client))[0]["summary"]
    await client.post("/api/history/undo")
    assert await mapping(client, "Netflix") is None
    assert board.played == []


async def test_learning_keeps_what_other_drivers_do(client, board):
    await learn(client, board, NEC, command="VolumeUp")
    assert await mapping(client, "VolumeUp") == {"fake": {}, "esp_ir": NEC}


async def test_unknown_format_needs_two_equal_presses(client, board):
    first = (await learn(client, board, ODD, command="Odd")).json()
    assert first["status"] == "again" and await mapping(client, "Odd") is None
    near = [[round(t * 1.1) for t in ODD[0]]]
    second = (await learn(client, board, near, command="Odd")).json()
    assert second["status"] == "learned" and second["format"] == "raw"
    assert (await mapping(client, "Odd"))["esp_ir"]["intro"][:-1] == near[0]


async def test_two_different_presses_start_over(client, board):
    other = [[500, 300, 500, 700, 500, 300, 500]]
    await learn(client, board, ODD, command="Odd")
    r = (await learn(client, board, other, command="Odd")).json()
    assert r == {"status": "again", "reason": "the two presses differed"}
    assert (await learn(client, board, other, command="Odd")).json()["status"] == "learned"


async def test_first_press_of_another_command_does_not_count(client, board):
    await learn(client, board, ODD, command="Odd")
    assert (await learn(client, board, ODD, command="Other")).json()["status"] == "again"


async def test_noise_is_not_a_press(client, board):
    for _ in range(2):
        r = (await learn(client, board, [[120]], command="Odd")).json()
        assert r["status"] == "again" and "noise" in r["reason"]


async def test_nobody_presses(client, board):
    r = await learn(client, board, command="Odd", timeout_ms=1000)
    assert r.json() == {"status": "timeout"}


async def test_same_code_as_another_command(client, board):
    await learn(client, board, NEC, command="PowerOn")
    assert (await learn(client, board, NEC, command="PowerOff")).json()["same_as"] == ["PowerOn"]


async def test_existing_code_needs_replace_and_is_not_learned(client, board):
    await learn(client, board, NEC, command="Netflix")
    board.seen.clear()
    r = await client.post("/api/devices/tv/learn", json={"command": "Netflix"})
    assert r.status_code == 409 and "already has a code" in r.text and board.seen == []
    new = NEC | {"command": 9}
    r = await learn(client, board, new, command="Netflix", replace=True)
    assert r.json()["status"] == "learned" and await mapping(client, "Netflix") == {"esp_ir": new}


async def test_one_learn_at_a_time(client, board):
    first = asyncio.create_task(learn(client, board, NEC, command="A"))
    await asyncio.sleep(0)
    second = await client.post("/api/devices/tv/learn", json={"command": "B"})
    assert sorted([(await first).status_code, second.status_code]) == [200, 409]


async def test_outdated_setup_is_noticed_before_anyone_presses(client, board):
    r = await client.post("/api/devices/tv/learn", json={"command": "A"},
                          headers={"If-Match": "0" * 16})
    assert r.status_code == 409 and "ir.learn" not in board.seen


@pytest.mark.parametrize("body", [
    {}, {"command": "a b"}, {"command": ""}, {"command": "x" * 41}, {"command": 1},
    {"command": "A", "timeout_ms": 999}, {"command": "A", "timeout_ms": 20001},
    {"command": "A", "extra": 1}])
async def test_bad_learn_requests(client, board, body):
    assert (await client.post("/api/devices/tv/learn", json=body)).status_code == 422
    assert "ir.learn" not in board.seen


async def test_unknown_device(client):
    for path, body in (("learn", {"command": "A"}), ("codes", {"file": FILE}),
                       ("test", {"command": "A"})):
        assert (await client.post(f"/api/devices/nope/{path}", json=body)).status_code == 404


async def test_learning_needs_a_device(tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_text((FIX / "config-basic.yaml").read_text())
    app = create_app(cfg, tmp_path / "s.json", "s", [FakeDriver()])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t",
                                 headers=AUTH) as c:
        r = await c.post("/api/devices/tv/learn", json={"command": "A"})
    assert r.status_code == 409 and "no IR device is configured" in r.text


async def test_link_lost_while_learning(client, board):
    asking = asyncio.create_task(client.post("/api/devices/tv/learn", json={"command": "A"}))
    await board.learning()
    await board.drop()
    r = await asking
    assert r.status_code == 409 and "lost" in r.text


async def test_import_lists_names_then_stores_the_chosen_ones(client, board):
    r = await client.post("/api/devices/tv/codes", json={"file": FILE})
    assert r.status_code == 200 and "address" not in r.text
    assert r.json()["names"] == ["Power", "Menu", "CBL/SAT", "Eject", "Power off", "Odd"]
    assert r.json()["unusable"]["Xbox"] == "RC6 is not supported"
    assert await entries(client) == []
    r = await client.post("/api/devices/tv/codes", json={
        "file": FILE, "mapping": {"PowerToggle": "Power", "PowerOff": "Power off"}})
    assert r.status_code == 200 and r.json()["stored"] == ["PowerToggle", "PowerOff"]
    assert await mapping(client, "PowerToggle") == {"fake": {}, "esp_ir": NEC}
    assert [e["source"] for e in await entries(client)] == ["api", "initial"]
    assert board.played == []


async def test_codes_from_an_archive_record(client, board):
    record = [{"name": "PowerOff"} | written(encode(NEC)), {"name": "Broken", "pronto": "0000"}]
    r = await client.post("/api/devices/tv/codes", json={"commands": record})
    assert r.json() == {"names": ["PowerOff"], "unusable": {"Broken": "unreadable timings"}}
    r = await client.post("/api/devices/tv/codes",
                          json={"commands": record, "mapping": {"PowerOff": "PowerOff"}})
    assert r.status_code == 200 and r.json()["stored"] == ["PowerOff"]
    assert record[0]["pronto"][:30] not in r.text and "address" not in r.text
    assert await mapping(client, "PowerOff") == {"esp_ir": NEC}
    assert board.played == []


async def test_codes_come_from_exactly_one_source(client):
    record = [{"name": "PowerOff"} | written(encode(NEC))]
    for body in ({}, {"file": FILE, "commands": record}, {"commands": []},
                 {"commands": record * 1001}, {"commands": [{"pronto": "0000 1234"}]}):
        r = await client.post("/api/devices/tv/codes", json=body)
        assert r.status_code == 422 and "1234" not in r.text
        assert record[0]["pronto"][:30] not in r.text


async def test_import_problems_change_nothing(client):
    async def post(**body):
        return await client.post("/api/devices/tv/codes", json={"file": FILE} | body)
    r = await post(mapping={"A": "Power", "B": "Nope", "C": "Xbox"})
    assert r.status_code == 422 and "Nope" in r.text and "Xbox" in r.text
    assert (await post(mapping={"a b": "Power"})).status_code == 422
    assert (await post(mapping={})).status_code == 422
    assert (await post(file="hello")).status_code == 422
    assert await entries(client) == []
    await post(mapping={"A": "Power"})
    r = await post(mapping={"A": "Menu", "B": "Menu"})
    assert r.status_code == 409 and "A" in r.text and await mapping(client, "B") is None
    assert (await post(mapping={"A": "Menu"}, replace=True)).status_code == 200


async def test_test_plays_one_signal(client, board):
    await client.post("/api/devices/tv/codes", json={"file": FILE, "mapping": {"Extra": "Power"}})
    r = await client.post("/api/devices/tv/test", json={"command": "Extra"})
    assert r.json()["ok"] and r.json()["sent"] == ["tv.Extra"]
    assert [k for k, _ in board.played] == ["send"]


async def test_test_without_a_code(client, board):
    patch = {"drivers": ["esp_ir", "fake"], "commands": {"Later": {"esp_ir": {}}}}
    await client.patch("/api/devices/tv", json=patch)
    r = await client.post("/api/devices/tv/test", json={"command": "Later"})
    assert not r.json()["ok"] and "no code yet" in r.json()["error"] and board.played == []
    assert (await client.post("/api/devices/tv/test", json={"command": "Nope"})).status_code == 404


# ---- through Claude ---------------------------------------------------------------


@pytest.fixture
async def claude(client):
    from myharmony.mcp_server import Api, build_server
    return build_server(Api(client))


async def test_claude_learns_imports_and_tests(claude, board, tmp_path):
    from test_mcp_server import call
    seen = []

    async def ask(tool, **args):
        seen.append(await call(claude, tool, **args))
        return seen[-1]
    setup = await ask("describe_setup")
    assert setup["ir_device"]["connected"] and setup["devices"][0]["missing_codes"] == []
    asking = asyncio.create_task(ask("learn_command", device="tv", command="Netflix"))
    await board.learning()
    board.press(*split_frames(encode(NEC).intro))
    assert (await asking)["status"] == "learned"
    path = tmp_path / "x.ir"
    path.write_text(FILE)
    assert "Menu" in (await ask("import_codes", device="tv", path=str(path)))["names"]
    await ask("import_codes", device="tv", path=str(path), mapping={"Menu": "Menu", "Odd": "Odd"})
    assert (await ask("test_command", device="tv", command="Menu"))["ok"]
    await ask("undo")
    text = str(seen)
    assert not any(w in text for w in ("address", "intro", "carrier", "34542"))


async def test_claude_reads_the_setup_first(claude, board):
    from mcp.server.mcpserver.exceptions import ToolError
    from test_mcp_server import call
    with pytest.raises(ToolError, match="describe_setup"):
        await call(claude, "learn_command", device="tv", command="A")
    assert "ir.learn" not in board.seen


async def test_claude_gets_a_clear_message_for_a_bad_file(claude, tmp_path):
    from mcp.server.mcpserver.exceptions import ToolError
    from test_mcp_server import call
    with pytest.raises(ToolError, match="cannot read"):
        await call(claude, "import_codes", device="tv", path=str(tmp_path / "none.ir"))
    (tmp_path / "secret.txt").write_text("private words")
    with pytest.raises(ToolError, match="not a Flipper IR file") as e:
        await call(claude, "import_codes", device="tv", path=str(tmp_path / "secret.txt"))
    assert "private words" not in str(e.value)
    (tmp_path / "big.ir").write_text("x" * 1_000_001)
    with pytest.raises(ToolError, match="too large"):
        await call(claude, "import_codes", device="tv", path=str(tmp_path / "big.ir"))
