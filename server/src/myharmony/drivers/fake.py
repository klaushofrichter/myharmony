"""In-memory driver for tests and development: records calls, never touches hardware."""

from __future__ import annotations

import asyncio
from typing import Any

from myharmony.drivers.base import DriverError


class FakeDriver:
    name = "fake"

    def __init__(self, *, delay_ms: int = 0, fail_on: set[str] | None = None,
                 supports_hold: bool = False, no_code: set[str] | None = None):
        self.calls: list[tuple[str, str, str]] = []
        self.states: dict[str, dict[str, str]] = {}
        self.delay_ms = delay_ms
        self.fail_on = set(fail_on or ())
        self.supports_hold = supports_hold
        self.no_code = set(no_code or ())

    def problem(self, device_id: str, action: dict[str, Any], *, command: str) -> str | None:
        name = f"{device_id}.{command}"
        return f"no code yet for {name}" if name in self.no_code else None

    async def send(self, device_id: str, action: dict[str, Any], *, command: str) -> None:
        if self.delay_ms:
            await asyncio.sleep(self.delay_ms / 1000)
        if f"{device_id}.{command}" in self.fail_on:
            raise DriverError(f"fake failure on {device_id}.{command}")
        self.calls.append(("send", device_id, command))

    async def get_state(self, device_id: str) -> dict[str, str] | None:
        return self.states.get(device_id)

    async def hold_start(self, device_id: str, action: dict[str, Any], *, command: str) -> bool:
        self.calls.append(("hold_start", device_id, command))
        return self.supports_hold

    async def hold_stop(self, device_id: str, action: dict[str, Any], *, command: str) -> None:
        self.calls.append(("hold_stop", device_id, command))
