"""What staff have to know about a fire's reports before they rely on them
(v1.12.74).

- How exact its place is. A phone that gives only its approximate location is up
  to 2 km off: the fire stood in the wrong city, and no page said so.
- Whether its reporter put the place on the map by hand, because the phone could
  not or may not say it, or an app on the phone made it up (v1.12.75).
- When it was written. A report that waited on the phone for a signal arrived as
  a fire that started now.
"""

from __future__ import annotations

# Metres. Every report of a fire that is less exact than this is worth a word.
EXACT_M = 200
# What a phone calls 0 m or 300 km is no measure; an int4 has to hold it.
_VAGUEST_M = 100_000

# What POST /reports/submit takes as `place`.
BY_HAND = "by_hand"
MOCKED = "mocked"

# A report that took less than this to go out did not wait for anything.
SAVED_FOR_S = 120.0
_LONGEST_S = 30 * 86_400.0


def waited(raw: str | None) -> float | None:
    """The seconds a report waited on the phone, by the phone's own clock. None
    for one that did not, and for what is no number: no report is refused for
    it."""
    try:
        seconds = float(raw or 0)
    except ValueError:
        return None
    # A number that isn't one compares as false.
    return min(seconds, _LONGEST_S) if seconds >= SAVED_FOR_S else None


def report_facts_sql(area: str) -> str:
    """Four columns for the fire ``area``: how many metres off its place may be,
    while no report of it is exact; whether nobody but a hand on the map says
    where it is, or nobody but a fake-GPS app; and when it was last written
    about, while nobody has sent anything fresh."""

    def of(what: str) -> str:
        return (
            f"(select {what} from public.area_reports ar "
            f"join public.reports r on r.id = ar.report_id where ar.area_id = {area}.id)"
        )

    off = "min(r.device_gps_accuracy_m)"
    # least() leaves a null out: on its own it would make "not known" 100 km.
    exact = of(
        f"case when {off} > {EXACT_M} then round(least({off}, {_VAGUEST_M}))::int end"
    )
    return f"""
    {exact} as place_exact_to_m,
    {of("coalesce(bool_and(r.place_by_hand), false)")} as place_by_hand,
    {of("coalesce(bool_or(r.place_mocked) and bool_and(r.place_mocked or r.place_by_hand), false)")}
        as place_mocked,
    {of("case when bool_and(r.written_at is not null) then max(r.written_at) end")}
        as written_at"""
