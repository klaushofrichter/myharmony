"""Remotes, their drawings, screen entries and what buttons do, over the HTTP API."""

import httpx
import pytest
import yaml
from conftest import FIX

from myharmony.api.app import create_app
from myharmony.drivers.fake import FakeDriver

AUTH = {"Authorization": "Bearer s"}
GAME = {"label": "Game", "steps": [{"device": "avr", "command": "InputGame"}]}
TWICE = {"label": "Loud", "steps": [{"device": "avr", "command": "VolumeUp"}, {"delay_ms": 10},
                                    {"device": "avr", "command": "VolumeUp"}]}


@pytest.fixture
def driver():
    return FakeDriver()


@pytest.fixture
def app(tmp_path, driver):
    raw = yaml.safe_load((FIX / "config-basic.yaml").read_text())
    raw["devices"]["avr"]["power"]["warmup_ms"] = 0
    raw["activities"]["play_ps5"] |= {"short_name": "PS5", "screen": [GAME, TWICE]}
    cfg = tmp_path / "config.yaml"
    cfg.write_text(yaml.safe_dump(raw, sort_keys=False))
    return create_app(cfg, tmp_path / "s.json", "s", [driver])


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t",
                                 headers=AUTH) as c:
        yield c


async def remote(client, remote_id="harmony-550"):
    found = (await client.get("/api/remotes")).json()["remotes"]
    return next(r for r in found if r["id"] == remote_id)


