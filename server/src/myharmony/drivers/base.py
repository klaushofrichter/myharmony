"""Driver protocol: how the engine talks to a device over IR, BLE, IP, ..."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Protocol

from myharmony.config.model import Device


class DriverError(RuntimeError):
    pass


class Driver(Protocol):
    name: str

    async def send(self, device_id: str, action: dict[str, Any], *, command: str) -> None: ...

    async def get_state(self, device_id: str) -> dict[str, str] | None:
        """Current device state (e.g. {"power": "on"}), or None if it cannot be queried."""
        ...

    async def hold_start(self, device_id: str, action: dict[str, Any], *, command: str) -> bool:
        """Start a native press-and-hold. Return False if unsupported (engine repeats instead)."""
        ...

    async def hold_stop(self, device_id: str, action: dict[str, Any], *, command: str) -> None: ...


class DriverRegistry:
    def __init__(self, drivers: Iterable[Driver], fallback: Driver | None = None):
        """fallback (simulation mode) takes any command the device has but no driver maps."""
        self._drivers = {d.name: d for d in drivers}
        self.fallback = fallback

    def resolve(self, device_id: str, device: Device, command: str) -> tuple[Driver, dict[str, Any]]:
        """First driver in the device's preference order that is registered and maps the command."""
        mapping = device.commands.get(command, {})
        for name in device.drivers:
            drv = self._drivers.get(name)
            if drv is not None and name in mapping:
                return drv, mapping[name]
        if self.fallback is not None and command in device.commands:
            first = device.drivers[0] if device.drivers else ""
            return self.fallback, mapping.get(first, {})
        raise DriverError(f"no driver for {device_id}.{command}")

    def state_drivers(self, device: Device) -> list[Driver]:
        return [d for n in device.drivers if (d := self._drivers.get(n)) is not None]

    def assumes_state(self, device: Device) -> bool:
        """Simulation mode with no driver that can report this device's state: waits on it
        count as reached."""
        return self.fallback is not None and not self.state_drivers(device)
