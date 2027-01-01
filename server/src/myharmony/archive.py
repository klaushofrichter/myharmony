"""Look up infrared codes by brand and model in the public archive of Logitech's database
(CC0). Runs on the owner's computer, next to Claude; only plain files are fetched, so the
archive learns nothing but which files were read."""

from __future__ import annotations

import difflib
import json
import re
import zlib
from typing import Any

import httpx

BASE = "https://harmonic-afterglow.github.io/harmony-ir-archive/api/v1/"
MAX_BYTES = 20_000_000  # per file, unpacked
MAX_MODELS = 30
TIMEOUT_S = 20


class ArchiveError(Exception):
    """Why a lookup failed, in words for the owner."""


def _plain(text: str) -> str:
    return "".join(c for c in text.casefold() if c.isalnum())


def _unexpected() -> ArchiveError:
    return ArchiveError("the code archive gave an unexpected answer")


def _similar(wanted: str, names: list[str]) -> str:
    by_plain = {_plain(n): n for n in names}
    near = difflib.get_close_matches(_plain(wanted), by_plain, n=5)
    return "; similar: " + ", ".join(by_plain[n] for n in near) if near else ""


class Archive:
    def __init__(self, client: httpx.AsyncClient | None = None):
        self.client = client or httpx.AsyncClient(timeout=TIMEOUT_S)

    async def models(self, manufacturer: str, text: str) -> list[str]:
        """Models of a brand whose name contains `text`, best match first."""
        want = _plain(text)
        names = list(dict.fromkeys(d["model"] for d in await self._devices(manufacturer)))
        found = [n for n in names if want in _plain(n)]
        if not found:
            raise ArchiveError(f"no model like '{text}'{_similar(text, names)}")
        return sorted(found, key=lambda n: (not _plain(n).startswith(want), len(n), n))[:MAX_MODELS]

    async def commands(self, manufacturer: str, model: str) -> list[dict[str, str]]:
        """Every command of a model: name, and its timings as Pronto text."""
        devices = await self._devices(manufacturer)
        found = [d for d in devices if _plain(d["model"]) == _plain(model)]
        if not found:
            raise ArchiveError(f"no model '{model}'{_similar(model, [d['model'] for d in devices])}")
        number = found[0]["id"]
        try:
            bucket = await self._file(f"devices/{number % 1024:03x}.json.gz")
            codeset = bucket[str(number)]["codeset"]
            if not re.fullmatch(r"[0-9a-f]{4,64}", codeset):
                raise _unexpected()
            sets = await self._file(f"codesets/{codeset[:3]}.json.gz")
            records = sets[codeset] if codeset in sets else sets["codesets"][codeset]
            return [{"name": r["Name"]} | {k: r[k] for k in ("pronto", "prontoRepeat") if r.get(k)}
                    for r in records]
        except (KeyError, TypeError, AttributeError):
            raise _unexpected() from None

    async def _devices(self, manufacturer: str) -> list[dict[str, Any]]:
        try:
            brands = {b["name"]: b["slug"] for b in await self._file("manufacturers.json")}
            slug = next((s for n, s in brands.items() if _plain(n) == _plain(manufacturer)), None)
            if slug is None:
                raise ArchiveError(f"no brand '{manufacturer}'{_similar(manufacturer, list(brands))}")
            if not re.fullmatch(r"[a-z0-9-]+", slug):
                raise _unexpected()
            return [{"id": int(d["id"]), "model": str(d["model"])}
                    for d in await self._file(f"manufacturers/{slug}.json")]
        except (KeyError, TypeError, ValueError, AttributeError):
            raise _unexpected() from None

    async def _file(self, path: str) -> Any:
        try:
            async with self.client.stream("GET", BASE + path) as r:
                if r.status_code != 200:
                    raise ArchiveError(f"the code archive answered {r.status_code}")
                data = bytearray()
                async for part in r.aiter_bytes():
                    data += part
                    if len(data) > MAX_BYTES:
                        raise ArchiveError("the code archive's file is too large")
        except httpx.HTTPError:
            raise ArchiveError("cannot reach the code archive; is the internet up?") from None
        if data[:2] == b"\x1f\x8b":  # some hosts unpack .gz files on the way, some do not
            unpack = zlib.decompressobj(wbits=31)
            try:
                data = unpack.decompress(bytes(data), MAX_BYTES + 1)
            except zlib.error:
                raise _unexpected() from None
            if len(data) > MAX_BYTES:
                raise ArchiveError("the code archive's file is too large")
        try:
            return json.loads(data)
        except ValueError:
            raise _unexpected() from None
