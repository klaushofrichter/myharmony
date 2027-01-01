from conftest import FIX

from myharmony.config.edit import summarize, yaml_diff
from myharmony.config.store import load_config, validate_raw


def base():
    return load_config(FIX / "config-basic.yaml")


def changed(fn):
    raw = base().model_dump(mode="json")
    fn(raw)
    return validate_raw(raw)


def test_summary_activity_added():
    def add(raw):
        raw["activities"]["netflix"] = {"name": "Netflix", "devices": {"tv": {}}}
    assert summarize(base(), changed(add)) == "activity 'netflix' added"


def test_summary_activity_removed():
    def drop(raw):
        del raw["activities"]["play_ps5"]
        raw["global_buttons"] = {k: v for k, v in raw["global_buttons"].items()
                                 if v != "play_ps5"}
    assert summarize(base(), changed(drop)).startswith("activity 'play_ps5' removed")


def test_summary_activity_changed_lists_fields():
    def edit(raw):
        act = raw["activities"]["watch_appletv"]
        act["name"] = "TV"
        act["roles"]["volume"] = "tv"
    assert (summarize(base(), changed(edit))
            == "activity 'watch_appletv' changed (name, roles)")


def test_summary_device_and_global_button():
    def edit(raw):
        raw["devices"]["tv"]["inputs"]["HDMI3"] = "InputHdmi2"
        raw["global_buttons"]["Off"] = "play_ps5"
    assert (summarize(base(), changed(edit))
            == "device 'tv' changed (inputs); global button 'Off' set to 'play_ps5'")


def test_summary_global_button_removed():
    before = base()
    button = next(iter(before.global_buttons))

    def edit(raw):
        del raw["global_buttons"][button]
    assert summarize(before, changed(edit)) == f"global button '{button}' removed"


def test_summary_no_change():
    assert summarize(base(), base()) == "no change"


def test_summary_off_steps():
    def edit(raw):
        raw["off_steps"] = [{"delay_ms": 100}]
    assert summarize(base(), changed(edit)) == "off steps changed"


def with_code(command):
    def change(raw):
        raw["devices"]["tv"]["drivers"].append("esp_ir")
        raw["devices"]["tv"]["commands"]["VolumeUp"]["esp_ir"] = command
    return changed(change)


def test_diff_shows_that_a_code_changed_but_not_the_code():
    diff = yaml_diff(with_code({"protocol": "nec", "address": 4, "command": 8}),
                     with_code({"protocol": "nec", "address": 4, "command": 9}))
    assert diff.count("<nec code ") == 2
    assert "address" not in diff and "protocol" not in diff


def test_diff_of_a_first_code():
    diff = yaml_diff(with_code({}), with_code({"protocol": "nec", "address": 4, "command": 8}))
    assert "-        esp_ir: {}" in diff and "+        esp_ir: <nec code " in diff


def test_summary_remotes():
    def edit(raw):
        raw["remotes"] = {"harmony-550": {"activities": ["play_ps5"]}}
    after = changed(edit)
    assert summarize(base(), after) == "remote 'harmony-550' added"
    after.remotes["harmony-550"].activities = []
    assert summarize(changed(edit), after) == "remote 'harmony-550' changed (activities)"
