import json

import httpx
import pytest
from conftest import FIX, esp_only

from myharmony.api.app import create_app
from myharmony.config.store import save_config
from myharmony.drivers.fake import FakeDriver
from myharmony.engine.executor import HISTORY_SIZE

SECRET = "s3cret"


@pytest.fixture
def paths(tmp_path):
    cfg = tmp_path / "config.yaml"
    # no warm-up delay: API tests check routing, not timing
    cfg.write_text((FIX / "config-basic.yaml").read_text().replace("warmup_ms: 3000", "warmup_ms: 0"))
    return cfg, tmp_path / "state.json"


@pytest.fixture
def driver():
    return FakeDriver()


@pytest.fixture
async def client(paths, driver):
    async with _client(create_app(paths[0], paths[1], SECRET, [driver])) as c:
        yield c


def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


AUTH = {"Authorization": f"Bearer {SECRET}"}


async def test_healthz_no_auth(client):
    r = await client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True}


async def test_requires_auth(client):
    assert (await client.get("/api/activities")).status_code == 401
    assert (await client.get("/api/activities",
                             headers={"Authorization": "Bearer nope"})).status_code == 401


async def test_login_sets_cookie_and_wrong_secret_401(client):
    assert (await client.post("/api/login", json={"secret": "nope"})).status_code == 401
    r = await client.post("/api/login", json={"secret": SECRET})
    assert r.status_code == 204 and "mh_session" in r.cookies
    assert (await client.get("/api/activities")).status_code == 200


