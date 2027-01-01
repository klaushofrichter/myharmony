"""Reading Flipper .ir files (the format of the public code collections)."""

import pytest

from myharmony.ir.codes import encode
from myharmony.ir.flipper import parse

HEAD = "Filetype: IR signals file\nVersion: 1\n"


def parsed(name, protocol, address, command):
    return (f"#\nname: {name}\ntype: parsed\nprotocol: {protocol}\n"
            f"address: {address}\ncommand: {command}\n")


def raw(name, times, frequency=38000):
    return (f"#\nname: {name}\ntype: raw\nfrequency: {frequency}\nduty_cycle: 0.330000\n"
            f"data: {' '.join(map(str, times))}\n")


FILE = (HEAD
        + parsed("Power", "NEC", "04 00 00 00", "08 00 00 00")
        + parsed("Menu", "NECext", "EE 87 00 00", "02 A1 00 00")
        + parsed("CBL/SAT", "Kaseikyo", "41 54 32 00", "D3 02 00 00")
        + parsed("Eject", "SIRC20", "3A 07 00 00", "15 00 00 00")
        + parsed("Xbox", "RC6", "04 00 00 00", "0C 00 00 00")
        + parsed("Power", "NEC", "04 00 00 00", "09 00 00 00")
        + raw("Power off", encode({"protocol": "denon", "address": 2, "command": 0xE2}).intro[:-1])
        + raw("Odd", [500, 700, 500, 300, 500], 36000))


def test_known_protocols():
    codes, _ = parse(FILE)
    assert codes["Power"] == {"protocol": "nec", "address": 4, "command": 8}
    assert codes["Menu"] == {"protocol": "nec_ext", "address": 0x87EE, "command": 0xA102}
    assert codes["CBL/SAT"] == {"protocol": "kaseikyo", "vendor": 0x3254, "genre1": 4,
                                "genre2": 1, "data": 0x2D3, "id": 0}
    assert codes["Eject"] == {"protocol": "sirc", "bits": 20, "address": 0x73A, "command": 0x15}


def test_raw_entries_are_recognised_or_kept():
    codes, _ = parse(FILE)
    assert codes["Power off"] == {"protocol": "denon", "address": 2, "command": 0xE2}
    odd = codes["Odd"]
    assert odd["protocol"] == "raw" and odd["carrier"] == 36000
    assert odd["intro"][:-1] == [500, 700, 500, 300, 500]


def test_unusable_entries_are_listed():
    _, unusable = parse(FILE)
    assert unusable == {"Xbox": "RC6 is not supported", "Power": "duplicate name"}


def test_windows_line_endings():
    assert parse(FILE.replace("\n", "\r\n")) == parse(FILE)


def test_broken_entries_do_not_stop_the_rest():
    text = (HEAD + "name: A\ntype: parsed\nprotocol: NEC\naddress: zz\ncommand: 08 00 00 00\n"
            + "name: B\ntype: raw\nfrequency: 38000\ndata: 1 x\n" + "name: C\n"
            + parsed("D", "NEC", "04 00 00 00", "08 00 00 00"))
    codes, unusable = parse(text)
    assert list(codes) == ["D"] and set(unusable) == {"A", "B", "C"}


def test_other_text_is_refused():
    with pytest.raises(ValueError, match="not a Flipper IR file"):
        parse("hello")
