"""The IR device in Python: same messages and rules as firmware/, without hardware."""

from __future__ import annotations

import asyncio
import json
from typing import Self

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed


def _bad_times(times) -> bool:
    return (not isinstance(times, list) or len(times) % 2 == 1 or len(times) > 512
            or any(type(t) is not int or not 0 < t <= (500000 if i % 2 else 20000)
                   for i, t in enumerate(times)))


class FakeBoard:
    def __init__(self, token: str = "board-token", *, protocol: int = 1, max_hold_s: float = 10,
                 quiet_s: float = 2.5):
        self.token, self.protocol, self.max_hold_s = token, protocol, max_hold_s
        self.quiet_s = quiet_s                    # a hold ends after this long without a message
        self.played: list[tuple[str, dict]] = []  # ("send" | "hold", message)
        self.hold_ends: list[str] = []            # "stop", "new signal", "link lost", "silence", "limit"
        self.seen: list[str] = []                 # every message type received
        self.clients = 0
        self.silent = False                       # receives but does not answer
        self._client = self._server = self._hold = self._quiet = self._learn = None
        self._port = 0

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self._port}/ws"

    async def __aenter__(self) -> Self:
        self._server = await serve(self._handle, "127.0.0.1", self._port)
        self._port = next(iter(self._server.sockets)).getsockname()[1]
        return self

    async def __aexit__(self, *_exc) -> None:
        self._server.close()
        await self._server.wait_closed()

    async def drop(self) -> None:
        """The Wi-Fi goes away."""
        if self._client is not None:
            await self._client.close()

    def press(self, frames: list[list[int]], gaps: list[int]) -> None:
        """Someone presses a button on an old remote pointed at the board."""
        if self._learn is not None and not self._learn.done():
            self._learn.set_result({"frames": frames, "gaps": gaps})

    async def learning(self) -> None:
        async with asyncio.timeout(1):  # a server that never asks must not hang the test
            while self._learn is None or self._learn.done():
                await asyncio.sleep(0.005)

    def _end_hold(self, why: str) -> None:
        if self._hold is not None:
            self._hold.cancel()
            self._quiet.cancel()
            self._hold = None
            self.hold_ends.append(why)

    def _listen_on(self) -> None:
        if self._quiet is not None:
            self._quiet.cancel()
        self._quiet = asyncio.get_running_loop().call_later(
            self.quiet_s, self._end_hold, "silence")

    async def _handle(self, ws) -> None:
        # The board's web server hides the connection request, so the token is in "hello".
        try:
            first = json.loads(await ws.recv())
        except ConnectionClosed:
            return
        if first.get("type") != "hello" or first.get("token") != self.token:
            await ws.close()
            return
        self.clients += 1
        old, self._client = self._client, ws
        if old is not None:
            self._end_hold("new client")
            await old.close()
        tasks = {asyncio.create_task(self._answer(ws, first))}
        try:
            async for text in ws:
                task = asyncio.create_task(self._answer(ws, json.loads(text)))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
        finally:
            for t in tasks:
                t.cancel()
            if self._client is ws:
                self._client = None
                self._end_hold("link lost")

    async def _answer(self, ws, msg: dict) -> None:
        self.seen.append(msg["type"])
        if self._hold is not None:
            self._listen_on()
        reply = await self._do(msg)
        if not self.silent:
            try:
                await ws.send(json.dumps({"id": msg["id"], "ok": "error" not in reply, **reply}))
            except ConnectionClosed:
                pass

    async def _do(self, msg: dict) -> dict:
        kind = msg["type"]
        if kind == "hello":
            return {"protocol": self.protocol, "board": "fake", "version": "0.0.0",
                    "mac": "00:00:00:00:00:00", "features": ["ir"], "rssi": -50, "uptime_s": 1}
        if kind in ("ir.send", "ir.hold"):
            if (not 30000 <= msg["carrier"] <= 60000 or not 0 <= msg.get("count", 0) <= 20
                    or _bad_times(msg["intro"]) or _bad_times(msg["repeat"])):
                return {"error": "invalid", "message": "outside the limits"}
            self._end_hold("new signal")
            self.played.append((kind.removeprefix("ir."), msg))
            if kind == "ir.hold":
                self._hold = asyncio.get_running_loop().call_later(
                    self.max_hold_s, self._end_hold, "limit")
                self._listen_on()
            return {}
        if kind == "ir.keep":
            return {}
        if kind == "ir.stop":
            self._end_hold("stop")
            return {}
        if kind == "ir.learn":
            if self._learn is not None and not self._learn.done():
                return {"error": "busy", "message": "already learning"}
            self._learn = asyncio.get_running_loop().create_future()
            try:
                return await asyncio.wait_for(self._learn, msg["timeout_ms"] / 1000)
            except TimeoutError:
                return {"error": "timeout", "message": "no signal"}
        if kind == "ir.cancel":
            if self._learn is not None and not self._learn.done():
                self._learn.set_result({"error": "cancelled", "message": "cancelled"})
            return {}
        return {"error": "unknown_type", "message": "unknown type"}
