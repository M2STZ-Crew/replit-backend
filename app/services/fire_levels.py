"""A barangay's fire risk in three levels (v1.12.63; 25 Dec 2026: "high = red,
medium = orange, low = yellow").

How crowded it is and how far help is (scripts/fire_risk.py works both out, from
the 2020 Census, PSA's outlines and OpenStreetMap's fire stations):

- high: 900 or more people per hectare, or 500 or more with the nearest fire
  station over 1 km away;
- medium: 500 or more, or 250 or more with the nearest over 1 km away;
- low: every other.

In Pasay only the barangays on its own list (public.fire_risk_barangays, from
fire records) are high. The rule tells the others apart, and one it calls high
is medium there.

RepLiT's own estimate, never a BFP designation: docs/data-sources.md says how
weak it is.
"""

from __future__ import annotations

from typing import Literal

Level = Literal["high", "medium", "low"]

# People per hectare.
VERY_CROWDED = 900
CROWDED = 500
BUSY = 250
FAR_M = 1000

# Pasay's barangays that are not on its list and medium by the rule, by number.
# public.fire_risk_estimates holds the other cities only.
_PASAY_MEDIUM = frozenset(
    [
        *range(1, 6), 7, 8, *range(14, 18), 19, 22, *range(29, 33), 34, 36, 42, 43, 45, 46, 50,
        52, 53, 56, 68, 69, 71, 72, 80, 81, 82, 84, 86, 89, 90, 91, *range(108, 112),
        *range(122, 127), 158, 160, *range(162, 168), *range(169, 178),
    ]
)  # fmt: skip
_PASAY = "PH1307605"


def level(people_per_hectare: float, station_m: int) -> Level:
    """The rule itself."""
    far = station_m > FAR_M
    if people_per_hectare >= VERY_CROWDED or (people_per_hectare >= CROWDED and far):
        return "high"
    if people_per_hectare >= CROWDED or (people_per_hectare >= BUSY and far):
        return "medium"
    return "low"


def level_of(
    pcode: str, *, listed: bool, people_per_hectare: float | None, station_m: int | None
) -> Level | None:
    """What the map paints a barangay: ``listed`` on Pasay's own list; None where
    nobody was counted (Manila North Cemetery, the mall at Tutuban)."""
    if listed:
        return "high"
    if pcode.startswith(_PASAY):
        return "medium" if int(pcode[len(_PASAY) :]) in _PASAY_MEDIUM else "low"
    if people_per_hectare is None or station_m is None:
        return None
    return level(float(people_per_hectare), int(station_m))
