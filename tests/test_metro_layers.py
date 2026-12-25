"""v1.12.60: the map's layers for every city of Metro Manila.

25 Dec 2026: "apply the map layers we did before (like risk zones, evacuation
sites like basketball courts, hydrants, bodies of water, and more) but in the
whole metro manila". The files scripts/load_metro_layers.py loads, and the
fire-risk estimate scripts/fire_risk.py makes from them.
"""

from __future__ import annotations

import csv
from collections import Counter
from typing import Any

import pytest

from scripts import fire_risk
from scripts.fire_risk import Estimate
from scripts.load_metro_layers import check, read

CITIES = {
    "Caloocan", "Las Piñas", "Makati", "Malabon", "Mandaluyong", "Manila", "Marikina",
    "Muntinlupa", "Navotas", "Parañaque", "Pasay", "Pasig", "Pateros", "Quezon City",
    "San Juan", "Taguig", "Valenzuela",
}  # fmt: skip


def _city(name: str) -> str:
    return name if name == "Quezon City" else name.removesuffix(" City")


def test_every_city_has_stations_hospitals_and_courts() -> None:
    facilities, courts, estimates = read()

    assert check(facilities, courts, estimates) == []
    assert Counter(f["kind"] for f in facilities) == {
        "fire_station": 221,
        "police_station": 238,
        "hospital": 176,
    }
    for kind in ("fire_station", "police_station", "hospital"):
        assert {_city(f["city"]) for f in facilities if f["kind"] == kind} == CITIES, kind
    assert {_city(c["city"]) for c in courts} == CITIES
    assert Counter(c["has_roof"] for c in courts) == {False: 789, True: 79}


def test_no_place_in_the_files_is_a_duplicate_or_nameless() -> None:
    facilities, courts, _ = read()
    for place in [*facilities, *courts]:
        assert place["name"] == place["name"].strip() != ""
        assert place["source"].startswith("openstreetmap:")
        assert place["address"], place["name"]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda f, c, e: f.append(dict(f[0])), "a facility appears twice"),
        (lambda f, c, e: c.clear(), "no court at all"),
        (lambda f, c, e: f[0].update(latitude=10.3), "has no place in Metro Manila"),
        (lambda f, c, e: c[0].update(name=""), "has no place in Metro Manila"),
        (lambda f, c, e: e.append(dict(e[0])), "a barangay is estimated twice"),
        (lambda f, c, e: e[0].update(city="Pasay"), "Pasay has its own list"),
    ],
)
def test_a_wrong_file_is_never_loaded(change: Any, problem: str) -> None:
    files = read()
    change(*files)
    assert any(problem in p for p in check(*files))


@pytest.mark.parametrize(
    ("per_hectare", "station_m", "high"),
    [
        (900.0, 100, True),
        (899.9, 1000, False),
        (899.9, 1001, True),
        (500.0, 1001, True),
        (499.9, 5000, False),
    ],
)
def test_high_is_very_crowded_or_crowded_and_far_from_a_station(
    per_hectare: float, station_m: int, high: bool
) -> None:
    assert Estimate("PH1303901001", "Manila", 1000, per_hectare, station_m).high is high


def test_a_barangays_size_leaves_out_its_holes() -> None:
    def square(west: float, south: float, side: float) -> list[list[float]]:
        return [
            [west, south], [west + side, south], [west + side, south + side],
            [west, south + side], [west, south],
        ]  # fmt: skip

    whole, middle = fire_risk.size({"type": "Polygon", "coordinates": [square(121.0, 14.5, 0.01)]})
    assert whole == pytest.approx(1106.25 * 1077.4, rel=0.002)
    assert middle == pytest.approx(fire_risk.metres(121.005, 14.505), abs=1)

    big, hole = square(121.0, 14.5, 0.01), square(121.002, 14.502, 0.005)
    ring = {"type": "Polygon", "coordinates": [big, hole]}
    assert fire_risk.size(ring)[0] == pytest.approx(whole * 0.75, rel=0.001)

    # In two parts, the middle is the larger one's.
    two = {"type": "MultiPolygon", "coordinates": [[square(121.1, 14.6, 0.001)], [big]]}
    assert fire_risk.size(two)[0] == pytest.approx(whole * 1.01, rel=0.001)
    assert fire_risk.size(two)[1] == pytest.approx(middle, abs=1)


def test_the_estimates_file_is_what_the_script_makes() -> None:
    estimates = fire_risk.estimate()
    with open(fire_risk.ESTIMATES, encoding="utf-8", newline="") as f:
        written = {r["pcode"]: r for r in csv.DictReader(f)}

    assert {e.pcode for e in estimates if e.city != "Pasay"} == written.keys()
    for e in estimates:
        if e.city == "Pasay":
            continue
        row = written[e.pcode]
        assert (row["city"], row["high"], int(row["people"]), int(row["station_m"])) == (
            e.city, "yes" if e.high else "no", e.people, e.station_m,
        )  # fmt: skip
        assert float(row["people_per_hectare"]) == e.people_per_hectare


def test_the_notes_give_the_estimates_true_numbers() -> None:
    """How weak it is, is said with today's numbers."""
    notes = " ".join((fire_risk.DOCS / "data-sources.md").read_text(encoding="utf-8").split())
    estimates = fire_risk.estimate()
    elsewhere = [e for e in estimates if e.city != "Pasay"]
    high = Counter(e.city for e in elsewhere if e.high)
    called, right, listed, pasay = fire_risk.agreement(estimates)

    assert (
        f"{sum(high.values())} of {len(elsewhere):,} barangays, {high['Manila']} of them in "
        f"Manila and {high['Caloocan']} in Caloocan, and none in nine of the other cities"
    ) in notes
    assert len(CITIES - {"Pasay"} - high.keys()) == 9
    assert (
        f"it calls {called} of Pasay's {pasay} barangays high, and {right} of those "
        f"({right / called:.0%}) are on the list, which holds {listed / pasay:.0%} of the city"
    ) in notes
