"""Remote descriptions: every folder in the package passes, and the check names each mistake."""

import json
import shutil
from pathlib import Path

import pytest

from myharmony import remotes
from myharmony.remotes.__main__ import main
from myharmony.remotes.check import check_folder

FOLDERS = sorted(p.parent for p in Path(remotes.__file__).parent.glob("*/remote.json"))


@pytest.mark.parametrize("folder", FOLDERS, ids=lambda p: p.name)
def test_every_remote_passes(folder):
    assert check_folder(folder) == []


def test_both_remotes_are_there():
    found = remotes.load_all()
    assert list(found) == ["harmony-550", "harmony-smart-control"]
    r550, smart = found.values()
    assert (r550.screen.columns, r550.screen.rows, r550.screen.chars) == (2, 2, 9)
    assert r550.loader.profile == "harmony-550" and r550.name == "Harmony 550"
    assert smart.screen is None and smart.loader is None
    does = {k.key: k.function for k in r550.buttons}
    assert does["prev"] == "Back" and does["a"] == "A" and does["page-up"] == "PageUp"
    assert {k.key: k.does for k in r550.fixed}["screen-left"] == "page-back"
    assert remotes.drawing("harmony-550").startswith("<svg")


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "toy"
    f.mkdir()
    (f / "remote.json").write_text(json.dumps({
        "schema": 1, "id": "toy", "name": "Toy", "notes": "Made up.",
        "buttons": [{"key": "mute", "function": "Mute", "label": "Mute"},
                    {"key": "ok", "function": "Select", "label": "OK"}],
        "fixed": [{"key": "power", "does": "off", "label": "Power"}],
        "screen": {"columns": 1, "rows": 2, "chars": 9, "keys": ["s1", "s2"]}}))
    shapes = "".join(f'<g id="key-{k}"><circle cx="1" cy="1" r="1" fill="#fff"/></g>'
                     for k in ("mute", "ok", "power", "s1", "s2"))
    (f / "drawing.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9">'
        f'<title>Toy</title><rect id="screen" width="5" height="5"/>{shapes}</svg>')
    return f


def test_the_toy_is_good(folder):
    assert check_folder(folder) == []


def described(folder, **change):
    path = folder / "remote.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | change))


def drawn(folder, old, new):
    path = folder / "drawing.svg"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def button(key, function):
    return {"key": key, "function": function, "label": "x"}


@pytest.mark.parametrize(("change", "problem"), [
    ({"buttons": [button("mute", "Mute")]}, "drawing: shape 'key-ok' has no button"),
    ({"buttons": [button("mute", "Mute"), button("ok", "Select"), button("red", "Red")]},
     "button 'red': no shape with id=\"key-red\" in the drawing"),
    ({"buttons": [button("mute", "Mute"), button("ok", "Selekt")]},
     "button 'ok': unknown function 'Selekt'"),
    ({"buttons": [button("mute", "Mute"), button("ok", "Mute")]},
     "function 'Mute' is on two buttons: mute, ok"),
    ({"fixed": [{"key": "power", "does": "off", "label": "P"},
                {"key": "ok", "does": "none", "label": "OK"}]}, "key 'ok' is described twice"),
    ({"id": "other"}, "the id 'other' differs from the folder's name 'toy'"),
    ({"screen": {"columns": 1, "rows": 2, "chars": 9, "keys": ["s1", "s2", "s3"]}},
     "screen key 's3': no shape with id=\"key-s3\" in the drawing"),
    ({"schema": 2}, "schema: "), ({"extra": 1}, "extra: "),
    ({"buttons": [{"key": "mute"}]}, "buttons.0.function: ")])
def test_problems_of_the_description(folder, change, problem):
    described(folder, **change)
    assert any(p.startswith((f"remote.json: {problem}", problem))
               for p in check_folder(folder)), check_folder(folder)


def test_screen_and_drawing_belong_together(folder):
    drawn(folder, 'id="screen"', "")
    assert check_folder(folder) == ['drawing: no shape with id="screen"']
    described(folder, screen=None)
    assert "drawing: shape 'key-s1' has no button" in check_folder(folder)


@pytest.mark.parametrize(("bad", "word"), [
    ("<script>1</script>", "<script>"), ('<image href="x"/>', "<image>"),
    ("<style>a{}</style>", "<style>"), ("<foreignObject/>", "<foreignObject>"),
    ('<a href="x"/>', "<a>"), ('<circle onclick="x"/>', "onclick"),
    ('<path style="x"/>', "style"), ('<g class="x"/>', "class"),
    ('<path xmlns:l="http://www.w3.org/1999/xlink" l:href="x"/>', "href"),
    ('<path fill="url(#x)"/>', "url("), ('<path id="other"/>', "id 'other'"),
    ('<path id="key-ok"/>', "'key-ok' is used twice"),
    ("<!-- x -->", "comments"), ("<![CDATA[x]]>", "comments"),
    ('<x:g xmlns:x="http://other"/>', "<{http://other}g>")])
def test_only_plain_shapes(folder, bad, word):
    drawn(folder, "</svg>", bad + "</svg>")
    problems = check_folder(folder)
    assert len(problems) == 1 and word in problems[0], problems


@pytest.mark.parametrize("text", ["<!DOCTYPE svg><svg/>", "<?x y?><svg/>", "<svg><g></svg>",
                                  "", "<html/>"])
def test_drawings_that_are_not_drawings(folder, text):
    (folder / "drawing.svg").write_text(text)
    assert check_folder(folder)


def test_missing_and_broken_files(folder):
    (folder / "remote.json").write_text("{")
    assert check_folder(folder) == ["remote.json: not valid JSON"]
    (folder / "remote.json").unlink()
    (folder / "drawing.svg").unlink()
    assert check_folder(folder) == ["remote.json is missing", "drawing.svg is missing"]


def test_command(folder, capsys):
    assert main(["check"]) == 0
    assert "harmony-550: good" in capsys.readouterr().out
    assert main(["check", str(folder)]) == 0
    described(folder, id="other")
    assert main(["check", str(folder)]) == 1
    assert "differs from the folder's name" in capsys.readouterr().out
    shutil.rmtree(folder)
    assert main(["check", str(folder)]) == 1
