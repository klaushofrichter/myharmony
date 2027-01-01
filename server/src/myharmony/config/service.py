"""Every configuration write goes through here: check, validate, save, reload."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path

from myharmony.config.edit import (
    WriteResult,
    affected_activities,
    revision,
    summarize,
    yaml_diff,
)
from myharmony.config.history import History
from myharmony.config.model import Config, ConfigError
from myharmony.config.store import save_config, validate_raw
from myharmony.engine.executor import Executor
from myharmony.simulate import check_data

# A change edits plain config data in place; it may return notes for the reply.
Change = Callable[[dict], list[str] | None]

log = logging.getLogger(__name__)


class EditError(Exception):
    """revision: set when the setup is not the one the caller has seen."""

    def __init__(self, status: int, detail: str, problems: list[str] | None = None,
                 revision: str | None = None):
        super().__init__(detail)
        self.status, self.detail, self.problems = status, detail, problems or []
        self.revision = revision


def invalid(*problems: str) -> EditError:
    return EditError(422, "\n".join(problems), list(problems))


class ConfigService:
    def __init__(self, path: Path, executor: Executor, history: History):
        self.path = Path(path)
        self.executor = executor
        self.history = history
        self._lock = asyncio.Lock()
        self._revised: tuple[Config, str] | None = None

    @property
    def config(self) -> Config:
        return self.executor.config

    @property
    def revision(self) -> str:
        """Kept, because every poll asks for it. A setup is only ever replaced, never changed."""
        config = self.config
        if self._revised is None or self._revised[0] is not config:
            self._revised = (config, revision(config))
        return self._revised[1]

    def require_revision(self, if_match: str | None) -> None:
        if if_match is not None and if_match != self.revision:
            raise EditError(409, f"the setup changed meanwhile (now revision {self.revision})",
                            revision=self.revision)

    async def write(self, change: Change, *, source: str = "api", if_match: str | None = None,
                    dry_run: bool = False, summary: str | None = None,
                    undoes: int | None = None, force_record: bool = False) -> WriteResult:
        """Apply `change` to a copy of the setup and save it if the whole setup is valid.
        force_record: record in history even when nothing changed (an undo must always
        count, or the next undo would pick the same change again)."""
        async with self._lock:
            before = self.config
            current = self.revision
            self.require_revision(if_match)
            raw = before.model_dump(mode="json")
            notes = change(raw) or []
            try:
                after = validate_raw(raw)
            except ConfigError as e:
                raise invalid(*str(e).splitlines()) from e
            new = revision(after)
            if new == current and not force_record:
                return WriteResult(saved=False, revision=current, previous_revision=current,
                                   summary="no change", diff="", notes=notes)
            result = WriteResult(
                saved=not dry_run, revision=new, previous_revision=current,
                summary=summary or summarize(before, after), diff=yaml_diff(before, after),
                affected_activities={a: check_data(after, only=a)["activities"][0]
                                     for a in affected_activities(before, after)},
                notes=notes)
            if dry_run:
                return result
            if new != current:
                save_config(after, self.path)
                await self.executor.reload(after)
                self._revised = (after, new)
            try:
                self.history.record(after, summary=result.summary, source=source,
                                    undoes=undoes, before=before)
            except OSError as e:
                log.warning("could not record the change in history: %s", e)
                result.history_error = str(e)
            return result
