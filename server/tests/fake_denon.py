"""A Denon receiver on the network, as its published control protocol describes it.

Assumed, not published: in standby it ignores everything but power commands and questions.
Seen on a real AVR-X2700H: questions are answered in standby too, within 80 ms. While it changes
the input it says nothing for 1.2 to 2.1 s, and then answers everything it was asked."""

from __future__ import annotations

import asyncio
from typing import Self

ANSWERED = ("PW", "ZM", "SI", "MV", "MU")


class FakeDenon:
    def __init__(self, **state: str):
        self.state = {"PW": "ON", "ZM": "ON", "SI": "GAME", "MV": "50", "MU": "OFF"} | state
        self.got: list[str] = []     # commands, without the questions
        self.asked: list[str] = []
        self.times: list[float] = []  # when each message arrived
        self.silent = False          # receives but does not answer
        self.busy_s = 0.0            # how long it says nothing when the input changes
        self._quiet_until = 0.0
        self.deaf = 0                # ignores this many commands, as while it wakes up
        self.connections = 0
        self._server = self._writer = None
        self.port = 0

    async def __aenter__(self) -> Self:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_exc) -> None:
        self._server.close()
        self.drop()
        await self._server.wait_closed()

    def drop(self) -> None:
        if self._writer is not None:
            self._writer.close()

    def knob(self, family: str, value: str) -> None:
        """Someone uses the receiver itself."""
        self.state[family] = value
        self._say(family)

    def _say(self, family: str) -> None:
        loop = asyncio.get_running_loop()
        if (wait := self._quiet_until - loop.time()) > 0:
            loop.call_later(wait, self._say, family)
            return
        if not self.silent and self._writer is not None:
            self._writer.write(f"{family}{self.state[family]}\r".encode())
            if family == "MV":
                self._writer.write(b"MVMAX 98\r")

    async def _serve(self, reader, writer) -> None:
        self.connections += 1
        self._writer = writer
        try:
            while True:
                self._do((await reader.readuntil(b"\r")).decode()[:-1])
        except (asyncio.IncompleteReadError, ConnectionError):
            writer.close()

    def _do(self, text: str) -> None:
        self.times.append(asyncio.get_running_loop().time())
        family, value = text[:2], text[2:]
        if value == "?":
            self.asked.append(family)
            return self._say(family)
        self.got.append(text)
        if self.deaf:
            self.deaf -= 1
            return None
        if family != "PW" and self.state["PW"] != "ON":
            return None
        if family == "MV" and value in ("UP", "DOWN"):
            value = str(int(self.state["MV"]) + (1 if value == "UP" else -1))
        if family in ANSWERED:
            self.state[family] = value
            if family == "SI":
                self._quiet_until = asyncio.get_running_loop().time() + self.busy_s
            self._say(family)
        return None
