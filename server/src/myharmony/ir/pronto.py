"""Read codes written as Pronto hex: a carrier, and a button press as on/off times.

Messages never contain the text they complain about: codes stay out of logs."""

from __future__ import annotations

from typing import Any

from myharmony.ir.codes import decode, problem, raw_action, split_frames

UNIT = 0.241246  # µs; the second word is the carrier's period in these
MAX_TEXT = 8000
MAX_COMMANDS = 1000
# These open a TV's factory menus, or change what an Apple TV is paired with.
REFUSED = frozenset({"In-Start", "In-Stop", "ServiceMenu", "Pair", "UnPair", "Reboot"})
_REFUSED = frozenset(name.casefold() for name in REFUSED)


def parse(text: str) -> tuple[int, list[int], list[int]]:
    """(carrier in Hz, times sent once, times repeated while held)."""
    unreadable = ValueError("unreadable timings")
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise unreadable
    try:
        words = [int(w, 16) for w in text.split()]
    except ValueError:
        raise unreadable from None
    if len(words) < 6 or words[0] != 0 or words[1] == 0 or min(words) < 0:
        raise unreadable
    period = words[1] * UNIT
    times = [round(w * period) for w in words[4:]]
    once = 2 * words[2]
    if len(times) != once + 2 * words[3]:
        raise unreadable
    return round(1e6 / period), times[:once], times[once:]


def _action(entry: dict[str, Any]) -> dict:
    carrier, once, repeat = parse(entry.get("pronto"))
    times = once or repeat
    if once and entry.get("prontoRepeat"):
        times = once + parse(entry["prontoRepeat"])[2]
    frames, gaps = split_frames(times)
    action = decode(frames, gaps) or raw_action(frames, gaps, carrier)
    if p := problem(action):
        raise ValueError(p)
    return action


def actions(commands: list[dict[str, Any]]) -> tuple[dict[str, dict], dict[str, str]]:
    """({name: action}, {name: why it can't be used}). The first of two equal names wins."""
    if not commands or len(commands) > MAX_COMMANDS:
        raise ValueError(f"needs 1 to {MAX_COMMANDS} commands")
    if any(not isinstance(c.get("name"), str) or not c["name"] for c in commands):
        raise ValueError("every command needs a name")
    usable: dict[str, dict] = {}
    unusable: dict[str, str] = {}
    for entry in commands:
        name = entry["name"]
        if name.casefold() in _REFUSED:
            continue
        if name in usable:
            unusable[name] = "duplicate name"
            continue
        try:
            usable[name] = _action(entry)
        except ValueError as e:
            unusable[name] = str(e)
    return usable, unusable
