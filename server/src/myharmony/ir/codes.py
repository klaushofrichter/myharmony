"""IR code formats: from a stored action to pulse times, and back from a recording.

Times are microseconds, alternating on and off, starting with on and ending with the off
time before the next frame. Bits are sent least significant first. Messages never contain
a code's values, only field names: codes stay out of logs and conversations.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import Any

MAX_TIMES = 512
MIN_CARRIER, MAX_CARRIER = 30000, 60000
MAX_ON, MAX_OFF = 20000, 500000  # same limits as firmware/myharmony/protocol.h
FRAME_GAP = 10000  # an off time this long ends a frame


@dataclass(frozen=True)
class Signal:
    """A press plays intro once; holding adds repeat for as long as it lasts."""
    carrier: int
    intro: list[int]
    repeat: list[int]


FIELDS: dict[str, dict[str, int]] = {  # protocol -> field -> largest value
    "nec": {"address": 0xFF, "command": 0xFF},
    "nec_ext": {"address": 0xFFFF, "command": 0xFFFF},
    "denon": {"address": 0x1F, "command": 0xFF},
    "kaseikyo": {"vendor": 0xFFFF, "genre1": 0xF, "genre2": 0xF, "data": 0x3FF, "id": 3},
    "sirc": {"bits": 20, "address": 0x1FFF, "command": 0x7F},
}
SIRC_ADDRESS_BITS = {12: 5, 15: 8, 20: 13}


def _times_problem(times: Any) -> str | None:
    if not isinstance(times, list) or not times or len(times) % 2 or len(times) > MAX_TIMES:
        return f"must be a list of on/off pairs, at most {MAX_TIMES} times"
    if any(type(t) is not int or t <= 0 for t in times):
        return "every time must be a whole number above 0"
    if max(times[::2]) > MAX_ON or max(times[1::2]) > MAX_OFF:
        return f"on times go up to {MAX_ON} and off times up to {MAX_OFF}"
    return None


def problem(action: dict) -> str | None:
    """Why this is not a usable code, or None."""
    protocol = action.get("protocol")
    if protocol == "raw":
        fields = {"carrier", "intro", "repeat"}
    elif isinstance(protocol, str) and protocol in FIELDS:
        fields = set(FIELDS[protocol])
    else:
        return f"protocol must be one of {', '.join([*FIELDS, 'raw'])}"
    given = set(action) - {"protocol"}
    if missing := sorted(fields - given):
        return f"{protocol} code: missing {', '.join(missing)}"
    if extra := sorted(map(str, given - fields)):
        return f"{protocol} code: unknown field {', '.join(extra)}"
    if protocol == "raw":
        carrier = action["carrier"]
        if type(carrier) is not int or not MIN_CARRIER <= carrier <= MAX_CARRIER:
            return f"raw code: carrier must be {MIN_CARRIER} to {MAX_CARRIER}"
        for name in ("intro", "repeat"):
            if p := _times_problem(action[name]):
                return f"raw code: {name} {p}"
        return None
    for name, top in FIELDS[protocol].items():
        if type(action[name]) is not int or not 0 <= action[name] <= top:
            return f"{protocol} code: {name} is out of range"
    if protocol == "sirc":
        if action["bits"] not in SIRC_ADDRESS_BITS:
            return "sirc code: bits must be 12, 15 or 20"
        if action["address"] >> SIRC_ADDRESS_BITS[action["bits"]]:
            return "sirc code: address is out of range for its bits"
    return None


def label(action: dict) -> str:
    return str(action.get("protocol", "none"))


# ---- encoding ---------------------------------------------------------------


def _spaces(value: int, n: int, mark: int, zero: int, one: int) -> list[int]:
    out = []
    for i in range(n):
        out += [mark, one if value >> i & 1 else zero]
    return out


def _fill(times: list[int], period: int) -> list[int]:
    """Add the last off time so the frame takes `period` in total."""
    return [*times, period - sum(times)]


def _nec_value(a: dict) -> int:
    if a["protocol"] == "nec_ext":
        return a["address"] | a["command"] << 16
    addr, cmd = a["address"], a["command"]
    return addr | (addr ^ 0xFF) << 8 | cmd << 16 | (cmd ^ 0xFF) << 24


def _nec(a: dict) -> Signal:
    frame = [9000, 4500, *_spaces(_nec_value(a), 32, 560, 560, 1690), 560]
    return Signal(38000, _fill(frame, 110000), _fill([9000, 2250, 560], 110000))


def _denon(a: dict) -> Signal:
    def frame(command: int, tail: int) -> list[int]:
        value = a["address"] | command << 5 | tail << 13
        return [*_spaces(value, 15, 264, 792, 1848), 264, 43560]
    pair = frame(a["command"], 0) + frame(a["command"] ^ 0xFF, 3)
    return Signal(38000, pair, pair)


def _kaseikyo_bytes(a: dict) -> bytes:
    b0, b1 = a["vendor"] & 0xFF, a["vendor"] >> 8
    p = b0 ^ b1
    b2 = (p ^ p >> 4) & 0xF | a["genre1"] << 4
    b3 = a["genre2"] | (a["data"] & 0xF) << 4
    b4 = a["data"] >> 4 | a["id"] << 6
    return bytes([b0, b1, b2, b3, b4, b2 ^ b3 ^ b4])


def _kaseikyo(a: dict) -> Signal:
    value = int.from_bytes(_kaseikyo_bytes(a), "little")
    frame = [3456, 1728, *_spaces(value, 48, 432, 432, 1296), 432, 74000]
    return Signal(37000, frame, frame)


def _sirc(a: dict) -> Signal:
    value = a["command"] | a["address"] << 7
    times = [2400]
    for i in range(a["bits"]):
        times += [600, 1200 if value >> i & 1 else 600]
    frame = _fill(times, 45000)
    return Signal(40000, frame * 3, frame)


def _raw(a: dict) -> Signal:
    return Signal(a["carrier"], list(a["intro"]), list(a["repeat"]))


ENCODERS = {"nec": _nec, "nec_ext": _nec, "denon": _denon, "kaseikyo": _kaseikyo,
            "sirc": _sirc, "raw": _raw}


def encode(action: dict) -> Signal:
    if p := problem(action):
        raise ValueError(p)
    return ENCODERS[action["protocol"]](action)


# ---- decoding ---------------------------------------------------------------


def _near(t: int, want: int) -> bool:
    return abs(t - want) <= max(want * 0.2, 100)


def _closest(t: int, short: int, long: int) -> int | None:
    """0 for the short time, 1 for the long one, None when it is neither."""
    bit = int(abs(t - long) < abs(t - short))
    return bit if _near(t, long if bit else short) else None


def _read(frame: list[int], n: int, mark: int, zero: int, one: int) -> int | None:
    """n space-coded bits plus the stop mark, and nothing else."""
    if len(frame) != 2 * n + 1 or not all(_near(t, mark) for t in frame[::2]):
        return None
    value = 0
    for i, space in enumerate(frame[1::2]):
        bit = _closest(space, zero, one)
        if bit is None:
            return None
        value |= bit << i
    return value


def _header(frame: list[int], on: int, off: int) -> bool:
    return len(frame) > 2 and _near(frame[0], on) and _near(frame[1], off)


def _is_nec_repeat(frame: list[int]) -> bool:
    return len(frame) == 3 and _header(frame, 9000, 2250) and _near(frame[2], 560)


def _un_nec(frame: list[int]) -> dict | None:
    if not _header(frame, 9000, 4500):
        return None
    v = _read(frame[2:], 32, 560, 560, 1690)
    if v is None:
        return None
    b = v.to_bytes(4, "little")
    if b[0] ^ b[1] == 0xFF and b[2] ^ b[3] == 0xFF:
        return {"protocol": "nec", "address": b[0], "command": b[2]}
    return {"protocol": "nec_ext", "address": v & 0xFFFF, "command": v >> 16}


def _un_kaseikyo(frame: list[int]) -> dict | None:
    if not _header(frame, 3456, 1728):
        return None
    v = _read(frame[2:], 48, 432, 432, 1296)
    if v is None:
        return None
    b = v.to_bytes(6, "little")
    action = {"protocol": "kaseikyo", "vendor": b[0] | b[1] << 8, "genre1": b[2] >> 4,
              "genre2": b[3] & 0xF, "data": b[3] >> 4 | (b[4] & 0x3F) << 4, "id": b[4] >> 6}
    return action if _kaseikyo_bytes(action) == b else None  # both parities


def _un_sirc(frame: list[int]) -> dict | None:
    n = (len(frame) - 1) // 2
    if n not in SIRC_ADDRESS_BITS or len(frame) != 2 * n + 1 or not _near(frame[0], 2400):
        return None
    value = 0
    for i in range(n):
        off, on = frame[1 + 2 * i], frame[2 + 2 * i]
        bit = _closest(on, 600, 1200)
        if bit is None or not _near(off, 600):
            return None
        value |= bit << i
    return {"protocol": "sirc", "bits": n, "address": value >> 7, "command": value & 0x7F}


def _un_denon(frames: list[list[int]]) -> dict | None:
    """Only a normal frame next to its inverted one counts: a single frame has no check."""
    values = [_read(f, 15, 264, 792, 1848) for f in frames]
    if None in values or len(values) < 2:
        return None
    found = set()
    for a, b in pairwise(values):
        if b >> 13 == 0:
            a, b = b, a
        if a >> 13 != 0 or b >> 13 != 3 or a & 0x1F != b & 0x1F or (a ^ b) >> 5 & 0xFF != 0xFF:
            return None
        found.add((a & 0x1F, a >> 5 & 0xFF))
    if len(found) != 1:
        return None
    address, command = found.pop()
    return {"protocol": "denon", "address": address, "command": command}


def decode(frames: list[list[int]], gaps: list[int]) -> dict | None:
    """The code in one recorded button press, or None when no known format fits every frame."""
    if frames and not _is_nec_repeat(frames[0]):
        frames = [f for f in frames if not _is_nec_repeat(f)]
    if not frames:
        return None
    if denon := _un_denon(frames):
        return denon
    for read in (_un_nec, _un_kaseikyo, _un_sirc):
        found = [read(f) for f in frames]
        if found[0] is not None and all(f == found[0] for f in found):
            return found[0]
    return None


# ---- recordings ---------------------------------------------------------------


def split_frames(times: list[int]) -> tuple[list[list[int]], list[int]]:
    """Cut a list of times at long pauses: frames without their gaps, and the gaps."""
    frames, gaps, current = [], [], []
    for i, t in enumerate(times):
        if i % 2 and t >= FRAME_GAP:
            frames.append(current)
            gaps.append(t)
            current = []
        else:
            current.append(t)
    if current:
        if len(current) % 2 == 0:
            current.pop()  # a short off time at the very end belongs to no frame
        frames.append(current)
        gaps.append(100000)
    return frames, gaps


def raw_action(frames: list[list[int]], gaps: list[int], carrier: int = 38000) -> dict:
    """Replay as recorded: the first frame, then the second while held (the first if alone)."""
    intro = [*frames[0], gaps[0]]
    repeat = [*frames[1], gaps[1]] if len(frames) > 1 else list(intro)
    return {"protocol": "raw", "carrier": carrier, "intro": intro, "repeat": repeat}


def same_raw(a: dict, b: dict) -> bool:
    """Two recordings of the same button: same shape, each time within 20 %."""
    x, y = a["intro"][:-1], b["intro"][:-1]  # the gap depends on how long it was pressed
    return len(x) == len(y) and all(abs(s - t) <= 0.2 * max(s, t) for s, t in zip(x, y, strict=True))
