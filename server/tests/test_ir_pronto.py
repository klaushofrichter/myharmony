"""Codes written as Pronto hex, the format of the public archive of Logitech's database."""

import re

import pytest

from myharmony.ir import pronto
from myharmony.ir.codes import Signal, encode

KNOWN = [{"protocol": "nec", "address": 4, "command": 8},
         {"protocol": "denon", "address": 2, "command": 17},
         {"protocol": "kaseikyo", "vendor": 0x1234, "genre1": 1, "genre2": 2, "data": 99, "id": 1}]


def written(signal: Signal) -> dict[str, str]:
    """A signal as the archive has it: the press, and apart from it what holding repeats."""
    unit = 1e6 / signal.carrier
    word = round(unit / 0.241246)

    def text(first: list[int], second: list[int]) -> str:
        words = [0, word, len(first) // 2, len(second) // 2]
        words += [max(1, round(t / (word * 0.241246))) for t in [*first, *second]]
        return " ".join(f"{w:04X}" for w in words)
    return {"pronto": text(signal.intro, []), "prontoRepeat": text([], signal.repeat)}


@pytest.mark.parametrize("action", KNOWN, ids=lambda a: a["protocol"])
def test_known_code_comes_back(action):
    usable, unusable = pronto.actions([{"name": "Key"} | written(encode(action))])
    assert usable == {"Key": action} and unusable == {}


def test_code_with_only_a_repeat_part():
    entry = written(encode(KNOWN[0]))
    signal = encode(KNOWN[0])
    only = written(Signal(signal.carrier, signal.repeat, signal.intro))["prontoRepeat"]
    assert pronto.actions([{"name": "Key", "pronto": only}])[0] == {"Key": KNOWN[0]}
    assert pronto.actions([{"name": "Key", "pronto": entry["pronto"]}])[0] == {"Key": KNOWN[0]}


def test_unknown_code_is_raw_with_its_carrier():
    odd = Signal(40000, [500, 700, 500, 300, 500, 40000], [500, 300, 500, 40000])
    action = pronto.actions([{"name": "Odd"} | written(odd)])[0]["Odd"]
    assert action["protocol"] == "raw" and abs(action["carrier"] - 40000) < 400
    assert len(action["intro"]) == 6 and len(action["repeat"]) == 4
    assert all(abs(a - b) <= 13 for a, b in zip(action["intro"], odd.intro, strict=True))


def test_bad_entries_are_listed_by_name():
    good = written(encode(KNOWN[0]))
    bad = {"Short": "0000 006D 0002 0000 0156 00AB", "Words": "0000 zzzz 0001 0000 0156 00AB",
           "Learned": "0100 006D 0001 0000 0156 00AB", "Empty": "", "Number": 7,
           "NoCarrier": "0000 0000 0001 0000 0156 00AB", "NoTimes": "0000 006D 0000 0000",
           "Slow": "0000 00FF 0001 0000 0156 00AB", "Long": "0000 " * 2000}
    usable, unusable = pronto.actions(
        [{"name": "Good"} | good, {"name": "Good"} | good, {"name": "Missing"},
         {"name": "BadRepeat"} | good | {"prontoRepeat": "0000 xx"},
         *({"name": n, "pronto": p} for n, p in bad.items())])
    assert list(usable) == ["Good"]
    assert set(unusable) == {"Good", "Missing", "BadRepeat", *bad}
    assert unusable["Good"] == "duplicate name"
    assert not re.search(r"0156|00AB|zzzz|xx", " ".join(unusable.values()))


def test_service_commands_are_dropped():
    good = written(encode(KNOWN[0]))
    names = ["In-Start", "In-Stop", "ServiceMenu", "Pair", "UnPair", "Reboot"]
    assert pronto.actions([{"name": n} | good for n in names]) == ({}, {})


def test_entries_without_a_name_are_not_usable():
    with pytest.raises(ValueError, match="name"):
        pronto.actions([{"pronto": "0000"}])
