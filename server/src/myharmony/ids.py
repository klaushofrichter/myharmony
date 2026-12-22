"""Ids for devices and activities: lowercase letters, digits and underscores."""

from __future__ import annotations

import re

ID_PATTERN = re.compile(r"^[a-z0-9_]+$")


def slug(label: str) -> str:
    """An id made from a label: "Watch Apple TV" -> "watch_apple_tv"."""
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
