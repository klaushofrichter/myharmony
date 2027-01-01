"""What the server believes each device is doing; persisted as JSON."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from myharmony.config.store import atomic_write_text

log = logging.getLogger(__name__)


class DeviceState(BaseModel):
    power: Literal["on", "off", "unknown"] = "unknown"
    input: str | None = None
    source: Literal["assumed", "queried"] = "assumed"


class Loaded(BaseModel):
    """What a remote was last loaded with: hashes and names, never codes."""
    fingerprint: str | None  # None = something, but we don't know what
    parts: dict[str, str] = {}
    names: dict[str, str] = {}
    at: str  # ISO-8601 UTC


class StateStore:
    def __init__(self, path: Path | None):
        self.path = Path(path) if path is not None else None
        self.current_activity: str | None = None
        self.orphaned = False  # the activity that ran was deleted and never turned off
        self._devices: dict[str, DeviceState] = {}
        self.loaded: dict[str, Loaded] = {}  # by remote id

    def get(self, device_id: str) -> DeviceState:
        return self._devices.get(device_id, DeviceState()).model_copy()

    def set(self, device_id: str, **changes) -> None:
        current = self._devices.get(device_id, DeviceState())
        self._devices[device_id] = current.model_copy(update=changes)

    def all(self) -> dict[str, DeviceState]:
        return {k: v.model_copy() for k, v in self._devices.items()}

    def save(self) -> None:
        if self.path is None:
            return
        data = {
            "current_activity": self.current_activity,
            "orphaned": self.orphaned,
            "devices": {k: v.model_dump() for k, v in self._devices.items()},
            "loaded": {k: v.model_dump() for k, v in self.loaded.items()},
        }
        atomic_write_text(self.path, json.dumps(data, indent=1))

    @classmethod
    def load(cls, path: Path) -> StateStore:
        store = cls(path)
        try:
            data = json.loads(Path(path).read_text())
            store.current_activity = data.get("current_activity")
            store.orphaned = bool(data.get("orphaned"))
            store._devices = {
                k: DeviceState.model_validate(v) for k, v in data.get("devices", {}).items()
            }
            store.loaded = {
                k: Loaded.model_validate(v) for k, v in data.get("loaded", {}).items()
            }
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa: BLE001 - corrupt file: start empty, never refuse to run
            log.warning("ignoring unreadable state file %s: %s", path, e)
            store.current_activity = None
            store.orphaned = False
            store._devices = {}
            store.loaded = {}
        return store
