"""Finding a model's codes in the public archive, with made-up records and no network."""

import gzip
import json

import httpx
import pytest

from myharmony import archive
from myharmony.archive import BASE, Archive, ArchiveError

PRESS = {"Name": "PowerOff", "KeyCode": "secret", "pronto": "0000 006D 0001 0000 0010 0400"}
HOLD = {"Name": "VolumeUp", "pronto": "0000 006D 0001 0000 0010 0400",
        "prontoRepeat": "0000 006D 0000 0001 0020 0400"}
FILES = {
    "manufacturers.json": [{"name": "Acme", "slug": "acme", "devices": 4},
                           {"name": "Acme & Sons", "slug": "acme-sons", "devices": 1},
                           {"name": "Evil", "slug": "../evil", "devices": 1}],
    "manufacturers/acme.json": [
        {"id": 2050, "model": "TV-100 (Zone 2)", "name": "Acme TV-100 (Zone 2)", "type": "TV"},
        {"id": 1026, "model": "TV-100", "name": "Acme TV-100", "type": "TV"},
        {"id": 5, "model": "XTV-100B", "name": "Acme XTV-100B", "type": "TV"},
        {"id": 6, "model": "Radio", "name": "Acme Radio", "type": "Radio"}],
    "devices/002.json.gz": {"1026": {"codeset": "abcdef0123456789"},
                            "2050": {"codeset": "bbbdef0123456789"}},
    "codesets/abc.json.gz": {"abcdef0123456789": [PRESS, HOLD, {"Name": "NoTimes"}]},
    "codesets/bbb.json.gz": {"codesets": {"bbbdef0123456789": [PRESS]}},
}


def served(files=FILES, packed=True, seen=None):
    def answer(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        path = str(request.url).removeprefix(BASE)
        if path not in files:
            return httpx.Response(404)
        body = files[path]
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        return httpx.Response(200, content=gzip.compress(body)
                              if packed and path.endswith(".gz") else body)
    return Archive(httpx.AsyncClient(transport=httpx.MockTransport(answer)))


async def test_models_best_match_first():
    found = await served().models("ACME", "tv100")
    assert found == ["TV-100", "TV-100 (Zone 2)", "XTV-100B"]


async def test_at_most_30_models():
    many = [{"id": i, "model": f"M{i}", "name": "", "type": ""} for i in range(50)]
    assert len(await served(FILES | {"manufacturers/acme.json": many}).models("Acme", "m")) == 30


@pytest.mark.parametrize("packed", [True, False])
async def test_commands_of_a_model(packed):
    commands = await served(packed=packed).commands("acme", "tv 100")
    assert commands == [{"name": "PowerOff", "pronto": PRESS["pronto"]},
                        {"name": "VolumeUp", "pronto": HOLD["pronto"],
                         "prontoRepeat": HOLD["prontoRepeat"]},
                        {"name": "NoTimes"}]


async def test_nested_codeset_files():
    assert len(await served().commands("acme", "TV-100 (Zone 2)")) == 1


async def test_near_matches_are_named():
    with pytest.raises(ArchiveError, match="Acme"):
        await served().models("Acmee", "x")
    with pytest.raises(ArchiveError, match="TV-100"):
        await served().commands("Acme", "TV-10")
    with pytest.raises(ArchiveError, match="no model"):
        await served().models("Acme", "zzz")


async def test_only_file_names_leave_this_computer():
    seen = []
    await served(seen=seen).commands("Acme", "TV-100")
    assert [str(r.url).removeprefix(BASE) for r in seen] == [
        "manufacturers.json", "manufacturers/acme.json", "devices/002.json.gz",
        "codesets/abc.json.gz"]
    for r in seen:
        assert r.method == "GET" and "authorization" not in r.headers
        assert "myharmony" not in r.headers["user-agent"]


@pytest.mark.parametrize("change", [
    {"manufacturers.json": b"<html>"}, {"manufacturers.json": {"a": 1}},
    {"manufacturers/acme.json": [7]}, {"devices/002.json.gz": {}},
    {"devices/002.json.gz": {"1026": {"codeset": "../../x"}}}, {"codesets/abc.json.gz": {}},
    {"codesets/abc.json.gz": {"abcdef0123456789": [3]}}])
async def test_unexpected_answers(change):
    with pytest.raises(ArchiveError, match="unexpected answer"):
        await served(FILES | change).commands("Acme", "TV-100")


async def test_odd_brand_entry_is_never_used_as_a_path():
    with pytest.raises(ArchiveError, match="unexpected answer"):
        await served().models("Evil", "x")


async def test_missing_file_and_no_network():
    with pytest.raises(ArchiveError, match="404"):
        await served({}).models("Acme", "x")

    def offline(request):
        raise httpx.ConnectError("no route")
    with pytest.raises(ArchiveError, match="cannot reach"):
        await Archive(httpx.AsyncClient(transport=httpx.MockTransport(offline))).models("a", "b")


@pytest.mark.parametrize("packed", [True, False])
async def test_huge_answers_are_refused(monkeypatch, packed):
    monkeypatch.setattr(archive, "MAX_BYTES", 1000)
    files = FILES | {"codesets/abc.json.gz": {"abcdef0123456789": [PRESS] * 200}}
    with pytest.raises(ArchiveError, match="too large"):
        await served(files, packed).commands("Acme", "TV-100")
