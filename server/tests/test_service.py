import asyncio
import os

import pytest
from conftest import FIX

from myharmony.config.edit import revision
from myharmony.config.history import History
from myharmony.config.service import ConfigService, EditError
from myharmony.config.store import load_config
from myharmony.drivers.base import DriverRegistry
from myharmony.drivers.fake import FakeDriver
from myharmony.engine.executor import Executor
from myharmony.engine.state import StateStore


@pytest.fixture
def cfg_path(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text((FIX / "config-basic.yaml").read_text())
    return p


@pytest.fixture
def service(cfg_path, tmp_path):
    executor = Executor(load_config(cfg_path), DriverRegistry([FakeDriver()]),
                        StateStore(tmp_path / "state.json"))
    return ConfigService(cfg_path, executor, History(tmp_path / "history"))


def rename(name):
    def change(raw):
        raw["activities"]["watch_appletv"]["name"] = name
    return change


def test_revision_is_stable_and_16_hex(cfg_path):
    a, b = revision(load_config(cfg_path)), revision(load_config(cfg_path))
    assert a == b and len(a) == 16
    int(a, 16)


async def test_write_saves_and_reloads(service, cfg_path):
    result = await service.write(rename("TV"))
    assert result.saved is True
    assert "name: TV" in cfg_path.read_text()
    assert service.config.activities["watch_appletv"].name == "TV"
    assert service.executor.config.activities["watch_appletv"].name == "TV"
    assert result.previous_revision != result.revision == service.revision
    assert "+    name: TV" in result.diff


async def test_dry_run_saves_nothing(service, cfg_path):
    before, rev = cfg_path.read_bytes(), service.revision
    result = await service.write(rename("TV"), dry_run=True)
    assert result.saved is False
    assert result.revision != rev
    assert cfg_path.read_bytes() == before
    assert service.revision == rev


async def test_invalid_change_raises_422_with_problems(service, cfg_path):
    before = cfg_path.read_bytes()

    def bad(raw):
        raw["activities"]["watch_appletv"]["roles"]["volume"] = "nope"
    with pytest.raises(EditError) as e:
        await service.write(bad)
    assert e.value.status == 422
    assert any("unknown device 'nope'" in p for p in e.value.problems)
    assert cfg_path.read_bytes() == before


async def test_if_match_mismatch_is_409(service):
    with pytest.raises(EditError) as e:
        await service.write(rename("TV"), if_match="0" * 16)
    assert e.value.status == 409
    assert service.revision in e.value.detail


async def test_no_change_is_not_saved(service, cfg_path):
    stamp = cfg_path.stat().st_mtime_ns
    os.utime(cfg_path, ns=(stamp - 10**9, stamp - 10**9))
    stamp = cfg_path.stat().st_mtime_ns
    result = await service.write(lambda raw: None)
    assert result.saved is False and result.summary == "no change"
    assert cfg_path.stat().st_mtime_ns == stamp


async def test_concurrent_writes_one_conflicts(service):
    r0 = service.revision
    results = await asyncio.gather(service.write(rename("A"), if_match=r0),
                                   service.write(rename("B"), if_match=r0),
                                   return_exceptions=True)
    errors = [r for r in results if isinstance(r, EditError)]
    assert len(errors) == 1 and errors[0].status == 409
    assert sum(1 for r in results if not isinstance(r, Exception) and r.saved) == 1


async def test_affected_activities_includes_users_of_changed_device(service):
    def warm(raw):
        raw["devices"]["avr"]["power"]["warmup_ms"] = 1000
    result = await service.write(warm, dry_run=True)
    assert set(result.affected_activities) == {"watch_appletv", "play_ps5"}
    assert result.affected_activities["play_ps5"]["id"] == "play_ps5"


async def test_the_revision_is_worked_out_once_per_setup(service, monkeypatch):
    from myharmony.config import service as module
    real, seen = module.revision, []
    monkeypatch.setattr(module, "revision", lambda c: seen.append(c) or real(c))
    first = service.revision
    assert service.revision == first and len(seen) == 1
    await service.write(rename("Other"))
    assert service.revision == real(service.config) != first
