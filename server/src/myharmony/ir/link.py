"""The connection to the IR device: one WebSocket, kept open, with request and answer.

Nothing is queued while the device is away: a signal that can't go out now must not go
out later.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
from typing import Any

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidURI, WebSocketException

log = logging.getLogger(__name__)
PROTOCOL = 1


class LinkError(RuntimeError):
    """code: offline, no_answer, or the device's own (invalid, busy, timeout, ...)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class IrLink:
    def __init__(self, url: str, token: str, *, answer_s: float = 3, ping_s: float = 5,
                 silence_s: float = 15, waits: tuple[float, float] = (1, 30),
                 keep_s: float = 1, max_keeps: int = 15):
        self._url, self._token = url, token
        self._answer_s, self._ping_s, self._silence_s = answer_s, ping_s, silence_s
        self._waits = waits
        self._keep_s, self._max_keeps = keep_s, max_keeps
        self._keeper: asyncio.Task | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._ws: Any = None
        self._device: dict | None = None
        self._error: str | None = None
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._end_keeping()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def status(self) -> dict:
        return {"configured": True, "connected": self._device is not None,
                "error": self._error, "device": self._device}

    async def request(self, type: str, *, answer_s: float | None = None, **fields) -> dict:
        if self._device is None:
            raise LinkError("offline", self._error or "the IR device is not connected")
        if type in ("ir.send", "ir.hold", "ir.stop"):  # each of them ends a hold
            self._end_keeping()
        reply = await self._ask(self._ws, type, answer_s or self._answer_s, fields)
        if type == "ir.hold":
            self._end_keeping()
            self._keeper = asyncio.create_task(self._keep())
        return reply

    def _end_keeping(self) -> None:
        if self._keeper is not None:
            self._keeper.cancel()
            self._keeper = None

    async def _keep(self) -> None:
        """The device ends a hold when it hears nothing for 2.5 s, so that volume also stops
        when the Wi-Fi vanishes without a goodbye."""
        with contextlib.suppress(LinkError):
            for _ in range(self._max_keeps):
                await asyncio.sleep(self._keep_s)
                await self._ask(self._ws, "ir.keep", self._answer_s, {})

    async def _ask(self, ws, type: str, answer_s: float, fields: dict) -> dict:
        number = next(self._ids)
        answer = self._pending[number] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(answer_s):
                await ws.send(json.dumps({"id": number, "type": type, **fields}))
                reply = await answer
        except TimeoutError:
            # Cut the connection instead of closing it politely: what is still waiting to go
            # out is thrown away, and the device ends a hold whose start was never confirmed.
            ws.transport.abort()
            raise LinkError("no_answer", "the IR device did not answer") from None
        except ConnectionClosed:
            raise LinkError("offline", "the connection to the IR device was lost") from None
        finally:
            self._pending.pop(number, None)
        if not reply.get("ok"):
            raise LinkError(str(reply.get("error")), str(reply.get("message")))
        return {k: v for k, v in reply.items() if k not in ("id", "ok")}

    async def _run(self) -> None:
        shortest, longest = self._waits
        wait = shortest
        while True:
            try:
                await self._connection()
                wait = shortest  # it was up: try again soon
                self._note("the connection to the IR device was lost")
            except LinkError as e:
                self._note(str(e))
            except (OSError, WebSocketException) as e:
                bad = "MYHARMONY_IR_URL is not a ws:// address"
                self._note(bad if isinstance(e, InvalidURI) else "cannot reach the IR device")
            except Exception:
                log.exception("IR device link")
                self._note("unexpected problem with the IR device, see the server log")
            await asyncio.sleep(wait)
            wait = min(wait * 2, longest)

    def _note(self, error: str) -> None:
        if error != self._error:
            log.warning("IR device: %s", error)
        self._error = error

    async def _connection(self) -> None:
        """One connection from open to close. LinkError if it never became usable."""
        async with connect(self._url, ping_interval=self._ping_s,
                           ping_timeout=self._silence_s - self._ping_s,
                           open_timeout=self._answer_s, close_timeout=1, proxy=None,
                           max_size=2**18, logger=_quiet) as ws:
            reader = asyncio.create_task(self._read(ws))
            try:
                try:
                    hello = await self._ask(ws, "hello", self._answer_s,
                                            {"token": self._token})
                except LinkError as e:
                    if e.code == "offline":  # a wrong token is closed without a word
                        raise LinkError("offline", "the IR device closed the connection: check "
                                                   "the token in MYHARMONY_IR_TOKEN_FILE") from None
                    raise
                version = hello.get("protocol")
                if version != PROTOCOL:
                    older = isinstance(version, int) and version < PROTOCOL
                    side = "IR device's firmware" if older else "myharmony server"
                    raise LinkError("offline", f"versions don't match: update the {side}")
                self._ws, self._device, self._error = ws, hello, None
                log.info("IR device connected")
                await reader
            finally:
                self._ws = self._device = None
                reader.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await reader

    async def _read(self, ws) -> None:
        try:
            async for text in ws:
                reply = json.loads(text)
                answer = self._pending.get(reply.get("id"))
                if answer is not None and not answer.done():
                    answer.set_result(reply)
        except ConnectionClosed:
            pass
        finally:
            self._device = None
            for answer in self._pending.values():
                if not answer.done():
                    answer.set_exception(
                        LinkError("offline", "the connection to the IR device was lost"))


# The library logs every message (the token, the codes) at debug level.
_quiet = logging.getLogger("myharmony.ir.websocket")
_quiet.setLevel(logging.ERROR)
_quiet.propagate = False
