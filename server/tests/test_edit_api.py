import json

import httpx
import pytest
import yaml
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


# ---- activities ------------------------------------------------------------

NETFLIX = {"name": "Netflix",
           "devices": {"tv": {"power": "on", "input": "HDMI2"},
                       "avr": {"power": "on", "input": "MediaPlayer"},
                       "appletv": {"power": "on"}},
           "roles": {"volume": "avr", "navigation": "appletv", "transport": "appletv"}}


async def test_create_activity_then_get(client):
    r = await client.put("/api/activities/netflix", json=NETFLIX)
    assert r.status_code == 200, r.text
    assert r.json()["summary"] == "activity 'netflix' added"
    r = await client.get("/api/activities/netflix")
    body = r.json()
    assert body["activity"]["name"] == "Netflix" and body["check"]["from_off"]
    assert body["revision"] == r.headers["etag"]
    assert (await client.get("/api/activities/nope")).status_code == 404


async def test_create_existing_with_if_none_match_is_409(client):
    r = await client.put("/api/activities/watch_appletv", json=NETFLIX,
                         headers={"If-None-Match": "*"})
    assert r.status_code == 409 and "already exists" in r.json()["detail"]
    r = await client.put("/api/activities/netflix", json=NETFLIX, headers={"If-None-Match": "*"})
    assert r.status_code == 200


async def test_put_invalid_id_is_422(client):
    r = await client.put("/api/activities/Net-Flix", json=NETFLIX)
    assert r.status_code == 422 and "invalid id" in r.json()["detail"]


async def test_put_off_id_is_422(client):
    r = await client.put("/api/activities/off", json=NETFLIX)
    assert r.status_code == 422 and any("reserved" in p for p in r.json()["problems"])


async def test_patch_replaces_only_given_fields(client):
    r = await client.patch("/api/activities/watch_appletv", json={"roles": {"volume": "tv"}})
    assert r.status_code == 200, r.text
    act = (await client.get("/api/activities/watch_appletv")).json()["activity"]
    assert act["roles"] == {"volume": "tv"}
    assert set(act["devices"]) == {"tv", "avr", "appletv"}
    assert (await client.patch("/api/activities/nope", json={"name": "x"})).status_code == 404


async def test_patch_unknown_field_is_422(client):
    r = await client.patch("/api/activities/watch_appletv", json={"colour": "red"})
    assert r.status_code == 422 and "unknown field 'colour'" in r.json()["detail"]


async def test_patch_wrong_type_is_422(client):
    r = await client.patch("/api/activities/watch_appletv", json={"roles": "x"})
    assert r.status_code == 422 and r.json()["problems"]


async def test_bad_body_is_422_not_500(client):
    r = await client.put("/api/activities/netflix", json=["not", "a", "mapping"])
    assert r.status_code == 422
    r = await client.patch("/api/activities/watch_appletv", content=b"{broken")
    assert r.status_code == 422


async def test_delete_removes_global_buttons_and_notes_them(client):
    r = await client.delete("/api/activities/watch_appletv")
    assert r.status_code == 200, r.text
    assert r.json()["notes"] == ["global button 'ActivityTV' removed"]
    cfg = (await client.get("/api/config")).text
    assert "watch_appletv" not in cfg
    assert (await client.delete("/api/activities/watch_appletv")).status_code == 404


async def test_delete_running_activity_clears_current_and_sends_nothing(client, driver):
    await client.post("/api/activities/watch_appletv/start")
    driver.calls.clear()
    assert (await client.delete("/api/activities/watch_appletv")).status_code == 200
    assert driver.calls == []
    assert (await client.get("/api/state")).json()["current_activity"] is None


async def test_activity_dry_run_returns_switch_plan(client, paths):
    before = paths[0].read_text()
    r = await client.put("/api/activities/netflix?dry_run=true", json=NETFLIX)
    assert r.status_code == 200 and r.json()["saved"] is False
    assert r.json()["affected_activities"]["netflix"]["from_off"]
    assert paths[0].read_text() == before


# ---- devices, global buttons, off steps, buttons ------------------------------

async def test_devices_list_has_no_payloads(client):
    r = await client.get("/api/devices")
    body = r.json()
    assert body["revision"] == r.headers["etag"]
    tv = next(d for d in body["devices"] if d["id"] == "tv")
    assert tv["inputs"] == ["HDMI2"] and "PowerToggle" in tv["commands"]
    assert tv["power"]["toggle"] == "PowerToggle"
    assert set(tv["used_by"]) == {"watch_appletv", "play_ps5"}
    assert '"fake":' not in r.text and "command_mappings" not in r.text  # driver names only


