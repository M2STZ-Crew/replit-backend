"""BFP's list of hydrants, from its CSV (v1.12.75).

A file with one bad line used to be half imported, and nobody could tell which half.
Now every line is checked first, and then the whole file goes in, or nothing of it.

A hydrant already on the map is the one with the same code or, where one of the two has
none, the one within 5 m: the same file a second time changes nothing.
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from uuid import UUID

import asyncpg

from app.services.geo import haversine_m
from app.services.place_names import EDGE_M

SAME_PLACE_M = 5.0
# The side of the squares they are sorted into, in degrees: a little more than that.
_SQUARE_DEG = 6 / 111_000
# BFP's own words for how a hydrant is.
STATUSES = frozenset({"operational", "non_operational", "under_maintenance", "unknown"})


@dataclass(frozen=True, slots=True)
class Line:
    number: int
    code: str | None
    lat: float
    lng: float
    address: str | None
    status: str


def read(content: bytes) -> tuple[list[Line], list[str]]:
    """The hydrants in the file, and everything that is wrong with it."""
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""))
        reader.fieldnames = [(name or "").strip().lower() for name in reader.fieldnames or ()]
        rows = [(reader.line_num, row) for row in reader]
    except UnicodeDecodeError:
        return [], ["The file must be UTF-8 encoded."]
    except csv.Error as problem:
        return [], [f"The file is not a CSV: {problem}."]
    missing = [name for name in ("latitude", "longitude") if name not in reader.fieldnames]
    if missing:
        return [], [f"The first row names no column {' and no '.join(missing)}."]
    if not rows:
        return [], ["The file has no hydrants."]
    lines: list[Line] = []
    wrong: list[str] = []
    for number, row in rows:
        lat, lng = _number(row["latitude"], 90), _number(row["longitude"], 180)
        status = (row.get("bfp_status") or row.get("status") or "unknown").strip().lower()
        if lat is None or lng is None:
            wrong.append(f"Row {number}: no such latitude or longitude.")
        elif status not in STATUSES:
            wrong.append(f"Row {number}: no such bfp_status.")
        else:
            code, address = ((row.get(name) or "").strip() or None for name in ("code", "address"))
            lines.append(Line(number, code, lat, lng, address, status))
    return lines, wrong + _twice(lines)


def _number(text: str | None, most: float) -> float | None:
    """"nan" and "inf" are numbers to Python, and to no map."""
    try:
        value = float(text or "")
    except ValueError:
        return None
    return value if math.isfinite(value) and abs(value) <= most else None


def _twice(lines: list[Line]) -> list[str]:
    """Hydrants that are in the file more than once."""
    wrong = []
    codes: dict[str, Line] = {}
    places: dict[tuple[int, int], Line] = {}
    for line in lines:
        y, x = int(line.lat / _SQUARE_DEG), int(line.lng / _SQUARE_DEG)
        around = (places.get((y + up, x + right)) for up in (-1, 0, 1) for right in (-1, 0, 1))
        same_code = codes.get(line.code) if line.code is not None else None
        same_place = next((o for o in around if o is not None and _one(o, line)), None)
        if same_code is not None:
            wrong.append(f"Row {line.number}: the same code as row {same_code.number}.")
        elif same_place is not None:
            wrong.append(f"Row {line.number}: the same place as row {same_place.number}.")
        if line.code is not None:
            codes.setdefault(line.code, line)
        places.setdefault((y, x), line)
    return wrong


def _one(a: Line, b: Line) -> bool:
    """Two codes are two hydrants, however close they stand."""
    return (a.code is None or b.code is None) and (
        haversine_m(a.lat, a.lng, b.lat, b.lng) <= SAME_PLACE_M
    )


_LINES = """
    unnest($1::int[], $2::text[], $3::float8[], $4::float8[], $5::text[], $6::text[])
        as l (number, code, lat, lng, address, status)
"""
_HERE = "extensions.ST_SetSRID(extensions.ST_MakePoint(l.lng, l.lat), 4326)"

# Which hydrant on the map each line is, and whether it is somewhere else altogether.
_MATCH_SQL = f"""
select l.number, coalesce(
           (select h.id from public.hydrants h where h.code = l.code
             order by h.is_active desc, h.created_at limit 1),
           (select h.id from public.hydrants h
             where (h.code is null or l.code is null)
               and extensions.ST_DWithin(
                       h.location, {_HERE}::extensions.geography, {SAME_PLACE_M})
             order by extensions.ST_Distance(h.location, {_HERE}::extensions.geography)
             limit 1)) as id,
       exists (select 1 from public.barangays) and not exists (
           select 1 from public.barangays b
            where extensions.ST_DWithin(
                      b.geom, extensions.ST_Transform({_HERE}, 32651), {EDGE_M})) as outside
  from {_LINES}
 order by l.number
"""

# A hydrant taken from OpenStreetMap goes on saying so.
_MOVE_SQL = f"""
update public.hydrants h
   set code = coalesce(l.code, h.code), latitude = l.lat, longitude = l.lng,
       address = coalesce(l.address, h.address),
       bfp_status = l.status::public.hydrant_status, bfp_synced_at = now(),
       source = case when h.source like 'openstreetmap:%' then h.source else 'bfp_csv' end
  from {_LINES}
  join unnest($7::int[], $8::uuid[]) as found (number, id) on found.number = l.number
 where h.id = found.id
"""
_ADD_SQL = f"""
insert into public.hydrants
    (code, latitude, longitude, address, bfp_status, bfp_synced_at, source)
select l.code, l.lat, l.lng, l.address, l.status::public.hydrant_status, now(), 'bfp_csv'
  from {_LINES}
 where l.number <> all($7::int[])
"""


async def save(
    conn: asyncpg.Connection, lines: list[Line]
) -> tuple[int, int, list[str]]:
    """Inside a transaction: how many are new, how many were on the map already, and
    what is wrong, when nothing was saved."""
    columns = list(
        zip(*((x.number, x.code, x.lat, x.lng, x.address, x.status) for x in lines), strict=True)
    )
    # One file at a time: the second finds what the first has put there.
    await conn.execute("select pg_advisory_xact_lock(hashtextextended('hydrants-import', 0))")
    wrong: list[str] = []
    found: dict[UUID, int] = {}
    for line in await conn.fetch(_MATCH_SQL, *columns):
        number, hydrant = line["number"], line["id"]
        if line["outside"]:
            wrong.append(f"Row {number}: outside Metro Manila.")
        elif hydrant is not None and (first := found.setdefault(hydrant, number)) != number:
            wrong.append(f"Row {number}: the same hydrant on the map as row {first}.")
    if wrong:
        return 0, 0, wrong
    await conn.execute(_MOVE_SQL, *columns, list(found.values()), list(found))
    await conn.execute(_ADD_SQL, *columns, list(found.values()))
    return len(lines) - len(found), len(found), []
