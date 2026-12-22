from conftest import FIX

from myharmony.config.edit import revision
from myharmony.config.history import History
from myharmony.config.store import load_config, validate_raw


def version(name: str):
    raw = load_config(FIX / "config-basic.yaml").model_dump(mode="json")
    raw["activities"]["watch_appletv"]["name"] = name
    return validate_raw(raw)


def test_first_record_stores_version_before(tmp_path):
    h = History(tmp_path / "h")
    h.record(version("B"), summary="b", source="api", before=version("A"))
    entries = h.entries()
    assert [e.source for e in entries] == ["initial", "api"]
    assert [e.seq for e in entries] == [1, 2]
    assert h.load(1).activities["watch_appletv"].name == "A"
    assert entries[1].revision == revision(version("B"))


def test_version_changed_outside_is_recorded_before(tmp_path):
    h = History(tmp_path / "h")
    h.record(version("B"), summary="b", source="api", before=version("A"))
    h.record(version("D"), summary="d", source="api", before=version("C"))
    assert [h.load(e.seq).activities["watch_appletv"].name for e in h.entries()] == \
        ["A", "B", "C", "D"]


def test_keeps_newest_100(tmp_path):
    h = History(tmp_path / "h")
    prev = version("v0")
    for i in range(1, 106):
        cur = version(f"v{i}")
        h.record(cur, summary=str(i), source="api", before=prev)
        prev = cur
    entries = h.entries()
    assert len(entries) == 100 and entries[-1].seq == 106
    assert len(list((tmp_path / "h").glob("*.yaml"))) == 100


def test_corrupt_index_starts_fresh(tmp_path):
    (tmp_path / "h").mkdir()
    (tmp_path / "h" / "index.json").write_text("{not json")
    h = History(tmp_path / "h")
    assert h.entries() == []
    h.record(version("B"), summary="b", source="api")
    assert [e.seq for e in h.entries()] == [1]


def test_undo_target_walks_back(tmp_path):
    h = History(tmp_path / "h")
    h.record(version("B"), summary="b", source="api", before=version("A"))
    h.record(version("C"), summary="c", source="api", before=version("B"))
    h.record(version("B"), summary="undid: c", source="restore", undoes=3,
             before=version("C"))
    target, previous = h.undo_target()
    assert (target.seq, previous.seq) == (2, 1)


def test_undo_target_none_when_only_initial(tmp_path):
    h = History(tmp_path / "h")
    assert h.undo_target() is None
    h.record(version("B"), summary="b", source="api", before=version("A"))
    h.record(version("A"), summary="undid: b", source="restore", undoes=2,
             before=version("B"))
    assert h.undo_target() is None
