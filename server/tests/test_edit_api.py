import json

import httpx
import pytest
from conftest import FIX

from myharmony.api.app import create_app
from myharmony.config.history import History
from myharmony.config.store import load_config
from myharmony.drivers.fake import FakeDriver

SECRET = "s3cret"
AUTH = {"Authorization": f"Bearer {SECRET}"}


@pytest.fixture
def paths(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text((FIX / "config-basic.yaml").read_text().replace("warmup_ms: 3000", "warmup_ms: 0"))
    return cfg, tmp_path / "state.json"


@pytest.fixture
def driver():
    return FakeDriver()


def make_client(paths, driver) -> httpx.AsyncClient:
    app = create_app(paths[0], paths[1], SECRET, [driver])
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t",
                             headers=AUTH)


@pytest.fixture
async def client(paths, driver):
    async with make_client(paths, driver) as c:
        yield c


async def set_name(client, name, **headers):
    text = (await client.get("/api/config")).text
    new = text.replace("name: Watch Apple TV", f"name: {name}") if "Watch Apple TV" in text \
        else text.replace(f"name: {current_name(text)}", f"name: {name}")
    r = await client.put("/api/config", content=new, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def current_name(text: str) -> str:
    import yaml
    return yaml.safe_load(text)["activities"]["watch_appletv"]["name"]


async def name_now(client) -> str:
    return current_name((await client.get("/api/config")).text)


async def history(client) -> list[dict]:
    return (await client.get("/api/history")).json()["entries"]


# ---- history and undo ----------------------------------------------------

async def test_saves_are_recorded_with_source(client):
    await set_name(client, "X", **{"X-Myharmony-Source": "mcp"})
    await set_name(client, "Y", **{"X-Myharmony-Source": "hacker"})
    entries = await history(client)
    assert [e["source"] for e in entries] == ["api", "mcp", "initial"]
    assert entries[0]["current"] is True and entries[1]["current"] is False
    assert entries[0]["summary"] == "activity 'watch_appletv' changed (name)"


async def test_history_entry_yaml(client):
    await set_name(client, "X")
    r = await client.get("/api/history/1")
    assert r.status_code == 200 and "Watch Apple TV" in r.text
    assert (await client.get("/api/history/99")).status_code == 404


async def test_undo_twice_walks_back(client):
    await set_name(client, "X")
    await set_name(client, "Y")
    r = await client.post("/api/history/undo")
    assert r.status_code == 200 and r.json()["summary"].startswith("undid: ")
    assert await name_now(client) == "X"
    await client.post("/api/history/undo")
    assert await name_now(client) == "Watch Apple TV"


async def test_undo_nothing_left_is_409(client):
    assert (await client.post("/api/history/undo")).status_code == 409
    await set_name(client, "X")
    assert (await client.post("/api/history/undo")).status_code == 200
    r = await client.post("/api/history/undo")
    assert r.status_code == 409 and r.json()["detail"] == "nothing to undo"


async def test_undo_dry_run_changes_nothing(client):
    await set_name(client, "X")
    r = await client.post("/api/history/undo?dry_run=true")
    assert r.status_code == 200 and r.json()["saved"] is False
    assert await name_now(client) == "X"
    assert len(await history(client)) == 2


async def test_restore_creates_new_entry(client):
    await set_name(client, "X")
    await set_name(client, "Y")
    r = await client.post("/api/history/1/restore")
    assert r.status_code == 200 and r.json()["summary"].startswith("restored version from ")
    assert await name_now(client) == "Watch Apple TV"
    entries = await history(client)
    assert len(entries) == 4 and entries[0]["source"] == "restore"


async def test_restore_honours_if_match(client):
    await set_name(client, "X")
    r = await client.post("/api/history/1/restore", headers={"If-Match": "0" * 16})
    assert r.status_code == 409


async def test_undo_to_identical_content_still_advances(paths, driver):
    # history whose last two entries hold the same setup (e.g. a hand-edited file)
    cfg = load_config(paths[0])
    h = History(paths[0].parent / (paths[0].name + ".history"))
    h.record(cfg, summary="first", source="api")
    h.record(cfg, summary="same again", source="api")
    async with make_client(paths, driver) as c:
        r = await c.post("/api/history/undo")
        assert r.status_code == 200
        assert (await history(c))[0]["undoes"] == 2
        assert (await c.post("/api/history/undo")).status_code == 409


async def test_import_apply_is_recorded(client):
    hub = json.loads((FIX / "hub-config-small.json").read_text())
    r = await client.post("/api/import/harmony?apply=true", json=hub)
    assert r.status_code == 200 and "config" in r.json()
    entries = await history(client)
    assert entries[0]["source"] == "import"
    assert entries[0]["summary"] == "imported Harmony setup"


async def test_dry_run_records_nothing(client):
    text = (await client.get("/api/config")).text
    r = await client.put("/api/config?dry_run=true",
                         content=text.replace("Watch Apple TV", "X"))
    assert r.status_code == 200 and r.json()["saved"] is False
    assert await history(client) == []
    assert await name_now(client) == "Watch Apple TV"


async def test_history_write_failure_does_not_block_save(paths, driver):
    (paths[0].parent / (paths[0].name + ".history")).write_text("not a directory")
    async with make_client(paths, driver) as c:
        body = await set_name(c, "X")
        assert body["saved"] is True and body["history_error"]
        assert await name_now(c) == "X"
