"""Infrared through the IR device: stored codes become signals it plays."""

from __future__ import annotations

from typing import Any

from myharmony.drivers.base import DriverError
from myharmony.ir import codes
from myharmony.ir.link import IrLink, LinkError

ANSWER_S = 3  # on top of the time the signal itself takes


class EspIrDriver:
    name = "esp_ir"

    def __init__(self, link: IrLink | None):
        self._link = link

    def problem(self, device_id: str, action: dict[str, Any], *, command: str) -> str | None:
        if not action:
            return f"no code yet for {device_id}.{command}"
        if self._link is None:
            return "no IR device is configured"
        return None

    async def _play(self, kind: str, device_id: str, action: dict[str, Any], command: str,
                    **fields) -> None:
        if p := self.problem(device_id, action, command=command):
            raise DriverError(p)
        s = codes.encode(action)
        try:
            await self._link.request(kind, answer_s=ANSWER_S + sum(s.intro) / 1e6,
                                     carrier=s.carrier, intro=s.intro, repeat=s.repeat, **fields)
        except LinkError as e:
            raise DriverError(f"{device_id}.{command}: {e}") from e

    async def send(self, device_id: str, action: dict[str, Any], *, command: str) -> None:
        await self._play("ir.send", device_id, action, command, count=0)

    async def get_state(self, device_id: str) -> dict[str, str] | None:
        return None

    async def hold_start(self, device_id: str, action: dict[str, Any], *, command: str) -> bool:
        await self._play("ir.hold", device_id, action, command)
        return True

    async def hold_stop(self, device_id: str, action: dict[str, Any], *, command: str) -> None:
        try:
            await self._link.request("ir.stop")
        except LinkError as e:
            if e.code != "offline":  # without a link the device has stopped by itself
                raise DriverError(f"{device_id}.{command}: {e}") from e
