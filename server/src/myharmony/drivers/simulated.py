"""Simulation mode: stands in for every driver, so a real config can be driven without
hardware. Sends nothing; the executor's history shows what would have been sent."""

from __future__ import annotations

from typing import Any


class SimulatedDriver:
    name = "simulated"

    def problem(self, device_id: str, action: dict[str, Any], *, command: str) -> str | None:
        return None

    async def send(self, device_id: str, action: dict[str, Any], *, command: str) -> None:
        return None

    async def get_state(self, device_id: str) -> dict[str, str] | None:
        return None

    async def hold_start(self, device_id: str, action: dict[str, Any], *, command: str) -> bool:
        return False  # the engine repeats instead, so the log shows every repeat

    async def hold_stop(self, device_id: str, action: dict[str, Any], *, command: str) -> None:
        return None
