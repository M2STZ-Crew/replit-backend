"""Estimate the fire risk of the barangays outside Pasay (v1.12.60).

    python scripts/fire_risk.py

A barangay's level is high, medium or low by how crowded it is and how far its
middle is from the nearest fire station (the rule: app/services/fire_levels.py).

It reads only files in docs/ (the 2020 Census, PSA's outlines, OpenStreetMap's
fire stations), writes docs/metro-manila/metro-manila-fire-risk-estimates.csv
for scripts/load_metro_layers.py, and prints how far the same rule agrees with
Pasay's own list, which stays as it is. An estimate, never a BFP designation:
docs/data-sources.md says where each number comes from and how weak it is.
"""

from __future__ import annotations

import csv
import gzip
import json
import math
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.fire_levels import Level, level  # noqa: E402

DOCS = ROOT / "docs"
OUTLINES = DOCS / "barangays" / "ncr-barangays-psa.geojson.gz"
BARANGAYS = DOCS / "barangays" / "metro-manila-barangays.csv"
PASAY = DOCS / "barangays" / "pasay-high-fire-risk-barangays.csv"
PEOPLE = DOCS / "metro-manila" / "metro-manila-population-2020.csv"
STATIONS = DOCS / "metro-manila" / "metro-manila-fire-stations-osm.csv"
ESTIMATES = DOCS / "metro-manila" / "metro-manila-fire-risk-estimates.csv"

# When the people, the outlines and the stations were last read together.
ESTIMATED_ON = date(2026, 12, 25)

# Metres east and north of the middle of Metro Manila: flat enough at this size.
_LAT0, _LNG0 = 14.58, 121.03
_M_PER_LAT, _M_PER_LNG = 110_625.0, 111_320 * math.cos(math.radians(_LAT0))

Point = tuple[float, float]


@dataclass(frozen=True)
class Estimate:
    pcode: str
    city: str
    people: int
    people_per_hectare: float
    station_m: int

    @property
    def level(self) -> Level:
        return level(self.people_per_hectare, self.station_m)

    @property
    def high(self) -> bool:
        return self.level == "high"


def metres(lng: float, lat: float) -> Point:
    return (lng - _LNG0) * _M_PER_LNG, (lat - _LAT0) * _M_PER_LAT


def _area_and_middle(ring: list[Point]) -> tuple[float, Point]:
    """A ring's area in square metres (its sign is its direction) and middle."""
    double = east = north = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1], strict=True):
        cross = x0 * y1 - x1 * y0
        double += cross
        east += (x0 + x1) * cross
        north += (y0 + y1) * cross
    return double / 2, (east / (3 * double), north / (3 * double))


def size(geometry: dict[str, Any]) -> tuple[float, Point]:
    """A barangay's area in square metres, holes left out, and the middle of its
    largest part."""
    parts = geometry["coordinates"]
    if geometry["type"] == "Polygon":
        parts = [parts]
    total, largest, middle = 0.0, 0.0, (0.0, 0.0)
    for outer, *holes in parts:
        area, centre = _area_and_middle([metres(p[0], p[1]) for p in outer])
        total += abs(area)
        total -= sum(abs(_area_and_middle([metres(p[0], p[1]) for p in h])[0]) for h in holes)
        if abs(area) > largest:
            largest, middle = abs(area), centre
    return total, middle


def _rows(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def estimate() -> list[Estimate]:
    """Every barangay with a census count, Pasay's too."""
    with gzip.open(OUTLINES, "rt", encoding="utf-8") as f:
        outlines = {
            x["properties"]["adm4_pcode"]: x["geometry"] for x in json.load(f)["features"]
        }
    city = {r["pcode"]: r["city"] for r in _rows(BARANGAYS)}
    stations = [metres(float(r["longitude"]), float(r["latitude"])) for r in _rows(STATIONS)]
    estimates = []
    for row in _rows(PEOPLE):
        area, middle = size(outlines[row["pcode"]])
        people = int(row["people"])
        estimates.append(
            Estimate(
                pcode=row["pcode"],
                city=city[row["pcode"]],
                people=people,
                people_per_hectare=round(people / (area / 10_000), 1),
                station_m=round(min(math.dist(middle, s) for s in stations)),
            )
        )
    return sorted(estimates, key=lambda e: e.pcode)


def pasays_medium(estimates: list[Estimate]) -> set[int]:
    """Pasay's barangays, by number, that are not on its list and not low by the
    rule: what app/services/fire_levels.py keeps."""
    listed = {r["pcode"] for r in _rows(PASAY)}
    return {
        int(e.pcode[-3:])
        for e in estimates
        if e.city == "Pasay" and e.pcode not in listed and e.level != "low"
    }


def agreement(estimates: list[Estimate]) -> tuple[int, int, int, int]:
    """Pasay's barangays: how many the rule calls high, how many of those are on
    Pasay's own list, and how many are on the list and in the city at all."""
    listed = {r["pcode"] for r in _rows(PASAY)}
    pasay = [e for e in estimates if e.city == "Pasay"]
    high = [e for e in pasay if e.high]
    return len(high), sum(e.pcode in listed for e in high), len(listed), len(pasay)


def write(estimates: list[Estimate]) -> None:
    with open(ESTIMATES, "w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(
            ["pcode", "city", "high", "people", "people_per_hectare", "station_m", "estimated_on"]
        )
        for e in estimates:
            if e.city != "Pasay":
                out.writerow(
                    [e.pcode, e.city, "yes" if e.high else "no", e.people,
                     e.people_per_hectare, e.station_m, ESTIMATED_ON.isoformat()]
                )


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    estimates = estimate()
    write(estimates)
    elsewhere = [e for e in estimates if e.city != "Pasay"]
    print(f"{len(elsewhere)} barangays outside Pasay; high, medium and low:")
    for city in sorted({e.city for e in elsewhere}):
        levels = Counter(e.level for e in elsewhere if e.city == city)
        print(f"  {city}: {levels['high']}, {levels['medium']}, {levels['low']}")
    print(f"Medium in Pasay, beside its list: {sorted(pasays_medium(estimates))}")
    called, right, listed, pasay = agreement(estimates)
    print(
        f"In Pasay the same rule calls {called} of {pasay} high; {right} of them "
        f"({right / called:.0%}) are on Pasay's list, which holds {listed / pasay:.0%} of the city."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
