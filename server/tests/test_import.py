import json

import pytest
from conftest import FIX

from myharmony.config.model import Config
from myharmony.importer.harmony import import_harmony


@pytest.fixture
def hub():
    return json.loads((FIX / "hub-config-small.json").read_text())


def test_import_devices_and_commands(hub):
    cfg = import_harmony(hub).config
    assert list(cfg.devices) == ["lg_tv", "denon_av_receiver", "sony_ps4", "apple_tv"]
    assert cfg.devices["lg_tv"].commands["VolumeUp"] == {"esp_ir": {}}
    assert cfg.devices["lg_tv"].drivers == ["esp_ir"]
    assert cfg.devices["lg_tv"].power.on == "PowerOn"
    assert cfg.devices["sony_ps4"].power.toggle == "PowerToggle"
    assert cfg.devices["apple_tv"].power.always_on is True


def test_import_inputs_map_to_commands(hub):
    cfg = import_harmony(hub).config
    assert cfg.devices["denon_av_receiver"].inputs == {
        "MediaPlayer": "InputMediaPlayer", "8K": "Input8K"}
    assert cfg.activities["watch_tv"].devices["lg_tv"].input == "HDMI2"


def test_import_renames_ps4(hub):
    rep = import_harmony(hub, renames={"Sony PS4": "Sony PS5", "Play PS4": "Play PS5"})
    cfg = rep.config
    assert "sony_ps5" in cfg.devices and "sony_ps4" not in cfg.devices
    assert cfg.devices["sony_ps5"].name == "Sony PS5"
    act = cfg.activities["play_ps5"]
    assert act.name == "Play PS5"
    assert act.devices["denon_av_receiver"].input == "8K"
    assert "sony_ps5" in act.devices


def test_import_roles(hub):
    cfg = import_harmony(hub).config
    assert cfg.activities["watch_tv"].roles == {
        "volume": "denon_av_receiver", "navigation": "apple_tv", "transport": "apple_tv"}
    assert cfg.activities["play_ps4"].roles == {
        "volume": "denon_av_receiver", "navigation": "sony_ps4", "transport": "sony_ps4"}


def test_import_skips_poweroff_and_lists_only_on_devices(hub):
    cfg = import_harmony(hub).config
    assert "poweroff" not in cfg.activities
    assert set(cfg.activities["watch_tv"].devices) == {"lg_tv", "denon_av_receiver", "apple_tv"}
    assert cfg.global_buttons == {"Off": "off"}


def test_import_unknown_input_warns(hub):
    rep = import_harmony(hub)
    assert any("Phono" in w and "denon_av_receiver" in w for w in rep.warnings)
    assert rep.config.activities["listen"].devices["denon_av_receiver"].input is None


def test_import_ignored_roles_warn(hub):
    assert any("DisplayActivityRole" in w for w in import_harmony(hub).warnings)


def test_import_result_validates(hub):
    cfg = import_harmony(hub).config
    assert Config.model_validate(cfg.model_dump()) == cfg


def test_power_action_missing_from_commands_is_added(hub):
    hub["data"]["device"].append({
        "id": "5", "label": "Fire TV", "powerFeatures": {
            "PowerOnActions": [{"IRCommandName": "PowerToggle"}],
            "PowerOffActions": [{"IRCommandName": "Sleep"}]},
        "controlGroup": [{"name": "G", "function": [{"name": "Home"}]}]})
    dev = import_harmony(hub).config.devices["fire_tv"]
    assert dev.power.toggle == "PowerToggle" and dev.power.on is None
    assert dev.power.off == "Sleep"
    assert {"PowerToggle", "Sleep", "Home"} <= set(dev.commands)


def test_same_on_and_off_command_is_toggle(hub):
    hub["data"]["device"].append({
        "id": "6", "label": "Old Amp", "powerFeatures": {
            "PowerOnActions": [{"IRCommandName": "Power"}],
            "PowerOffActions": [{"IRCommandName": "Power"}]},
        "controlGroup": [{"name": "G", "function": [{"name": "Power"}]}]})
    p = import_harmony(hub).config.devices["old_amp"].power
    assert (p.on, p.off, p.toggle) == (None, None, "Power")


def test_activity_labelled_off_gets_another_id(hub):
    hub["data"]["activity"][1]["label"] = "Off"
    rep = import_harmony(hub)
    assert "off" not in rep.config.activities
    assert rep.config.activities["off_2"].name == "Off"
    assert any("'Off'" in w and "off_2" in w for w in rep.warnings)


def test_colliding_device_labels_get_distinct_ids(hub):
    hub["data"]["device"].append({
        "id": "7", "label": "LG-TV", "powerFeatures": {},
        "controlGroup": [{"name": "G", "function": [{"name": "Home"}]}]})
    rep = import_harmony(hub)
    assert rep.config.devices["lg_tv"].name == "LG TV"
    assert rep.config.devices["lg_tv_2"].name == "LG-TV"
    assert any("'LG-TV'" in w and "lg_tv_2" in w for w in rep.warnings)


def test_label_without_letters_or_digits_gets_an_id(hub):
    hub["data"]["device"].append({
        "id": "8", "label": "★", "powerFeatures": {},
        "controlGroup": [{"name": "G", "function": [{"name": "Home"}]}]})
    assert import_harmony(hub).config.devices["device"].name == "★"


def test_role_naming_a_missing_device_warns(hub):
    hub["data"]["activity"][1]["roles"]["VolumeActivityRole"] = "999"
    rep = import_harmony(hub)
    act_id = next(iter(rep.config.activities))
    assert "volume" not in rep.config.activities[act_id].roles
    assert any("VolumeActivityRole" in w and "999" in w for w in rep.warnings)


@pytest.mark.parametrize("other", [{"name": "web", "version": "1"}, [1, 2], {"data": {"device": []}}])
def test_a_file_that_is_no_harmony_export_is_refused(other):
    with pytest.raises(ValueError, match="no Harmony devices"):
        import_harmony(other)
