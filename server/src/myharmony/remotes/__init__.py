"""Remotes described in files: one folder each, with remote.json and drawing.svg.

docs/extending/add-a-remote.md explains the format; `python -m myharmony.remotes check`
says what is wrong with a folder."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

HERE = Path(__file__).parent
KEY = r"^[a-z0-9][a-z0-9-]*$"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Key(_Model):
    """A key that can be assigned. `key` is the shape id="key-<key>" in the drawing."""
    key: str = Field(pattern=KEY)
    function: str  # a name from myharmony.buttons.BUTTONS
    label: str = Field(min_length=1)


class FixedKey(_Model):
    key: str = Field(pattern=KEY)
    does: Literal["off", "activities", "page-back", "page-next", "none"]
    label: str = Field(min_length=1)


class Screen(_Model):
    columns: int = Field(ge=1, le=4)
    rows: int = Field(ge=1, le=12)
    chars: int = Field(ge=1, le=40)  # of one entry
    keys: list[str] = []  # beside the entries, in reading order


class Loader(_Model):
    kind: Literal["afterglow"]
    profile: str


class Remote(_Model):
    schema_: Literal[1] = Field(alias="schema")
    id: str = Field(pattern=KEY)
    name: str = Field(min_length=1)
    notes: str = ""
    buttons: list[Key]
    fixed: list[FixedKey] = []
    screen: Screen | None = None
    loader: Loader | None = None


@cache
def load_all() -> dict[str, Remote]:
    """Every remote that comes with myharmony, by id."""
    files = sorted(HERE.glob("*/remote.json"))
    return {f.parent.name: Remote.model_validate_json(f.read_text()) for f in files}


@cache
def drawing(remote_id: str) -> str:
    """The remote's SVG; KeyError for an unknown id."""
    return (HERE / load_all()[remote_id].id / "drawing.svg").read_text()