async def test_device_detail_has_mappings(client):
    r = await client.get("/api/devices/tv")
    assert r.json()["command_mappings"]["PowerToggle"] == {"fake": {}}
    assert (await client.get("/api/devices/nope")).status_code == 404


async def test_patch_device_inputs_keeps_commands(client):
    r = await client.patch("/api/devices/avr", json={"inputs": {"Game": "InputGame"},
                                                     "power": {"on": "PowerOn", "off": "PowerOff",
                                                               "warmup_ms": 500}})
    # MediaPlayer is still used by watch_appletv
    assert r.status_code == 422 and any("unknown input 'MediaPlayer'" in p
                                        for p in r.json()["problems"])
    r = await client.patch("/api/devices/avr", json={"power": {"on": "PowerOn", "off": "PowerOff",
                                                               "warmup_ms": 500}})
    assert r.status_code == 200, r.text
    assert r.json()["summary"] == "device 'avr' changed (power)"
    detail = (await client.get("/api/devices/avr")).json()
    assert "VolumeUp" in detail["command_mappings"]


async def test_patch_device_commands_merges_and_null_deletes(client):
    r = await client.patch("/api/devices/tv", json={"commands": {"Mute": {"fake": {}},
                                                                 "VolumeUp": None}})
    assert r.status_code == 200, r.text
    cmds = (await client.get("/api/devices/tv")).json()["command_mappings"]
    assert "Mute" in cmds and "VolumeUp" not in cmds and "PowerToggle" in cmds


async def test_delete_device_in_use_refused_names_activity(client):
    r = await client.delete("/api/devices/appletv")
    assert r.status_code == 422
    assert "device 'appletv' is used by activity 'watch_appletv' devices" in r.json()["problems"]


async def test_delete_device_used_in_off_steps_refused(client):
    assert (await client.put("/api/off-steps",
                             json=[{"device": "ps5", "command": "PowerOff"}])).status_code == 200
    await client.delete("/api/activities/play_ps5")
    r = await client.delete("/api/devices/ps5")
    assert r.status_code == 422 and r.json()["problems"] == ["device 'ps5' is used by off_steps"]


async def test_delete_unused_device(client):
    await client.delete("/api/activities/play_ps5")
    r = await client.delete("/api/devices/ps5")
    assert r.status_code == 200 and r.json()["summary"] == "device 'ps5' removed"
    assert (await client.delete("/api/devices/ps5")).status_code == 404


async def test_put_device(client):
    r = await client.put("/api/devices/firetv", json={"name": "Fire TV", "drivers": ["fake"],
                                                      "commands": {"Home": {"fake": {}}}},
                         headers={"If-None-Match": "*"})
    assert r.status_code == 200 and r.json()["summary"] == "device 'firetv' added"
    assert (await client.put("/api/devices/Fire", json={})).status_code == 422


async def test_set_and_remove_global_button(client):
    r = await client.put("/api/global-buttons/ActivityMusic", json={"target": "play_ps5"})
    assert r.status_code == 200
    assert r.json()["summary"] == "global button 'ActivityMusic' set to 'play_ps5'"
    buttons = (await client.get("/api/global-buttons")).json()["global_buttons"]
    assert buttons["ActivityMusic"] == "play_ps5"
    r = await client.delete("/api/global-buttons/ActivityMusic")
    assert r.status_code == 200 and r.json()["summary"] == "global button 'ActivityMusic' removed"
    assert (await client.delete("/api/global-buttons/ActivityMusic")).status_code == 404
    r = await client.put("/api/global-buttons/Home", json={"target": "play_ps5"})
    assert r.status_code == 422 and any("unknown button 'Home'" in p
                                        for p in r.json()["problems"])


async def test_global_button_unknown_target_is_422(client):
    r = await client.put("/api/global-buttons/ActivityMusic", json={"target": "nope"})
    assert r.status_code == 422 and any("unknown activity 'nope'" in p
                                        for p in r.json()["problems"])
    r = await client.put("/api/global-buttons/ActivityMusic", json={"wrong": 1})
    assert r.status_code == 422


async def test_put_off_steps(client):
    r = await client.put("/api/off-steps", json=[{"delay_ms": 200}])
    assert r.status_code == 200 and r.json()["summary"] == "off steps changed"
    assert (await client.put("/api/off-steps", json={"a": 1})).status_code == 422


async def test_buttons_lists_roles(client):
    body = (await client.get("/api/buttons")).json()
    assert "VolumeUp" in body["buttons"] and "VolumeUp" in body["roles"]["volume"]


