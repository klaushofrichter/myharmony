"""IR code formats: wire layout, decoding of recorded (noisy) signals, validation."""

import pytest

from myharmony.ir.codes import (
    decode,
    encode,
    label,
    problem,
    raw_action,
    same_raw,
    split_frames,
)


def bits(times, start, n, zero, one):
    """LSB-first value of n space-coded bits."""
    value = 0
    for i in range(n):
        space = times[start + 2 * i + 1]
        assert space in (zero, one)
        value |= (space == one) << i
    return value


EXAMPLES = [
    {"protocol": "nec", "address": 0, "command": 0},
    {"protocol": "nec", "address": 4, "command": 8},
    {"protocol": "nec", "address": 0xFF, "command": 0xFF},
    {"protocol": "nec_ext", "address": 0x5AC3, "command": 0x1234},
    {"protocol": "nec_ext", "address": 0xFFFF, "command": 0xFFFF},
    {"protocol": "denon", "address": 0, "command": 0},
    {"protocol": "denon", "address": 2, "command": 0xE1},
    {"protocol": "denon", "address": 0x1F, "command": 0xFF},
    {"protocol": "kaseikyo", "vendor": 0, "genre1": 0, "genre2": 0, "data": 0, "id": 0},
    {"protocol": "kaseikyo", "vendor": 0x3254, "genre1": 4, "genre2": 1, "data": 0x2D3, "id": 0},
    {"protocol": "kaseikyo", "vendor": 0xFFFF, "genre1": 15, "genre2": 15, "data": 0x3FF, "id": 3},
    {"protocol": "sirc", "bits": 12, "address": 1, "command": 21},
    {"protocol": "sirc", "bits": 15, "address": 0xFF, "command": 0x7F},
    {"protocol": "sirc", "bits": 20, "address": 0x1AC3, "command": 0},
]


def test_nec_vector():  # LG: address 4, command 8
    s = encode({"protocol": "nec", "address": 4, "command": 8})
    assert s.carrier == 38000 and s.intro[:2] == [9000, 4500]
    assert bits(s.intro, 2, 32, 560, 1690) == 0xF708FB04
    assert sum(s.intro) == 110000 and sum(s.repeat) == 110000
    assert s.repeat[:3] == [9000, 2250, 560]


def test_kaseikyo_vector():  # Denon POWER from a published code file
    s = encode({"protocol": "kaseikyo", "vendor": 0x3254, "genre1": 4, "genre2": 1,
                "data": 5, "id": 0})
    assert bits(s.intro, 2, 48, 432, 1296) == 0x110051403254


def test_denon_vector():
    """Bits as published for a Denon receiver's Power: 01000 10000111 00, then inverted."""
    s = encode({"protocol": "denon", "address": 2, "command": 0xE1})
    first, second = split_frames(s.intro)[0]
    def text(frame):
        return "".join("1" if t > 1000 else "0" for t in frame[1::2])
    assert text(first) == "010001000011100"
    assert text(second) == "010000111100011"


def test_sirc_sends_three_frames_then_repeats_one():
    s = encode({"protocol": "sirc", "bits": 12, "address": 1, "command": 21})
    assert s.carrier == 40000
    assert sum(s.intro) == 135000 and sum(s.repeat) == 45000


@pytest.mark.parametrize("scale", [0.85, 1, 1.15])
@pytest.mark.parametrize("action", EXAMPLES, ids=str)
def test_round_trip(action, scale):
    assert problem(action) is None
    frames, gaps = split_frames([round(t * scale) for t in encode(action).intro])
    assert decode(frames, gaps) == action


def test_every_signal_keeps_the_limits():
    for action in EXAMPLES:
        s = encode(action)
        for times in (s.intro, s.repeat):
            assert 0 < len(times) <= 512 and len(times) % 2 == 0 and min(times) > 0


def test_nec_with_repeat_frames_is_one_code():
    s = encode({"protocol": "nec", "address": 4, "command": 2})
    frames, gaps = split_frames(s.intro + s.repeat + s.repeat)
    assert len(frames) == 3
    assert decode(frames, gaps) == {"protocol": "nec", "address": 4, "command": 2}


