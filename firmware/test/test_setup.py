"""setup.py with a pretend board: no hardware, no flashing."""

import importlib.util
import json
import stat
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "setup_script", Path(__file__).parents[1] / "setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)

MAC, OTHER = "aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"
PASSWORD = "correct horse battery"


class World:
    """Everything outside the script: commands, the terminal and the board."""

    def __init__(self, tmp_path):
        self.boards = [("/dev/one", MAC), ("/dev/two", OTHER)]
        self.chip_macs = {"/dev/one": MAC, "/dev/two": OTHER}
        self.flash = "16MB"
        self.answers = {"board": "1", "name": "HomeNet"}
        self.commands, self.printed, self.sent = [], [], []
        self.connects = True
        self.token_file = tmp_path / "config" / "ir-token"
        self.backups = tmp_path / "backups"

    def run(self, command):
        command = [str(c) for c in command]
        self.commands.append(command)
        if "read-flash" in command:
            Path(command[-1]).write_bytes(b"old firmware")
        if "flash-id" in command:
            port = command[command.index("--port") + 1]
            return f"MAC:                {self.chip_macs[port]}\nDetected flash size: {self.flash}\n"
        return ""

    def ask(self, question):
        return self.answers["board" if "board" in question.lower() else "name"]

    def talk(self, port, message):
        self.sent.append((port, message))
        if message["type"] == "wifi.status":
            return {"ok": True, "connected": self.connects, "address": "192.0.2.7",
                    "name": "myharmony-ee01"}
        return {"ok": True}

    def go(self):
        return setup.main(boards=lambda: self.boards, run=self.run, ask=self.ask,
                          ask_secret=lambda q: PASSWORD, talk=self.talk,
                          say=self.printed.append, sleep=lambda s: None,
                          token_file=self.token_file, backups=self.backups)

    def text(self):
        return json.dumps(self.commands) + "\n".join(map(str, self.printed))


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def verbs(world):
    words = ("flash-id", "read-flash", "write-flash")
    return [w for c in world.commands for w in words if w in c]


def test_sets_up_the_chosen_board(world):
    assert world.go() == 0
    assert verbs(world) == ["flash-id", "read-flash", "write-flash"]
    assert all("/dev/two" not in c for c in world.commands)
    (port, wifi) = world.sent[0]
    token = world.token_file.read_text().strip()
    assert port == "/dev/one"
    assert wifi == {"type": "wifi.set", "ssid": "HomeNet", "password": PASSWORD, "token": token}
    assert "ws://192.0.2.7/ws" in world.text() and str(world.token_file) in world.text()


def test_password_and_token_are_never_shown(world):
    world.go()
    token = world.token_file.read_text().strip()
    assert len(token) >= 32
    assert PASSWORD not in world.text() and token not in world.text()
    assert stat.S_IMODE(world.token_file.stat().st_mode) == 0o600


def test_keeps_an_existing_token(world):
    world.token_file.parent.mkdir()
    world.token_file.write_text("t" * 40 + "\n")
    world.go()
    assert world.sent[0][1]["token"] == "t" * 40


def test_board_swapped_after_choosing(world):
    world.chip_macs["/dev/one"] = OTHER
    assert world.go() == 1
    assert verbs(world) == ["flash-id"] and world.sent == []


def test_backup_only_once_per_board(world):
    world.go()
    assert len(list(world.backups.iterdir())) == 1
    world.commands.clear()
    world.go()
    assert verbs(world) == ["flash-id", "write-flash"]


def test_flash_size_selects_the_build(world):
    world.flash = "8MB"
    world.go()
    assert any("atoms3-lite" in part for c in world.commands for part in c)
    assert not any("t-embed" in part for c in world.commands for part in c)


def test_unknown_board_is_refused(world):
    world.flash = "4MB"
    assert world.go() == 1 and verbs(world) == ["flash-id"]


@pytest.mark.parametrize("choice", ["", "0", "3", "x"])
def test_no_valid_choice_touches_nothing(world, choice):
    world.answers["board"] = choice
    assert world.go() == 1 and world.commands == [] and world.sent == []


def test_no_board(world):
    world.boards = []
    assert world.go() == 1 and world.commands == []


def test_wifi_does_not_come_up(world):
    world.connects = False
    assert world.go() == 1
    assert "password" in world.printed[-1].lower()


def test_a_failed_flash_stops_everything(world):
    good = world.run

    def run(command):
        if "write-flash" in [str(c) for c in command]:
            raise setup.Failed("esptool failed")
        return good(command)
    world.run = run
    assert world.go() == 1 and world.sent == []
