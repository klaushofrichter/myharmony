"""Every configuration write goes through here: check, validate, save, reload."""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Callable
from pathlib import Path

from myharmony.config.edit import (
    WriteResult,
    affected_activities,
    revision,
    summarize,
    yaml_diff,
)
from myharmony.config.model import Config, ConfigError
from myharmony.config.store import save_config, validate_raw
from myharmony.engine.executor import Executor
from myharmony.simulate import check_data

# A change edits plain config data in place; it may return notes for the reply.
Change = Callable[[dict], list[str] | None]


class EditError(Exception):
    def __init__(self, status: int, detail: str, problems: list[str] | None = None):
        super().__init__(detail)
        self.status, self.detail, self.problems = status, detail, problems or []


class ConfigService:
    def __init__(self, path: Path, executor: Executor):
        self.path = Path(path)
        self.executor = executor
        self._lock = asyncio.Lock()

    @property
    def config(self) -> Config:
        return self.executor.config

    @property
    def revision(self) -> str:
        return revision(self.config)

    async def write(self, change: Change, *, source: str = "api", if_match: str | None = None,
                    dry_run: bool = False, summary: str | None = None) -> WriteResult:
        async with self._lock:
            before = self.config
            current = revision(before)
            if if_match is not None and if_match != current:
                raise EditError(409, f"the setup changed meanwhile (now revision {current})")
            raw = copy.deepcopy(before.model_dump(mode="json"))
            notes = change(raw) or []
            try:
                after = validate_raw(raw)
            except ConfigError as e:
                problems = str(e).splitlines()
                raise EditError(422, str(e), problems) from e
            new = revision(after)
            if new == current:
                return WriteResult(saved=False, revision=current, previous_revision=current,
                                   summary="no change", diff="", notes=notes)
            result = WriteResult(
                saved=not dry_run, revision=new, previous_revision=current,
                summary=summary or summarize(before, after), diff=yaml_diff(before, after),
                affected_activities={a: check_data(after, only=a)["activities"][0]
                                     for a in affected_activities(before, after)},
                notes=notes)
            if not dry_run:
                save_config(after, self.path)
                await self.executor.reload(after)
            return result