def test_different_frames_in_one_press_are_not_one_code():
    a = encode({"protocol": "nec", "address": 4, "command": 2}).intro
    b = encode({"protocol": "nec", "address": 4, "command": 3}).intro
    assert decode(*split_frames(a + b)) is None


def test_broken_checks_do_not_decode():
    kas = encode({"protocol": "kaseikyo", "vendor": 0x3254, "genre1": 4, "genre2": 1,
                  "data": 5, "id": 0}).intro
    kas[-3] = 1296 if kas[-3] == 432 else 432  # last parity bit
    assert decode(*split_frames(kas)) is None
    lone = split_frames(encode({"protocol": "denon", "address": 2, "command": 1}).intro)[0][:1]
    assert decode(lone, [43000]) is None


def test_noise_does_not_decode():
    assert decode([], []) is None
    assert decode([[500]], [90000]) is None
    assert decode([[500, 500, 500]], [90000]) is None


@pytest.mark.parametrize(("action", "names"), [
    ({"protocol": "rc6", "address": 77}, "protocol"),
    ({"address": 77}, "protocol"),
    ({"protocol": "nec", "address": 77}, "command"),
    ({"protocol": "nec", "address": 77, "command": 77, "extra": 77}, "extra"),
    ({"protocol": "nec", "address": 7777, "command": 1}, "address"),
    ({"protocol": "nec", "address": -77, "command": 1}, "address"),
    ({"protocol": "nec", "address": True, "command": 1}, "address"),
    ({"protocol": "nec", "address": "77", "command": 1}, "address"),
    ({"protocol": "sirc", "bits": 13, "address": 1, "command": 1}, "bits"),
    ({"protocol": "sirc", "bits": 12, "address": 77, "command": 1}, "address"),
    ({"protocol": "raw", "carrier": 77, "intro": [5, 5], "repeat": [5, 5]}, "carrier"),
    ({"protocol": "raw", "carrier": 38000, "intro": [77], "repeat": [5, 5]}, "intro"),
    ({"protocol": "raw", "carrier": 38000, "intro": [], "repeat": [5, 5]}, "intro"),
    ({"protocol": "raw", "carrier": 38000, "intro": [5, 5], "repeat": [77, 0]}, "repeat"),
    ({"protocol": "raw", "carrier": 38000, "intro": [77] * 514, "repeat": [5, 5]}, "intro"),
    ({"protocol": "raw", "carrier": 38000, "intro": [20001, 77], "repeat": [5, 5]}, "intro"),
    ({"protocol": "raw", "carrier": 38000, "intro": [5, 5], "repeat": [77, 500001]}, "repeat"),
    ({"protocol": "raw", "carrier": 38000, "intro": "77", "repeat": [5, 5]}, "intro"),
])
def test_problem_names_the_field_not_the_value(action, names):
    text = problem(action)
    assert names in text and "77" not in text
    with pytest.raises(ValueError, match=names):
        encode(action)


def test_raw_replays_what_was_recorded():
    a = raw_action([[500, 700, 500], [500, 300, 500]], [20000, 90000])
    assert problem(a) is None and label(a) == "raw"
    s = encode(a)
    assert s.intro == [500, 700, 500, 20000] and s.repeat == [500, 300, 500, 90000]
    single = raw_action([[500, 700, 500]], [90000], carrier=36000)
    assert single["repeat"] == single["intro"] and single["carrier"] == 36000


def test_same_raw():
    a = raw_action([[500, 700, 500]], [90000])
    def scaled(f):
        return raw_action([[round(t * f) for t in [500, 700, 500]]], [90000])
    assert same_raw(a, scaled(1.15))
    assert not same_raw(a, scaled(1.3))
    assert not same_raw(a, raw_action([[500, 700, 500, 700, 500]], [90000]))


def test_split_frames():
    frames, gaps = split_frames([500, 500, 500, 43000, 500, 500, 500, 90000])
    assert frames == [[500, 500, 500]] * 2 and gaps == [43000, 90000]


def test_label():
    assert label({}) == "none" and label({"protocol": "nec"}) == "nec"