async def test_if_match_accepts_quoted_and_weak_forms(client):
    rev = (await client.get("/api/config")).headers["etag"]
    for i, wrap in enumerate(('"{}"', 'W/"{}"')):
        form = wrap.format(rev)
        r = await client.patch("/api/activities/watch_appletv", json={"name": f"N{i}"},
                               headers={"If-Match": form})
        assert r.status_code == 200, (form, r.text)
        rev = r.json()["revision"]


CODE = {"protocol": "nec", "address": 4, "command": 8}


async def test_codes_stay_out_of_every_write_result(client):
    def clean(r):
        assert r.status_code == 200, r.text
        assert "address" not in r.text and "protocol" not in r.text
        return r.json()
    for command in (CODE, CODE | {"command": 9}):
        body = {"drivers": ["fake", "esp_ir"], "commands": {"Extra": {"esp_ir": command}}}
        assert "<nec code" in clean(await client.patch("/api/devices/tv", json=body))["diff"]
    assert "<nec code" in clean(await client.post("/api/history/undo"))["diff"]
    first = (await history(client))[-1]["seq"]
    assert "<nec code" in clean(await client.post(f"/api/history/{first}/restore"))["diff"]


async def test_full_setup_keeps_the_codes_and_devices_list_missing_ones(client):
    body = {"drivers": ["fake", "esp_ir"],
            "commands": {"Extra": {"esp_ir": CODE}, "Later": {"esp_ir": {}}}}
    assert (await client.patch("/api/devices/tv", json=body)).status_code == 200
    assert "address: 4" in (await client.get("/api/config")).text
    devices = {d["id"]: d for d in (await client.get("/api/devices")).json()["devices"]}
    assert devices["tv"]["missing_codes"] == ["Later"] and devices["avr"]["missing_codes"] == []


async def test_deleting_an_activity_removes_it_from_remotes(client, paths):
    setup = yaml.safe_load((await client.get("/api/config")).text)
    setup["remotes"] = {"harmony-550": {"activities": ["play_ps5", "watch_appletv"]}, "b": {}}
    assert (await client.put("/api/config", content=yaml.safe_dump(setup))).status_code == 200
    r = await client.delete("/api/activities/play_ps5")
    assert r.status_code == 200 and r.json()["notes"] == ["removed from remote 'harmony-550'"]
    after = yaml.safe_load((await client.get("/api/config")).text)
    assert after["remotes"] == {"harmony-550": {"activities": ["watch_appletv"]}, "b": {}}


async def test_device_used_only_on_a_screen_cannot_be_deleted(client):
    await client.put("/api/devices/spare", json={"name": "S", "drivers": ["fake"],
                                                 "commands": {"Go": {"fake": {}}}})
    entry = {"label": "Apps", "steps": [{"device": "spare", "command": "Go"}]}
    r = await client.patch("/api/activities/play_ps5", json={"screen": [entry]})
    assert r.status_code == 200 and "play_ps5" in r.json()["affected_activities"]
    r = await client.delete("/api/devices/spare")
    assert r.json()["problems"] == ["device 'spare' is used by activity 'play_ps5' screen 'Apps'"]
    used = (await client.get("/api/devices/spare")).json()["used_by"]
    assert used == ["play_ps5"]


async def test_a_receiver_gets_its_network_commands(client):
    r = await client.post("/api/devices/avr/denon?dry_run=1")
    assert r.status_code == 200 and not r.json()["saved"]
    await client.patch("/api/devices/avr", json={"name": "Receiver"})
    assert (await client.post("/api/devices/avr/denon")).json()["saved"]
    avr = (await client.get("/api/devices/avr")).json()
    assert avr["drivers"] == ["denon_avr", "fake"]
    assert avr["command_mappings"]["InputGame"] == {"fake": {}, "denon_avr": {"send": "SIGAME"}}
    assert not (await client.post("/api/devices/avr/denon")).json()["saved"]  # already there


async def test_only_one_device_is_the_receiver(client):
    r = await client.post("/api/devices/tv/denon")
    assert r.json()["notes"] == ["not over the network: InputHdmi2, PowerToggle"]
    r = await client.post("/api/devices/avr/denon")
    assert r.status_code == 409 and "'tv' is already" in r.text
    assert (await client.post("/api/devices/no/denon")).status_code == 404


async def test_a_device_without_a_known_command_is_refused(client):
    await client.put("/api/devices/box", json={
        "name": "Box", "drivers": ["fake"], "commands": {"Netflix": {"fake": {}}}})
    r = await client.post("/api/devices/box/denon")
    assert r.status_code == 422 and "no command" in r.text
