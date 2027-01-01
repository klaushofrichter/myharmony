"""Stands in for tools/afterglow-bridge: same commands and answers, no remote, no Afterglow.

    fake_bridge.py STATE.json <command> ...

STATE holds `remote` (what is on it), `remotes` (what is connected), `calls`, and `fail`:
{command: error}, plus switches a test sets: `lose_button`, `bad_write`, `flaky_backup`,
`empty_backup`, `slow_write`, `slow_backup`, `no_object` (a command), `remotes_after_backup`."""

import hashlib
import json
import sys
import time
from pathlib import Path


def steps(names, given):
    return [[names[s["device"]], s["command"]] for s in given if s["kind"] == "command"
            for _ in range(s["repeat"])]


def description(export):
    names = {d["id"]: d["name"] for d in export["devices"]}
    always = {d["id"] for d in export["devices"]
              if d["power"].get("always_on") or not (d["power"].get("on") or d["power"].get("off")
                                                     or d["power"].get("toggle"))}
    return {"devices": list(names.values()), "activities": [{
        "label": a["label"], "on": [names[d] for d in a["devices"] if d not in always],
        "start": [[names[d], f"input {t['input']}"] for d, t in a["devices"].items() if t["input"]]
        + steps(names, a["on_start"]),
        "screen": [e["label"] for e in a["screen"]],
        "buttons": {k: steps(names, s) for k, s in a["buttons"].items()}}
        for a in export["activities"]]}


def total(text):
    return {"sha256": hashlib.sha256(text.encode()).hexdigest(), "bytes": len(text)}


def answer(state, command, args):
    if command == "setup":
        return {"ready": True}
    if command == "identify":
        later = state.get("remotes_after_backup")
        return {"remotes": state["remotes"] if later is None or "backup" not in state["calls"]
                else later}
    if command == "build":
        Path(args[1]).write_text(Path(args[0]).read_text())
        return {"bytes": 1000, "limit": 327680, "cut": state.get("cut", {})}
    if command == "describe":
        read = description(json.loads(Path(args[0]).read_text()))
        for act in read["activities"]:
            act["label"] = state.get("cut", {}).get(act["label"], act["label"])
        if state.get("lose_button"):
            read["activities"][0]["buttons"].pop("ok")
        return read
    if command == "backup":
        time.sleep(state.get("slow_backup", 0))
        text = "" if state.get("empty_backup") else state["remote"]
        if state.get("flaky_backup"):
            text += str(len(state["calls"]))
        Path(args[0]).write_text(text)
        return total(text)
    if command == "write":
        time.sleep(state.get("slow_write", 0))
        text = Path(args[0]).read_text()
        state["remote"] = text[:-5] if state.get("bad_write") else text
        return total(text) | {"verified": True}
    assert command == "same"
    return {"same": Path(args[0]).read_text() == Path(args[1]).read_text()}


def main():
    file, command, *args = sys.argv[1:]
    state = json.loads(Path(file).read_text())
    state["calls"].append(command)
    error = state.get("fail", {}).get(command)
    result = {"error": error} if error else answer(state, command, args)
    if state.get("no_object") == command:
        result = []
    replaced = Path(file).with_suffix(f".{command}.tmp")  # a test may be reading it
    replaced.write_text(json.dumps(state))
    replaced.replace(file)
    print("working", file=sys.stderr)
    print(json.dumps(result))
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
