"""What is wrong with a remote's folder, in plain words.

The web page puts the drawing into itself, so only plain shapes are allowed: a list of what
may be there, not of what may not."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

from myharmony.buttons import BUTTONS
from myharmony.remotes import Remote

SVG = "{http://www.w3.org/2000/svg}"
ELEMENTS = frozenset({"svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline",
                      "polygon", "text", "tspan", "title"})
ATTRIBUTES = frozenset({
    "id", "viewBox", "role", "transform", "d", "points", "x", "y", "x1", "x2", "y1", "y2",
    "dx", "dy", "cx", "cy", "r", "rx", "ry", "width", "height", "fill", "fill-rule", "stroke",
    "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "opacity",
    "fill-opacity", "stroke-opacity", "font-family", "font-size", "font-weight", "font-style",
    "text-anchor", "letter-spacing"})
MAX_DRAWING = 200_000


def _description(path: Path) -> tuple[Remote | None, list[str]]:
    if not path.is_file():
        return None, ["remote.json is missing"]
    try:
        raw = json.loads(path.read_text())
    except ValueError:
        return None, ["remote.json: not valid JSON"]
    try:
        return Remote.model_validate(raw), []
    except ValidationError as e:
        return None, [f"remote.json: {'.'.join(map(str, err['loc']))}: {err['msg']}"
                      for err in e.errors()]


def _drawing(path: Path) -> tuple[list[str] | None, list[str]]:
    """(the ids in the drawing, problems)"""
    if not path.is_file():
        return None, ["drawing.svg is missing"]
    text = path.read_text()
    if len(text) > MAX_DRAWING:
        return None, [f"drawing: larger than {MAX_DRAWING} characters"]
    if "<!" in text or "<?" in text:
        return None, ["drawing: comments, CDATA, DOCTYPE and <? ?> are not allowed"]
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        return None, [f"drawing: not valid XML ({e})"]
    if root.tag != f"{SVG}svg":
        return None, ['drawing: must start with <svg xmlns="http://www.w3.org/2000/svg">']
    problems, ids = [], []
    if "viewBox" not in root.attrib:
        problems.append("drawing: <svg> needs a viewBox")
    for element in root.iter():
        name = element.tag.removeprefix(SVG)
        if name not in ELEMENTS:
            problems.append(f"drawing: <{name}> is not allowed")
            continue
        for attribute, value in element.attrib.items():
            plain = attribute.rsplit("}", 1)[-1]
            if attribute not in ATTRIBUTES:
                problems.append(f"drawing: attribute '{plain}' of <{name}> is not allowed")
            elif re.search(r"url\s*\(|:\s*//|javascript", value, re.IGNORECASE):
                problems.append(f"drawing: '{plain}' of <{name}> must not use url( or links")
        if "id" in element.attrib:
            ids.append(element.attrib["id"])
    problems += [f"drawing: id '{i}' is used twice" for i, n in Counter(ids).items() if n > 1]
    problems += [f"drawing: id '{i}' is neither 'screen' nor 'key-...'"
                 for i in dict.fromkeys(ids) if i != "screen" and not i.startswith("key-")]
    return ids, problems


def _match(remote: Remote, ids: list[str]) -> list[str]:
    """Problems between the description and the drawing."""
    problems = []
    screen_keys = remote.screen.keys if remote.screen else []
    described = [("button", k.key) for k in remote.buttons]
    described += [("fixed key", k.key) for k in remote.fixed]
    described += [("screen key", k) for k in screen_keys]
    for kind, key in described:
        if f"key-{key}" not in ids:
            problems.append(f"{kind} '{key}': no shape with id=\"key-{key}\" in the drawing")
    known = {f"key-{key}" for _, key in described}
    problems += [f"drawing: shape '{i}' has no button" for i in dict.fromkeys(ids)
                 if i.startswith("key-") and i not in known]
    if remote.screen and "screen" not in ids:
        problems.append('drawing: no shape with id="screen"')
    if not remote.screen and "screen" in ids:
        problems.append("drawing: has a screen, but remote.json describes none")
    return problems


def _buttons(remote: Remote) -> list[str]:
    problems = []
    for b in remote.buttons:
        if b.function not in BUTTONS:
            problems.append(f"button '{b.key}': unknown function '{b.function}' "
                            "(the names are in src/myharmony/buttons.py)")
    for function, n in Counter(b.function for b in remote.buttons).items():
        if n > 1:
            keys = ", ".join(b.key for b in remote.buttons if b.function == function)
            problems.append(f"function '{function}' is on two buttons: {keys}")
    keys = [k.key for k in (*remote.buttons, *remote.fixed)]
    keys += remote.screen.keys if remote.screen else []
    return problems + [f"key '{k}' is described twice" for k, n in Counter(keys).items() if n > 1]


def check_folder(path: Path) -> list[str]:
    """Every problem of one remote's folder; an empty list means it is good."""
    path = Path(path)
    remote, problems = _description(path / "remote.json")
    ids, more = _drawing(path / "drawing.svg")
    problems += more
    if remote is not None:
        if remote.id != path.resolve().name:
            problems.append(f"the id '{remote.id}' differs from the folder's name "
                            f"'{path.resolve().name}'")
        problems += _buttons(remote)
        if ids is not None:
            problems += _match(remote, ids)
    return problems
