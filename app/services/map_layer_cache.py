"""The map's layers, each read from the database once and kept as it goes out (v1.12.74).

Every phone and every console draws them, and Supabase counts all that leaves the
database: 5 GB a month on its free plan, for everything RepLiT does. Read anew for
everyone, the maps of some sixty people used that up. So a layer is built when it is
first asked for, kept packed, and built again once a row of it has changed. Whoever
holds that copy already hears so in a few bytes (ETag and 304).

Kept in memory, some 100 kB a layer: the server runs one worker.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from fastapi import Request, Response

from app.core.logging import get_logger
from app.db.session import Database

log = get_logger(__name__)

# A check on site stops counting after six months (water_status.py), and nobody
# changes a row then.
_KEPT_S = 24 * 60 * 60.0
# A citizen's map may be this far behind, so that a thousand phones opened by one alert
# don't each ask whether something changed. Staff see their own change at once.
_BEHIND_S = 10.0
# scripts/load_barangays.py fills these, and they don't say when.
_UNDATED = frozenset({"barangays", "fire_risk_barangays", "fire_risk_estimates"})


@dataclass
class _Layer:
    packed: bytes
    etag: str
    # How its tables were just before it was read.
    state: str
    built_at: float
    looked_at: float


_layers: dict[str, _Layer] = {}
_building = asyncio.Lock()


def forget() -> None:
    """Read every layer anew (tests, each with an event loop of its own)."""
    global _building
    _layers.clear()
    _building = asyncio.Lock()


async def _state(db: Database, tables: Sequence[str]) -> str:
    """Another text once a row was added, changed or deleted."""
    times = "sum(extract(epoch from updated_at))"
    each = (
        f"(select (count(*), {'null' if table in _UNDATED else times})::text from public.{table})"
        f" as {table}"
        for table in tables
    )
    return str(await db.fetch(f"select {', '.join(each)}"))


def _newest(name: str, state: str) -> _Layer | None:
    layer, now = _layers.get(name), time.monotonic()
    if layer is None or layer.state != state or now - layer.built_at >= _KEPT_S:
        return None
    layer.looked_at = now
    return layer


async def _layer(
    db: Database,
    name: str,
    tables: Sequence[str],
    build: Callable[[], Awaitable[bytes]],
    at_once: bool,
) -> _Layer:
    layer, now = _layers.get(name), time.monotonic()
    if (
        layer is not None
        and not at_once
        and now - layer.looked_at < _BEHIND_S
        and now - layer.built_at < _KEPT_S
    ):
        return layer
    if known := _newest(name, await _state(db, tables)):
        return known
    # One at a time: a full one is about a megabyte before it is packed.
    async with _building:
        state = await _state(db, tables)
        if known := _newest(name, state):
            return known
        body = await build()
        packed = await asyncio.to_thread(gzip.compress, body, 6, mtime=0)
        now = time.monotonic()
        made = _Layer(packed, hashlib.sha256(body).hexdigest()[:32], state, now, now)
        _layers[name] = made
    log.info("map_layer_built", layer=name, bytes=len(body), packed=len(packed))
    return made


async def answer(
    request: Request,
    db: Database,
    name: str,
    tables: Sequence[str],
    build: Callable[[], Awaitable[bytes]],
    *,
    at_once: bool,
) -> Response:
    """The layer ``name``, or a 304 to whoever has the newest. ``build`` reads it from
    ``tables`` as JSON; ``at_once``: with a change of this very moment."""
    layer = await _layer(db, name, tables, build, at_once)
    headers = {
        "ETag": f'"{layer.etag}"',
        "Cache-Control": "private, no-cache",
        "Vary": "Accept-Encoding",
    }
    # Cloudflare may hand it on as a weak one: W/"...".
    if layer.etag in request.headers.get("if-none-match", ""):
        return Response(status_code=304, headers=headers)
    if "gzip" in request.headers.get("accept-encoding", "").lower():
        return Response(
            layer.packed,
            media_type="application/json",
            headers={**headers, "Content-Encoding": "gzip"},
        )
    body = await asyncio.to_thread(gzip.decompress, layer.packed)
    return Response(body, media_type="application/json", headers=headers)
