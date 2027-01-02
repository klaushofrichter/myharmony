"""A Denon or Marantz receiver over the network: its published control protocol, TCP port 23.

Commands are two letters and a value ("SIMPLAY"), ended by CR. The receiver answers a question
("SI?"), and reports every change, in the same form. It does not say that it took a command, so
each command is followed by a question."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from myharmony.drivers.base import DriverError

log = logging.getLogger(__name__)
GAP_S = 0.05  # the protocol wants this much between two messages
AFTER_ON_S = 1.0  # and this much after switching it on
CONNECT_S = 3
ANSWER_S = 3.0  # usually 0.1, but it says nothing for up to 2 s while it changes the input
LIMIT_S = 4.0  # for the receiver to do what it was told
IDLE_S = 10.0  # then the connection is closed: older receivers allow only one

FAMILIES = ("PW", "ZM", "SI", "MV", "MU", "MS", "MN", "NS")  # not SY (locks), UG, RM (service)
SETTING = ("PW", "ZM", "SI", "MU")  # the receiver reports exactly what was sent
ACTION = re.compile(rf"(?:{'|'.join(FAMILIES)})[A-Z0-9/ :.+-]{{1,25}}")

# our command -> what to send
COMMANDS: dict[str, dict[str, str]] = {
    "PowerOn": {"send": "PWON"}, "PowerOff": {"send": "PWSTANDBY"},
    "VolumeUp": {"send": "MVUP"}, "VolumeDown": {"send": "MVDOWN"}, "Mute": {"toggle": "MU"},
    "DirectionUp": {"send": "MNCUP"}, "DirectionDown": {"send": "MNCDN"},
    "DirectionLeft": {"send": "MNCLT"}, "DirectionRight": {"send": "MNCRT"},
    "Select": {"send": "MNENT"}, "Back": {"send": "MNRTN"}, "Option": {"send": "MNOPT"},
    "Info": {"send": "MNINF"},
    "InputMediaPlayer": {"send": "SIMPLAY"}, "Input8K": {"send": "SI8K"},
    "InputGame": {"send": "SIGAME"}, "InputBluRay": {"send": "SIBD"}, "InputDvd": {"send": "SIDVD"},
    "InputCblSat": {"send": "SISAT/CBL"}, "InputTvAudio": {"send": "SITV"},
    "InputAux": {"send": "SIAUX1"}, "InputAux1": {"send": "SIAUX1"}, "InputAux2": {"send": "SIAUX2"},
    "InputCd": {"send": "SICD"}, "InputPhono": {"send": "SIPHONO"},
    "InputTuner": {"send": "SITUNER"}, "InputBluetooth": {"send": "SIBT"},
    "InputHeos": {"send": "SINET"},
}


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


_BY_NAME = {_plain(name): action for name, action in COMMANDS.items()}


def action_for(command: str) -> dict[str, str] | None:
    """The action for a command by its name, as "InputBlu-ray" or "InputBluRay"."""
    action = _BY_NAME.get(_plain(command))
    return dict(action) if action else None


class _Lost(Exception):
    """The connection ended while the receiver should have answered."""


class _Connection:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self._writer = writer
        self._last: dict[str, str] = {}  # what was heard since the last question, by family
        self._news = asyncio.Event()
        self._not_before = 0.0
        self.open = True
        self._task = asyncio.create_task(self._listen(reader))

    async def _listen(self, reader: asyncio.StreamReader) -> None:
        try:
            while True:
                text = (await reader.readuntil(b"\r"))[:-1].decode("ascii", "replace").strip()
                if not text.startswith("MVMAX"):
                    self._last[text[:2]] = text[2:]
                    self._news.set()
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, OSError):
            pass
        finally:
            self.close()

    def close(self) -> None:
        self.open = False
        self._news.set()
        self._writer.close()

    async def say(self, text: str) -> None:
        loop = asyncio.get_running_loop()
        await asyncio.sleep(max(0.0, self._not_before - loop.time()))
        if not self.open:
            raise _Lost
        self._writer.write(text.encode("ascii") + b"\r")
        self._not_before = loop.time() + (AFTER_ON_S if text == "PWON" else GAP_S)

    async def ask(self, family: str, want: str | None = None) -> str | None:
        """What the receiver says, or None if it says nothing. want: wait for this answer, and
        give another one only if it does not come."""
        self._last.pop(family, None)
        await self.say(f"{family}?")
        try:
            async with asyncio.timeout(ANSWER_S):
                while (said := self._last.get(family)) is None or want not in (None, said):
                    if not self.open:
                        raise _Lost
                    self._news.clear()
                    await self._news.wait()
        except TimeoutError:
            pass
        return self._last.get(family)


class DenonAvrDriver:
    name = "denon_avr"

    def __init__(self, host: str, port: int = 23):
        self._host, self._port = host, port
        self._connection: _Connection | None = None
        self._idle: asyncio.TimerHandle | None = None

    def problem(self, device_id: str, action: dict[str, Any], *, command: str) -> str | None:
        if not action:
            return f"no network command yet for {device_id}.{command}"
        if action == {"toggle": "MU"}:
            return None
        text = action.get("send")
        if set(action) != {"send"} or not isinstance(text, str) or not ACTION.fullmatch(text):
            return f"{device_id}.{command} is not a command that can be sent to the receiver"
        return None

    async def send(self, device_id: str, action: dict[str, Any], *, command: str) -> None:
        what = f"{device_id}.{command}"
        if p := self.problem(device_id, action, command=command):
            raise DriverError(p)
        try:
            await self._send(await self._connected(), action, what)
        except (_Lost, OSError):
            raise DriverError(f"{what}: the connection to the receiver was lost") from None

    async def _send(self, link: _Connection, action: dict[str, Any], what: str) -> None:
        silent = DriverError(f"{what}: the receiver did not answer")
        if "toggle" in action:
            now = await link.ask("MU")
            if now is None:
                raise silent
            text = "MUOFF" if now == "ON" else "MUON"
        else:
            text = action["send"]
        family, value = text[:2], text[2:]
        if family not in SETTING:
            await link.say(text)
            power = await link.ask("PW")
            if power is None:
                raise silent
            if power != "ON":
                raise DriverError(f"{what}: the receiver is off")
            return
        loop = asyncio.get_running_loop()
        end = loop.time() + LIMIT_S
        while True:  # while it wakes up, it may miss a command
            await link.say(text)
            said = await link.ask(family, want=value)
            if said == value:
                return
            if said is None:
                raise silent
            if loop.time() >= end:
                raise DriverError(f"{what}: the receiver did not follow, it is still on {said}")

    async def get_state(self, device_id: str) -> dict[str, str] | None:
        """input: the receiver's own name for it, such as MPLAY."""
        try:
            link = await self._connected()
            power, source, mute = [await link.ask(f) for f in ("PW", "SI", "MU")]
        except (DriverError, _Lost, OSError):
            return None
        if power is None or source is None or mute is None:
            return None
        return {"power": "on" if power == "ON" else "off", "input": source, "mute": mute.lower()}

    async def hold_start(self, device_id: str, action: dict[str, Any], *, command: str) -> bool:
        return False  # the protocol has no such thing

    async def hold_stop(self, device_id: str, action: dict[str, Any], *, command: str) -> None:
        return None

    async def _connected(self) -> _Connection:
        if self._connection is None or not self._connection.open:
            try:
                async with asyncio.timeout(CONNECT_S):
                    self._connection = _Connection(
                        *await asyncio.open_connection(self._host, self._port))
            except OSError as e:  # TimeoutError is one too
                log.warning("cannot connect to the receiver: %s", type(e).__name__)
                raise DriverError(
                    "cannot reach the receiver over the network. Is its setting Network > "
                    "Network Control on \"Always On\", and has its address changed?") from None
        if self._idle is not None:
            self._idle.cancel()
        self._idle = asyncio.get_running_loop().call_later(IDLE_S, self._connection.close)
        return self._connection