async def test_bearer_token_works(client):
    r = await client.get("/api/activities", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert [a["id"] for a in body["activities"]] == ["watch_appletv", "play_ps5"]
    assert body["current"] is None


async def test_start_activity_and_state(client, driver):
    r = await client.post("/api/activities/play_ps5/start", headers=AUTH)
    assert r.status_code == 200 and r.json()["ok"] is True
    st = (await client.get("/api/state", headers=AUTH)).json()
    assert st["current_activity"] == "play_ps5"
    assert st["devices"]["avr"]["input"] == "Game"
    r = await client.post("/api/activities/off/start", headers=AUTH)
    assert (await client.get("/api/state", headers=AUTH)).json()["current_activity"] is None


async def test_unknown_activity_404(client):
    assert (await client.post("/api/activities/nope/start", headers=AUTH)).status_code == 404


async def test_button_press_routes_volume(client, driver):
    await client.post("/api/activities/watch_appletv/start", headers=AUTH)
    driver.calls.clear()
    r = await client.post("/api/buttons/VolumeUp", headers=AUTH, json={"event": "press"})
    assert r.json()["sent"] == ["avr.VolumeUp"]
    assert (await client.post("/api/buttons/Purple", headers=AUTH)).status_code == 404


async def test_button_down_up(client, driver):
    await client.post("/api/activities/watch_appletv/start", headers=AUTH)
    driver.calls.clear()
    await client.post("/api/buttons/VolumeUp", headers=AUTH, json={"event": "down"})
    await client.post("/api/buttons/VolumeUp", headers=AUTH, json={"event": "up"})
    assert ("send", "avr", "VolumeUp") in driver.calls


async def test_put_invalid_config_422_keeps_old(client):
    old = (await client.get("/api/config", headers=AUTH)).text
    bad = old.replace("input: Game", "input: Phono")
    r = await client.put("/api/config", headers=AUTH, content=bad)
    assert r.status_code == 422 and "unknown input 'Phono'" in r.json()["detail"]
    assert (await client.get("/api/config", headers=AUTH)).text == old


async def test_put_config_applies(client, paths):
    old = (await client.get("/api/config", headers=AUTH)).text
    new = old.replace("name: Play PS5", "name: Play Games")
    assert (await client.put("/api/config", headers=AUTH, content=new)).status_code == 200
    acts = (await client.get("/api/activities", headers=AUTH)).json()["activities"]
    assert acts[1]["name"] == "Play Games"
    assert "Play Games" in paths[0].read_text()


async def test_put_config_returns_write_result_and_honours_if_match(client):
    r = await client.get("/api/config", headers=AUTH)
    old, etag = r.text, r.headers["etag"]
    new = old.replace("name: Play PS5", "name: Play Games")
    stale = {**AUTH, "If-Match": "0" * 16}
    assert (await client.put("/api/config", headers=stale, content=new)).status_code == 409
    r = await client.put("/api/config", headers={**AUTH, "If-Match": etag}, content=new)
    assert r.status_code == 200
    body = r.json()
    assert body["saved"] is True and body["previous_revision"] == etag
    assert body["revision"] == (await client.get("/api/config", headers=AUTH)).headers["etag"]


async def test_put_config_invalid_lists_problems(client):
    old = (await client.get("/api/config", headers=AUTH)).text
    r = await client.put("/api/config", headers=AUTH, content=old.replace("input: Game", "input: X"))
    assert r.status_code == 422
    assert any("unknown input 'X'" in p for p in r.json()["problems"])


async def test_get_config_has_etag(client):
    r = await client.get("/api/config", headers=AUTH)
    assert len(r.headers["etag"]) == 16
    acts = (await client.get("/api/activities", headers=AUTH)).json()
    assert acts["revision"] == r.headers["etag"]


async def test_import_preview_does_not_save(client, paths):
    before = paths[0].read_text()
    hub = json.loads((FIX / "hub-config-small.json").read_text())
    r = await client.post("/api/import/harmony?apply=false", headers=AUTH, json=hub)
    assert r.status_code == 200 and "lg_tv" in r.json()["config"]["devices"]
    assert paths[0].read_text() == before


async def test_import_apply_saves(client, paths):
    hub = json.loads((FIX / "hub-config-small.json").read_text())
    r = await client.post("/api/import/harmony?apply=true", headers=AUTH, json=hub)
    assert r.status_code == 200 and "lg_tv" in paths[0].read_text()


async def test_missing_config_file_starts_empty(tmp_path, driver):
    app = create_app(tmp_path / "none.yaml", tmp_path / "s.json", SECRET, [driver])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://t") as c:
        assert (await c.get("/api/activities", headers=AUTH)).json()["activities"] == []


async def test_non_ascii_secret_attempt_is_401(client):
    assert (await client.post("/api/login", json={"secret": "pässwort"})).status_code == 401


async def test_non_ascii_secret_works(tmp_path, driver):
    app = create_app(tmp_path / "none.yaml", tmp_path / "s.json", "pässwort", [driver])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://t") as c:
        assert (await c.post("/api/login", json={"secret": "pässwort"})).status_code == 204
        assert (await c.get("/api/activities")).status_code == 200


async def test_put_config_dropping_current_activity_then_fix(client):
    await client.post("/api/activities/watch_appletv/start", headers=AUTH)
    old = (await client.get("/api/config", headers=AUTH)).text
    import yaml
    raw = yaml.safe_load(old)
    del raw["activities"]["watch_appletv"]
    raw["global_buttons"].pop("ActivityTV")
    assert (await client.put("/api/config", headers=AUTH,
                             content=yaml.safe_dump(raw))).status_code == 200
    assert (await client.post("/api/fix", headers=AUTH)).status_code == 200
    assert (await client.get("/api/state", headers=AUTH)).json()["current_activity"] is None


async def test_log_lists_sent_commands(client):
    assert (await client.get("/api/log")).status_code == 401
    await client.post("/api/activities/watch_appletv/start", headers=AUTH)
    await client.post("/api/buttons/Mute", headers=AUTH)
    entries = (await client.get("/api/log", headers=AUTH)).json()["entries"]
    assert entries[-1]["device"] == "avr" and entries[-1]["command"] == "Mute"
    assert entries[-1]["ok"] is True and entries[-1]["error"] is None


@pytest.mark.parametrize("simulate,ok", [(True, True), (False, False)])
async def test_simulation_mode(tmp_path, basic_raw, simulate, ok):
    for dev in basic_raw["devices"].values():
        dev["power"].pop("warmup_ms", None)
    cfg = tmp_path / "config.yaml"
    save_config(esp_only(basic_raw), cfg)
    app = create_app(cfg, tmp_path / "s.json", SECRET, [FakeDriver()], simulate=simulate)
    async with _client(app) as c:
        r = (await c.post("/api/activities/watch_appletv/start", headers=AUTH)).json()
    assert r["ok"] is ok
    if not ok:
        assert r["error"].startswith("no driver for")


async def test_remote_buttons_follow_current_activity(client):
    r = (await client.get("/api/remote", headers=AUTH)).json()
    assert r["current"] is None and r["simulate"] is False
    assert set(r["buttons"]) == {"Off", "ActivityTV"}
    assert {"id": "play_ps5", "name": "Play PS5", "short_name": None} in r["activities"]
    await client.post("/api/activities/watch_appletv/start", headers=AUTH)
    r = (await client.get("/api/remote", headers=AUTH)).json()
    assert r["current"] == "watch_appletv"
    assert r["buttons"]["VolumeUp"] == {"does": "avr: VolumeUp", "repeats": True}
    assert r["buttons"]["Mute"] == {"does": "avr: Mute", "repeats": False}
    assert "Red" not in r["buttons"]
    assert (await client.get("/api/remote")).status_code == 401


async def test_check_endpoint(client):
    assert (await client.get("/api/check")).status_code == 401
    d = (await client.get("/api/check", headers=AUTH)).json()
    assert len(d["activities"]) == 2 and isinstance(d["warnings"], list)


@pytest.fixture
async def web_client(paths, tmp_path):
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<h1>app</h1>")
    (web / "assets" / "a.js").write_text("console.log(1)")
    (web / "manifest.webmanifest").write_text("{}")
    (tmp_path / "secret.txt").write_text("do not serve")
    app = create_app(paths[0], paths[1], SECRET, [FakeDriver()], web_dir=web)
    async with _client(app) as c:
        yield c


async def test_web_app_served_without_login(web_client):
    for path in ("/", "/setup/x"):
        r = await web_client.get(path)
        assert r.status_code == 200 and "<h1>app</h1>" in r.text
    r = await web_client.get("/assets/a.js")
    assert r.status_code == 200 and r.text == "console.log(1)"


async def test_web_app_does_not_shadow_api(web_client):
    r = await web_client.get("/api/nope", headers=AUTH)
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
    assert (await web_client.get("/api/activities")).status_code == 401


async def test_web_app_path_traversal(web_client):
    for path in ("/..%2fsecret.txt", "/assets/..%2f..%2fsecret.txt", "/%2e%2e/secret.txt"):
        r = await web_client.get(path)
        assert "do not serve" not in r.text


async def test_web_manifest_content_type(web_client):
    r = await web_client.get("/manifest.webmanifest")
    assert r.headers["content-type"].startswith("application/manifest+json")


async def _cookie_client(client):
    r = await client.post("/api/login", json={"secret": SECRET})
    assert r.status_code == 204
    return client


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site", "Origin": "https://other.example"},
])
async def test_cookie_writes_from_other_sites_are_refused(client, headers):
    c = await _cookie_client(client)
    assert (await c.post("/api/buttons/Mute", headers=headers)).status_code == 403
    assert (await c.put("/api/config", content="version: 1", headers=headers)).status_code == 403