async def test_login_is_needed(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        for method, path in (("GET", "remotes"), ("GET", "remotes/harmony-550/drawing"),
                             ("PATCH", "remotes/harmony-550"), ("POST", "screen/0"),
                             ("GET", "activities/play_ps5/buttons")):
            assert (await c.request(method, f"/api/{path}")).status_code == 401


async def test_remotes_are_listed(client):
    r = await remote(client)
    assert r["schema"] == 1 and r["screen"]["chars"] == 9
    assert r["activities"] == ["watch_appletv", "play_ps5"]
    assert r["buttons"][0].keys() == {"key", "function", "label"}
    assert (await remote(client, "harmony-smart-control"))["screen"] is None


async def test_drawing(client):
    r = await client.get("/api/remotes/harmony-550/drawing")
    assert r.headers["content-type"] == "image/svg+xml" and r.text.startswith("<svg")
    assert "default-src 'none'" in r.headers["content-security-policy"]
    for bad in ("nope", "..", "%2e%2e%2fx"):
        assert (await client.get(f"/api/remotes/{bad}/drawing")).status_code == 404


async def test_choosing_a_remotes_activities(client):
    path = "/api/remotes/harmony-550"
    r = await client.patch(path, json={"activities": ["play_ps5"]})
    assert r.status_code == 200 and r.json()["summary"] == "remote 'harmony-550' added"
    assert (await remote(client))["activities"] == ["play_ps5"]
    await client.patch(path, json={"activities": ["play_ps5", "watch_appletv"]})
    assert (await remote(client))["activities"] == ["play_ps5", "watch_appletv"]
    stale = await client.patch(path, json={"activities": []}, headers={"If-Match": "0" * 16})
    assert stale.status_code == 409
    await client.patch(path, json={"activities": None})
    assert (await remote(client))["activities"] == ["watch_appletv", "play_ps5"]
    for body in ({"activities": ["no"]}, {"activities": "x"}, {"other": 1}, {}):
        assert (await client.patch(path, json=body)).status_code == 422
    assert (await client.patch("/api/remotes/nope", json={"activities": []})).status_code == 404


async def test_where_a_buttons_function_comes_from(client):
    await client.patch("/api/activities/watch_appletv",
                       json={"buttons": {"Red": GAME["steps"]}})
    data = (await client.get("/api/activities/watch_appletv/buttons")).json()
    b = data["buttons"]
    assert (b["Red"]["source"], b["Red"]["does"]) == ("own", "avr: InputGame")
    assert (b["VolumeUp"]["source"], b["VolumeUp"]["role"]) == ("role", "volume")
    assert (b["Off"]["source"], b["Off"]["target"], b["Off"]["does"]) == (
        "global", "off", "→ all off")
    assert b["A"] == {"source": "none", "role": None, "steps": [], "target": None,
                      "default": [], "does": None}
    assert data["revision"] == (await client.get("/api/activities")).json()["revision"]
    assert (await client.get("/api/activities/nope/buttons")).status_code == 404


async def test_screen_entries_of_the_running_activity(client, driver):
    info = (await client.get("/api/remote")).json()
    assert info["screen"] == []
    assert [a["short_name"] for a in info["activities"]] == [None, "PS5"]
    await client.post("/api/activities/play_ps5/start")
    info = (await client.get("/api/remote")).json()
    assert info["screen"][0] == {"label": "Game", "does": "avr: InputGame"}
    driver.calls.clear()
    r = await client.post("/api/screen/1", json={"activity": "play_ps5", "label": "Loud"})
    assert r.json()["ok"] and r.json()["sent"] == ["avr.VolumeUp", "avr.VolumeUp"]


async def test_a_late_tap_on_the_screen_sends_nothing(client, driver):
    tap = {"activity": "play_ps5", "label": "Game"}

    async def refused(index=0):
        driver.calls.clear()
        r = await client.post(f"/api/screen/{index}", json=tap)
        assert r.status_code == 409 and "screen has changed" in r.json()["detail"]
        assert driver.calls == []
    await refused()  # nothing is running
    await client.post("/api/activities/play_ps5/start")
    await refused(1)
    await refused(7)
    await refused(-1)
    await client.patch("/api/activities/play_ps5", json={"screen": [TWICE, GAME]})
    await refused()
    await client.post("/api/activities/watch_appletv/start")
    await refused(1)
    await client.delete("/api/activities/play_ps5")
    await refused(1)
    assert (await client.post("/api/screen/0", json={})).status_code == 422


async def test_check_names_labels_too_long_for_a_chosen_remote(client):
    long = GAME | {"label": "Picture mode"}
    await client.patch("/api/activities/play_ps5", json={"screen": [long]})
    assert "Picture mode" not in str((await client.get("/api/check")).json()["warnings"])
    await client.patch("/api/remotes/harmony-550", json={"activities": ["play_ps5"]})
    warnings = (await client.get("/api/check")).json()["warnings"]
    assert "Play PS5: 'Picture mode' is cut on the Harmony 550 (9 characters fit)" in warnings
    await client.patch("/api/remotes/harmony-550", json={"activities": ["watch_appletv"]})
    warnings = (await client.get("/api/check")).json()["warnings"]
    assert "Watch Apple TV: 'Watch Apple TV' is cut on the Harmony 550 (9 characters fit)" \
        in warnings and not any("Picture mode" in w for w in warnings)


async def test_loading_is_reported_and_remembered(client, tmp_path):
    path = "/api/remotes/harmony-550"
    assert (await remote(client))["load"]["status"] == "never"
    assert (await remote(client, "harmony-smart-control"))["load"] is None
    made = (await client.get(f"{path}/export")).json()
    body = {k: made[k] for k in ("fingerprint", "parts", "names")}
    r = await client.post(f"{path}/loaded", json=body)
    assert r.status_code == 200 and r.json()["status"] == "current" and r.json()["at"]
    await client.patch("/api/activities/play_ps5", json={"short_name": "Games"})
    load = (await remote(client))["load"]
    assert load["status"] == "changed" and load["differs"] == ["Games"]
    text = (tmp_path / "s.json").read_text()
    assert made["fingerprint"] in text and "intro" not in text
    r = await client.post(f"{path}/loaded", json={"fingerprint": None})
    assert r.json()["status"] == "unknown"


async def test_remotes_that_cannot_be_loaded(client):
    for remote_id, status in (("harmony-smart-control", 422), ("nope", 404)):
        assert (await client.get(f"/api/remotes/{remote_id}/export")).status_code == status
        r = await client.post(f"/api/remotes/{remote_id}/loaded", json={"fingerprint": None})
        assert r.status_code == status
    for bad in ({}, {"fingerprint": "x", "extra": 1}, {"fingerprint": "x" * 1000}):
        r = await client.post("/api/remotes/harmony-550/loaded", json=bad)
        assert r.status_code == 422


async def test_already_running(client, driver):
    assert (await client.get("/api/remote")).json()["loaded_at"] is None
    r = await client.post("/api/remotes/harmony-550/loaded", json={"fingerprint": None})
    assert (await client.get("/api/remote")).json()["loaded_at"] == r.json()["at"]
    r = await client.post("/api/activities/play_ps5/assume")
    assert r.json()["ok"] and driver.calls == []
    assert (await client.get("/api/remote")).json()["current"] == "play_ps5"
    for unknown in ("nope", "off"):
        assert (await client.post(f"/api/activities/{unknown}/assume")).status_code == 404
