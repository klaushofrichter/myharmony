"""Saved versions of the setup, newest last, so any change can be undone or restored."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ValidationError

from myharmony.config.edit import revision
from myharmony.config.model import Config
from myharmony.config.store import atomic_write_text, dump_config_yaml, load_config

INDEX = "index.json"


class HistoryEntry(BaseModel):
    seq: int
    revision: str
    time: str
    summary: str
    source: str
    undoes: int | None = None


class History:
    """A directory of `{seq:06d}.yaml` versions plus `index.json` (oldest first)."""

    def __init__(self, directory: Path, keep: int = 100):
        self.directory = Path(directory)
        self.keep = keep

    def entries(self) -> list[HistoryEntry]:
        try:
            data = json.loads((self.directory / INDEX).read_text())
            return [HistoryEntry.model_validate(e) for e in data]
        except (OSError, ValueError, TypeError, ValidationError):
            return []  # missing or unreadable index: start a fresh history

    def load(self, seq: int) -> Config:
        if not any(e.seq == seq for e in self.entries()):
            raise KeyError(seq)
        return load_config(self._file(seq))

    def record(self, config: Config, *, summary: str, source: str, undoes: int | None = None,
               before: Config | None = None) -> HistoryEntry:
        """Add `config` as the newest version. `before` is the version it replaced; it is
        recorded first when history doesn't end with it (first save, or a hand-edited file),
        so this change can be undone too."""
        self.directory.mkdir(parents=True, exist_ok=True)
        entries = self.entries()
        if before is not None and (not entries or entries[-1].revision != revision(before)):
            entries.append(self._write(entries, before, "version before the first recorded "
                                       "change" if not entries else "version found on disk",
                                       "initial", None))
        entry = self._write(entries, config, summary, source, undoes)
        entries.append(entry)
        for old in entries[:-self.keep]:
            self._file(old.seq).unlink(missing_ok=True)
        entries = entries[-self.keep:]
        atomic_write_text(self.directory / INDEX,
                          json.dumps([e.model_dump() for e in entries], indent=1))
        return entry

    def undo_target(self) -> tuple[HistoryEntry, HistoryEntry] | None:
        """The change to undo (newest that is neither an undo nor undone) and the version
        saved just before it; None when there is nothing left to undo."""
        entries = self.entries()
        undone = {e.undoes for e in entries if e.undoes is not None}
        for i in range(len(entries) - 1, 0, -1):
            e = entries[i]
            if e.undoes is None and e.seq not in undone:
                return e, entries[i - 1]
        return None

    def _file(self, seq: int) -> Path:
        return self.directory / f"{seq:06d}.yaml"

    def _write(self, entries: list[HistoryEntry], config: Config, summary: str, source: str,
               undoes: int | None) -> HistoryEntry:
        seq = entries[-1].seq + 1 if entries else 1
        atomic_write_text(self._file(seq), dump_config_yaml(config))
        return HistoryEntry(seq=seq, revision=revision(config),
                            time=datetime.now(UTC).isoformat(timespec="seconds"),
                            summary=summary, source=source, undoes=undoes)
