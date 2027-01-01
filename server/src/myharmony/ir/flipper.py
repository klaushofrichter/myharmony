"""Read Flipper .ir files, the format of the public IR code collections."""

from __future__ import annotations

from myharmony.ir.codes import decode, problem, raw_action, split_frames

SIRC_BITS = {"SIRC": 12, "SIRC15": 15, "SIRC20": 20}


def _number(text: str) -> int:
    return int.from_bytes(bytes.fromhex(text), "little")


def _parsed(entry: dict[str, str]) -> dict:
    protocol = entry["protocol"]
    a, c = _number(entry["address"]), _number(entry["command"])
    if protocol == "NEC":
        return {"protocol": "nec", "address": a, "command": c}
    if protocol == "NECext":
        return {"protocol": "nec_ext", "address": a, "command": c}
    if protocol == "Kaseikyo":
        return {"protocol": "kaseikyo", "vendor": a >> 8 & 0xFFFF, "genre1": a >> 4 & 0xF,
                "genre2": a & 0xF, "data": c & 0x3FF, "id": a >> 24 & 3}
    if protocol in SIRC_BITS:
        return {"protocol": "sirc", "bits": SIRC_BITS[protocol], "address": a, "command": c}
    raise ValueError(f"{protocol} is not supported")


def _raw(entry: dict[str, str]) -> dict:
    frames, gaps = split_frames([int(t) for t in entry["data"].split()])
    return decode(frames, gaps) or raw_action(frames, gaps, int(entry["frequency"]))


def _action(entry: dict[str, str]) -> dict:
    kind = entry.get("type")
    if kind not in ("parsed", "raw"):
        raise ValueError("incomplete entry")
    try:
        action = _parsed(entry) if kind == "parsed" else _raw(entry)
    except (KeyError, IndexError):
        raise ValueError("incomplete entry") from None
    if p := problem(action):
        raise ValueError(p)
    return action


def parse(text: str) -> tuple[dict[str, dict], dict[str, str]]:
    """({name: action}, {name: why it can't be used}). The first of two equal names wins."""
    lines = [line.strip() for line in text.splitlines()]
    if "Filetype: IR signals file" not in lines:
        raise ValueError("not a Flipper IR file")
    entries: list[dict[str, str]] = []
    for line in lines:
        key, colon, value = line.partition(":")
        if not colon or line.startswith("#"):
            continue
        if key == "name":
            entries.append({})
        if entries:
            entries[-1][key] = value.strip()
    codes: dict[str, dict] = {}
    unusable: dict[str, str] = {}
    for entry in entries:
        name = entry["name"]
        if name in codes:
            unusable[name] = "duplicate name"
            continue
        try:
            codes[name] = _action(entry)
        except ValueError as e:
            # int() and fromhex() quote the value in their messages; ours never do
            ours = str(e).endswith(("supported", "entry")) or " code: " in str(e)
            unusable[name] = str(e) if ours else "unreadable entry"
    return codes, unusable
