"""Load Metro Manila's stations, hospitals, open courts and fire-risk estimates (v1.12.60).

    python scripts/load_metro_layers.py --dry-run
    python scripts/load_metro_layers.py

Reads docs/metro-manila/:

- metro-manila-fire-stations-osm.csv, metro-manila-police-stations-osm.csv and
  metro-manila-hospitals-osm.csv, into public.facilities (OpenStreetMap, ODbL);
- metro-manila-open-courts-osm.csv, more evacuation sites, most without a roof,
  into public.evacuation_sites (OpenStreetMap, ODbL);
- metro-manila-fire-risk-estimates.csv, RepLiT's own estimate for the barangays
  outside Pasay (scripts/fire_risk.py), into public.fire_risk_estimates.

docs/data-sources.md cites each and says how it was made. Loading again changes
nothing twice: a facility is matched by its OpenStreetMap reference, a court by
its place (30 m, as in November), a barangay by its PSGC code. A facility an
Admin has changed since keeps the Admin's words. --dry-run checks the files and
writes nothing. Needs migration 20261225100000_water_checks_and_metro_layers.sql.
Run from the folder whose .env points at the database.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db.session import Database  # noqa: E402

DATA = ROOT / "docs" / "metro-manila"
FACILITIES = {
    "fire_station": "metro-manila-fire-stations-osm.csv",
    "police_station": "metro-manila-police-stations-osm.csv",
    "hospital": "metro-manila-hospitals-osm.csv",
}
COURTS = "metro-manila-open-courts-osm.csv"
ESTIMATES = "metro-manila-fire-risk-estimates.csv"
# Metro Manila's edges, with a little room.
_SOUTH, _NORTH, _WEST, _EAST = 14.33, 14.80, 120.89, 121.15
_OSM = "https://www.openstreetmap.org/"

_UPSERT_FACILITIES = """
insert into public.facilities (kind, name, latitude, longitude, address, city, source)
select * from unnest($1::text[], $2::text[], $3::float8[], $4::float8[], $5::text[],
                     $6::text[], $7::text[])
on conflict (source) where source <> 'manual' do nothing
"""

_INSERT_COURTS = """
insert into public.evacuation_sites (name, latitude, longitude, address, city, has_roof)
select t.name, t.latitude, t.longitude, t.address, t.city, t.has_roof
  from unnest($1::text[], $2::float8[], $3::float8[], $4::text[], $5::text[], $6::boolean[])
       as t(name, latitude, longitude, address, city, has_roof)
 where not exists (
     select 1 from public.evacuation_sites e
      where extensions.ST_DWithin(
          e.location,
          extensions.ST_SetSRID(extensions.ST_MakePoint(t.longitude, t.latitude), 4326)
              ::extensions.geography,
          30))
"""

_UPSERT_ESTIMATES = """
insert into public.fire_risk_estimates
    (pcode, high, people, people_per_hectare, station_m, estimated_on)
select * from unnest($1::text[], $2::boolean[], $3::int[], $4::numeric[], $5::int[], $6::date[])
on conflict (pcode) do update
   set high = excluded.high, people = excluded.people,
       people_per_hectare = excluded.people_per_hectare,
       station_m = excluded.station_m, estimated_on = excluded.estimated_on
"""


def _rows(name: str) -> list[dict[str, str]]:
    with open(DATA / name, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _place(row: dict[str, str]) -> dict[str, Any]:
    return {
        "name": row["name"],
        "latitude": float(row["latitude"]),
        "longitude": float(row["longitude"]),
        "address": row["address"] or None,
        "city": row["city"],
        "source": "openstreetmap:" + row["osm_link"].removeprefix(_OSM),
    }


def read() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """The facilities, the courts and the fire-risk estimates."""
    facilities = [
        {**_place(row), "kind": kind} for kind, name in FACILITIES.items() for row in _rows(name)
    ]
    courts = [{**_place(row), "has_roof": row["roof"] == "yes"} for row in _rows(COURTS)]
    estimates = [
        {
            "pcode": row["pcode"],
            "city": row["city"],
            "high": row["high"] == "yes",
            "people": int(row["people"]),
            "people_per_hectare": float(row["people_per_hectare"]),
            "station_m": int(row["station_m"]),
            "estimated_on": date.fromisoformat(row["estimated_on"]),
        }
        for row in _rows(ESTIMATES)
    ]
    return facilities, courts, estimates


def check(
    facilities: list[dict[str, Any]], courts: list[dict[str, Any]], estimates: list[dict[str, Any]]
) -> list[str]:
    """What is wrong with the files, if anything."""
    problems = []
    for what, places in (("facility", facilities), ("court", courts)):
        if not places:
            problems.append(f"no {what} at all")
        if len({p["source"] for p in places}) != len(places):
            problems.append(f"a {what} appears twice")
        for p in places:
            inside = _SOUTH <= p["latitude"] <= _NORTH and _WEST <= p["longitude"] <= _EAST
            if not inside or not p["name"] or not p["city"]:
                problems.append(f"{what} {p['source']} has no place in Metro Manila")
    if len({e["pcode"] for e in estimates}) != len(estimates):
        problems.append("a barangay is estimated twice")
    if not any(e["high"] for e in estimates):
        problems.append("no barangay is at high risk")
    if any(e["city"] == "Pasay" for e in estimates):
        problems.append("Pasay has its own list; no estimate belongs there")
    return problems


async def load(dry_run: bool) -> int:
    facilities, courts, estimates = read()
    for kind, count in Counter(f["kind"] for f in facilities).items():
        print(f"{kind}: {count}")
    print(f"courts: {len(courts)}, {sum(not c['has_roof'] for c in courts)} without a roof")
    print(f"barangays estimated: {len(estimates)}, {sum(e['high'] for e in estimates)} high")
    problems = check(facilities, courts, estimates)
    if problems:
        print("Nothing written:")
        for p in problems:
            print(f"  {p}")
        return 1
    if dry_run:
        print("dry run: nothing written")
        return 0

    db = Database()
    await db.connect()
    try:
        async with db.acquire() as conn, conn.transaction():
            for query, rows, columns in (
                (_UPSERT_FACILITIES, facilities,
                 ("kind", "name", "latitude", "longitude", "address", "city", "source")),
                (_INSERT_COURTS, courts,
                 ("name", "latitude", "longitude", "address", "city", "has_roof")),
                (_UPSERT_ESTIMATES, estimates,
                 ("pcode", "high", "people", "people_per_hectare", "station_m", "estimated_on")),
            ):
                print(await conn.execute(query, *[[r[c] for r in rows] for c in columns]))
        for table in ("facilities", "evacuation_sites", "fire_risk_estimates"):
            count = await db.fetchval(f"select count(*) from public.{table}")
            print(f"public.{table} now holds {count}")
    finally:
        await db.disconnect()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="check the files; write nothing")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    return asyncio.run(load(args.dry_run))


if __name__ == "__main__":
    raise SystemExit(main())
