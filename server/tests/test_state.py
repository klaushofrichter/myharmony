from myharmony.engine.state import DeviceState, Loaded, StateStore


def test_state_defaults_unknown():
    s = StateStore(None)
    assert s.get("tv") == DeviceState(power="unknown")
    assert s.current_activity is None


def test_state_persist_roundtrip(tmp_path):
    p = tmp_path / "s.state.json"
    s = StateStore(p)
    s.set("tv", power="on", input="HDMI2")
    s.current_activity = "x"
    s.save()
    t = StateStore.load(p)
    assert t.get("tv") == DeviceState(power="on", input="HDMI2")
    assert t.current_activity == "x"


def test_corrupt_state_file_gives_empty_store(tmp_path):
    p = tmp_path / "s.state.json"
    p.write_text("{not json")
    s = StateStore.load(p)
    assert s.current_activity is None
    assert s.all() == {}


def test_missing_state_file_gives_empty_store(tmp_path):
    assert StateStore.load(tmp_path / "none.json").all() == {}


def test_what_was_loaded_survives_a_restart(tmp_path):
    p = tmp_path / "s.state.json"
    s = StateStore(p)
    was = Loaded(fingerprint="f", parts={"order": "x"}, names={"activity:a": "A"}, at="now")
    s.loaded["harmony-550"] = was
    s.save()
    assert StateStore.load(p).loaded == {"harmony-550": was}


def test_state_file_from_before_loading_existed(tmp_path):
    p = tmp_path / "s.state.json"
    p.write_text('{"current_activity": "x", "devices": {}}')
    s = StateStore.load(p)
    assert s.current_activity == "x" and s.loaded == {}
