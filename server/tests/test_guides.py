"""The guides for people and agents who extend this project cannot go stale silently."""

import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from myharmony.buttons import BUTTONS

ROOT = Path(__file__).parents[2]
GUIDES = ["AGENTS.md", "docs/extending/add-a-remote.md", "docs/extending/add-a-device.md",
          "docs/extending/add-a-driver.md"]
TOP = ("server/", "web/", "firmware/", "docs/", "tools/", ".github/")
COMMAND = "python -m myharmony"


def text(guide):
    return (ROOT / guide).read_text()


def blocks(guide):
    return re.findall(r"^```\w*\n(.*?)^```", text(guide), re.DOTALL | re.MULTILINE)


def prose(guide):
    return re.sub(r"^```.*?^```", "", text(guide), flags=re.DOTALL | re.MULTILINE)


@pytest.mark.parametrize("guide", GUIDES)
def test_links_and_paths_exist(guide):
    links = [link.split("#")[0] for link in re.findall(r"\]\(([^)]+)\)", prose(guide))
             if "://" not in link and not link.startswith("#")]
    paths = [p for p in re.findall(r"`([^`\s]+)`", prose(guide))
             if p.startswith(TOP) and "<" not in p]
    missing = [link for link in links if not (ROOT / guide).parent.joinpath(link).exists()]
    missing += [p for p in paths if not (ROOT / p).exists()]
    assert not missing


def test_agents_md_leads_to_every_guide():
    for guide in GUIDES[1:]:
        assert f"]({guide})" in text("AGENTS.md")
    assert "](AGENTS.md)" in text("README.md")


def test_commands_run():
    lines = [line.strip() for g in GUIDES for b in blocks(g) for line in b.splitlines()]
    commands = {line.split("#")[0].strip().removeprefix(".venv/bin/") for line in lines
                if line.removeprefix(".venv/bin/").startswith(COMMAND)}
    assert len(commands) >= 2
    for command in commands:
        done = subprocess.run([sys.executable, *shlex.split(command)[1:]], cwd=ROOT / "server",
                              capture_output=True, text=True, timeout=30, check=False)
        assert done.returncode == 0, (command, done.stderr)


@pytest.mark.parametrize("guide", GUIDES)
def test_button_names_exist(guide):
    """A word written like a button, next to the word button or function, is one."""
    named = re.findall(r'"function": "(\w+)"', text(guide))
    named += re.findall(r"(?:button|function) `(\w+)`", prose(guide))
    assert set(named) <= set(BUTTONS)