async def test_cookie_writes_from_same_origin_are_allowed(client):
    c = await _cookie_client(client)
    ok = {"Origin": "http://t", "Sec-Fetch-Site": "same-origin"}
    assert (await c.post("/api/fix", headers=ok)).status_code == 200
    assert (await c.post("/api/fix")).status_code == 200  # no browser headers: curl with cookie


async def test_bearer_requests_skip_the_origin_check(client):
    r = await client.post("/api/fix", headers={**AUTH, "Origin": "https://evil.example"})
    assert r.status_code == 200


async def test_reads_are_not_origin_checked(client):
    c = await _cookie_client(client)
    assert (await c.get("/api/state", headers={"Sec-Fetch-Site": "cross-site"})).status_code == 200


async def test_hashed_assets_cached_for_good_but_app_shell_revalidated(web_client):
    r = await web_client.get("/assets/a.js")
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert (await web_client.get("/")).headers["cache-control"] == "no-cache"


async def test_hold_event_keeps_a_hold_alive(client):
    await client.post("/api/activities/watch_appletv/start", headers=AUTH)
    for event in ("down", "hold", "up", "hold"):
        r = await client.post("/api/buttons/VolumeUp", json={"event": event}, headers=AUTH)
        assert r.status_code == 200 and r.json()["ok"]


async def test_the_log_counts_what_it_no_longer_lists(client):
    await client.post("/api/activities/watch_appletv/start", headers=AUTH)
    before = (await client.get("/api/log", headers=AUTH)).json()["total"]
    for _ in range(HISTORY_SIZE):
        await client.post("/api/buttons/Mute", headers=AUTH)
    body = (await client.get("/api/log", headers=AUTH)).json()
    assert before > 0
    assert (len(body["entries"]), body["total"]) == (HISTORY_SIZE, HISTORY_SIZE + before)
