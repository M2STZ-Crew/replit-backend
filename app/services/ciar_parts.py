"""The CIAR's six parts, built from an incident's facts (v1.12.57; Figma ADM-62,
COO-14d).

Parts I to V say what the records and the captains' reports say, and Part VI is
the AI's narrative of them. Each part is a list of rows, a label and what is on
record for it, already in words: the console, the app and the PDF print the same
ones, and a locked CIAR keeps them exactly as they were written.

A row with a ``key`` holds something a person reported, so an Admin can put a
correction of it on record. What the server measured or counted has none.

Pure: ``facts`` is what app.services.ai_summary.gather_incident_facts builds.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from app.schemas.alarm import alarm_label
from app.schemas.post_incident_report import source_worked
from app.services.ai_summary import PH_TIME, why_no_report
from app.services.fire_type import fire_type_text
from app.services.incident_records import (
    ANSWER,
    KIND,
    action_words,
    signs_text,
    smoke_text,
    units_text,
    water_text,
)

NOT_RECORDED = "Not recorded"
NARRATIVE = "narrative"

# Reports this close together are one burst of the same news.
_PEAK_WINDOW = timedelta(minutes=5)
# Each report has a row of its own up to here; the rest are counted.
_MOST_REPORT_ROWS = 100

_BADGES = ("green check", "green", "light green", "yellow")
_ASKED_FOR = (
    ("Fire", ("fire_volunteer", "bfp")),
    ("Police", ("police",)),
    ("Medical", ("medical",)),
    ("Barangay", ("barangay",)),
)
_SMOKE_SHORT = {"thick_black": "thick black", "grey_white": "grey-white", "other": "other"}
_SOURCES = {
    "hydrant": ("hydrant", "hydrants"),
    "cistern": ("cistern", "cisterns"),
    "body_of_water": ("body of water", "bodies of water"),
}

Row = dict[str, Any]
Part = dict[str, Any]


# --------------------------------------------------------------------------- #
# Words
# --------------------------------------------------------------------------- #
def _moment(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value).astimezone(PH_TIME) if value else None


def _clock(value: str | None, day: date | None, *, seconds: bool = True) -> str | None:
    """"9:38:51 PM" in Philippine time. A time on another day than the first
    report's says which: "Nov 29, 12:04:10 AM". One a captain picked was picked
    to the minute."""
    moment = _moment(value)
    if moment is None:
        return None
    minutes = f"{moment:%M:%S}" if seconds else f"{moment:%M}"
    time = f"{moment.hour % 12 or 12}:{minutes} {'AM' if moment.hour < 12 else 'PM'}"
    if day is None or moment.date() == day:
        return time
    return f"{moment:%b} {moment.day}, {time}"


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _row(label: str, *said: str | None, key: str | None = None) -> Row:
    text = " \u00b7 ".join(s for s in said if s)
    return {"key": key, "label": label, "text": text or NOT_RECORDED}


def _who(name: str | None, *rest: str | None) -> str | None:
    return ", ".join(p for p in (name, *rest) if p) or None


def _team(report: dict[str, Any]) -> str:
    return str(report.get("organization") or report.get("filed_by") or "A team")


def _teams_say(said: list[tuple[str, str]]) -> str | None:
    """What the teams reported: once when they agree, or with each one's name."""
    given = [(team, text) for team, text in said if text]
    if len({text for _, text in given}) <= 1:
        return given[0][1] if given else None
    return "; ".join(f"{team}: {text}" for team, text in given)


def _part(
    key: str,
    numeral: str,
    title: str,
    summary: str,
    rows: list[Row],
    *,
    heading: str | None = None,
    groups: list[dict[str, Any]] | None = None,
    text: str | None = None,
) -> Part:
    return {
        "key": key,
        "numeral": numeral,
        # Its name in the list of parts, and over the part itself.
        "title": title,
        "heading": heading or title,
        "summary": summary,
        "rows": rows,
        "groups": groups or [],
        "text": text,
    }


# --------------------------------------------------------------------------- #
# The parts
# --------------------------------------------------------------------------- #
def _busiest(times: list[str]) -> tuple[str | None, int]:
    """The five minutes with the most reports: when the last of them came in,
    and how many they were."""
    moments = [datetime.fromisoformat(t) for t in times]
    best, most, start = None, 0, 0
    for end, moment in enumerate(moments):
        while moment - moments[start] > _PEAK_WINDOW:
            start += 1
        if end - start + 1 > most:
            best, most = times[end], end - start + 1
    return best, most


def _confidence(facts: dict[str, Any]) -> str | None:
    score = (facts.get("confidence") or {}).get("score")
    if score is None:
        return None
    band = str((facts.get("confidence") or {}).get("band") or "")
    return " \u00b7 ".join(p for p in (f"{float(score):.2f}", band.capitalize()) if p)


def _arrival(facts: dict[str, Any], day: date | None) -> list[str | None]:
    """When the first unit arrived, who, and on what (else of which team)."""
    first = (facts.get("records") or {}).get("first_arrived")
    if not first:
        return [_clock(facts["timestamps"].get("arrived_at"), day)]
    unit = first.get("unit")
    if not unit:
        # Nobody named a vehicle on the way; the team's report has the one it took.
        took = [
            r.get("units") or []
            for r in facts.get("post_incident_reports") or []
            if r.get("organization") and r["organization"] == first.get("organization")
        ]
        unit = took[0][0].get("name") if len(took) == 1 and len(took[0]) == 1 else None
    return [_clock(first["at"], day), _who(first.get("by"), unit or first.get("organization"))]


def _timeline(facts: dict[str, Any], day: date | None) -> Part:
    ts, records = facts["timestamps"], facts.get("records") or {}
    reports = records.get("reports") or []
    first = reports[0] if reports else {"at": ts.get("reported_at"), "badge": None}
    badge = first["badge"]
    peak_at, peak = _busiest([r["at"] for r in reports])
    acknowledged = records.get("first_acknowledged") or {"at": ts.get("accepted_at")}
    rows = [
        _row("Date", f"{day:%B} {day.day}, {day.year}" if day else None),
        _row(
            "First report",
            _clock(first["at"], day),
            badge if badge in (None, "green check") else f"{badge} badge",
        ),
    ]
    if peak:
        clustered = _count(peak, "report" if peak == 1 else "clustered report")
        rows.append(_row("Peak report volume", _clock(peak_at, day), clustered))
    rows += [
        _row(
            "First acknowledge",
            _clock(acknowledged["at"], day),
            _who(acknowledged.get("by"), acknowledged.get("organization")),
            key="first_acknowledge",
        ),
        _row("Arrived on scene", *_arrival(facts, day), key="arrived"),
    ]
    if facts.get("alarm_level"):
        rows.append(_row("Alarm level", alarm_label(facts["alarm_level"])))
    if ts.get("under_control_at"):
        rows.append(
            _row("Under control", _clock(ts["under_control_at"], day), key="under_control")
        )
    rows += [
        _row("Fire out confirmed", _clock(ts.get("fire_out_at"), day), key="fire_out"),
        _row("Final confidence", _confidence(facts)),
    ]
    summary = f"Confidence {_confidence(facts)}" if _confidence(facts) else "Times on record"
    return _part("timeline", "I", "Timeline and confidence", summary, rows)


def _scene(facts: dict[str, Any]) -> Part:
    reports = facts.get("post_incident_reports") or []
    fire_type = fire_type_text(facts.get("fire_type"), facts.get("fire_subtype"))
    false_alarm = [
        (_team(r), str(r.get("false_alarm_note") or "Yes")) for r in reports if r.get("false_alarm")
    ]
    requested = (facts.get("records") or {}).get("agencies_requested") or []
    rows = [_row("False alarm", _teams_say(false_alarm), key="false_alarm")] if false_alarm else []
    rows += [
        _row("Fire type", fire_type, key="fire_type"),
        _row(
            "Smoke colour",
            _teams_say([(_team(r), smoke_text(r)) for r in reports]),
            key="smoke_colour",
        ),
        _row(
            "Sound and visual signs",
            _teams_say([(_team(r), signs_text(r)) for r in reports]),
            key="scene_signs",
        ),
        _row(
            "Agencies requested",
            ", ".join(name for name, asked in _ASKED_FOR if any(a in requested for a in asked)),
        ),
    ]
    for number, report in enumerate(reports, start=1):
        if report.get("notes"):
            rows.append(
                _row(
                    "Narrative" if len(reports) == 1 else f"Narrative \u00b7 {_team(report)}",
                    str(report["notes"]),
                    key=f"report{number}.narrative",
                )
            )

    seen: list[str] = []
    for report in reports:
        for smoke in report.get("smoke_colours") or []:
            if smoke not in seen:
                seen.append(smoke)
    smoke_seen = " and ".join(_SMOKE_SHORT.get(s, s) for s in seen)
    summary = " \u00b7 ".join(
        p for p in (fire_type, f"{smoke_seen} smoke" if smoke_seen else None) if p
    )
    return _part(
        "scene",
        "II",
        "Scene profile",
        "False alarm" if false_alarm else summary or NOT_RECORDED,
        rows,
        heading="Scene profile \u2014 Coordinator observations",
    )


def _media(report: dict[str, Any]) -> str | None:
    kinds = [k for k in ("photo", "video") if report.get(k)]
    return " and ".join(kinds) or None


def _told(report: dict[str, Any], day: date | None) -> str | None:
    """What came with a report, when it was written if it waited for a signal, and
    whether its place was set by hand (v1.12.74) or made up by an app (v1.12.75)."""
    written = report.get("written_at")
    told = [
        _media(report),
        f"written {_clock(written, day, seconds=False)}" if written else None,
        "place set on the map" if report.get("by_hand") else None,
        "place from a fake-GPS app" if report.get("mocked") else None,
    ]
    return ", ".join(t for t in told if t) or None


def _evidence(facts: dict[str, Any], day: date | None) -> Part:
    records = facts.get("records") or {}
    reports = records.get("reports") or []
    total = len(reports) or int(facts.get("report_count") or 0)
    photos = sum(1 for r in reports if r.get("photo"))
    videos = sum(1 for r in reports if r.get("video"))
    badges = Counter(r["badge"] for r in reports)
    neighbors = facts.get("neighborhood") or {}
    asked = neighbors.get("alerted") or 0
    roll = records.get("roll_call") or {}
    safe, need_help = roll.get("safe", 0), roll.get("need_help", 0)
    votes = records.get("fire_out_votes") or 0
    rows = [
        _row(
            "Reports",
            str(total),
            ", ".join(
                _count(n, kind) for n, kind in ((photos, "photo"), (videos, "video")) if n
            ),
        ),
        _row(
            "Reporters' badges",
            ", ".join(f"{badges[badge]} {badge}" for badge in _BADGES if badges[badge]),
        ),
        _row(
            "Citizens asked nearby",
            _count(asked, "citizen") if asked else "None",
            f"{neighbors.get('responded') or 0} answered, "
            f"{neighbors.get('confirmed') or 0} saw it too"
            if asked
            else None,
        ),
        _row(
            "Safety roll call",
            f"{safe} safe, {need_help} need help, {roll.get('not_in_area', 0)} not in the area",
        ),
    ]
    if votes:
        rows.append(_row("Said the fire looked out", _count(votes, "citizen")))
    listed = [
        _row(
            f"Report {number}",
            _clock(report["at"], day),
            report["badge"] if report["badge"] == "green check" else f"{report['badge']} badge",
            _told(report, day),
        )
        for number, report in enumerate(reports[:_MOST_REPORT_ROWS], start=1)
    ]
    more = len(reports) - len(listed)
    return _part(
        "evidence",
        "III",
        "Evidence trail",
        f"{_count(total, 'report')} \u00b7 {safe} safe, {need_help} need help",
        rows,
        heading="Crowdsourced evidence trail",
        groups=(
            [
                {
                    "title": "Reports in the order they came in",
                    "sub": f"and {_count(more, 'more report', 'more reports')}" if more else None,
                    "rows": listed,
                }
            ]
            if listed
            else []
        ),
    )


def _actor(entry: dict[str, Any]) -> str:
    if entry.get("role") is None:
        return "System"
    if entry["role"] == "general_user":
        return "A citizen"
    return _who(entry.get("by"), entry.get("organization")) or "Staff"


def _command(facts: dict[str, Any], day: date | None) -> Part:
    entries = (facts.get("records") or {}).get("entries") or []
    return _part(
        "command",
        "IV",
        "Command audit log",
        f"{_count(len(entries), 'entry', 'entries')}, append-only",
        [
            _row(action_words(e["action"]), _clock(e["at"], day), _actor(e), e.get("detail"))
            for e in entries
        ],
    )


def _merged_water(reports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The sources in the teams' reports, each once, with whether it worked as
    the last team to say had it."""
    sources: dict[tuple[str, str], dict[str, Any]] = {}
    for report in reports:
        for used in report.get("water_used") or []:
            source = (str(used.get("source_type")), str(used.get("source_id") or used["name"]))
            kept = sources.setdefault(source, dict(used))
            if (worked := source_worked(used)) is not None:
                kept["worked"] = worked
    return list(sources.values())


def _sources(water: list[dict[str, Any]]) -> str | None:
    """"2 hydrants", "1 hydrant and 1 cistern"."""
    kinds = Counter(str(w.get("source_type")) for w in water)
    said = [_count(kinds[kind], *names) for kind, names in _SOURCES.items() if kinds[kind]]
    return " and ".join(said) or None


def _units(report: dict[str, Any]) -> str:
    return ", ".join(
        f"{u['name']} ({u['type']})" if u.get("type") else str(u["name"])
        for u in report.get("units") or []
    )


def _crew(report: dict[str, Any]) -> str:
    return ", ".join(
        f"{m['name']} ({m['role']})" if m.get("role") else str(m["name"])
        for m in report.get("roster") or []
    )


def _team_group(report: dict[str, Any], number: int, day: date | None) -> dict[str, Any]:
    """What one team sent, as its captain reported it."""

    def said(label: str, text: str | None, field: str) -> Row:
        return _row(label, text, key=f"report{number}.{field}")

    def picked(field: str) -> str | None:
        return _clock(report.get(field), day, seconds=False)

    return {
        "title": _team(report),
        "sub": f"Reported by {report.get('filed_by') or 'the team captain'}, "
        f"{_clock(report.get('submitted_at'), day) or 'no time on record'}",
        "rows": [
            said("Time of the incident", picked("incident_at"), "incident_at"),
            said("Time the fire was out", picked("fire_out_at"), "fire_out_at"),
            said("Units", _units(report), "units"),
            said("Driver", report.get("driver_name"), "driver"),
            said("Crew", _crew(report), "crew"),
            said("Equipment taken", ", ".join(report.get("equipment_taken") or []), "equipment"),
        ],
    }


def _resources(facts: dict[str, Any], day: date | None) -> Part:
    records = facts.get("records") or {}
    reports = facts.get("post_incident_reports") or []
    answered = records.get("answered") or []
    came = [a for a in answered if a.get("arrived")]
    # Before arrivals were recorded, a team that reported on the fire was there.
    on_scene = [units_text(a["name"], a["arrived"]) for a in came] or [_team(r) for r in reports]
    water = _merged_water(reports) or records.get("water") or []
    backup: dict[str, int | None] = {}
    for report in reports:
        for other in report.get("backup_arrived") or []:
            backup[other["name"]] = max(backup.get(other["name"]) or 0, other.get("units") or 0)
    rows = [
        _row("On scene", ", ".join(on_scene), key="on_scene"),
        _row("Water used", water_text(water), key="water_used"),
        _row(
            "Backup that arrived",
            ", ".join(units_text(name, units) for name, units in backup.items()),
            key="backup",
        ),
    ]
    for asked in records.get("requests") or []:
        by = f"asked by {asked['organization']}" if asked.get("organization") else None
        answer = ANSWER.get(asked["status"], asked["status"])
        to = asked.get("to_organization")
        rows.append(
            _row(
                f"{KIND.get(asked['kind'], 'Help')} requested",
                _clock(asked["at"], day),
                _who(asked.get("what"), by, f"{asked['urgency']} urgency"),
                f"{to}: {answer}" if to else answer,
            )
        )
    for code in facts.get("fire_codes") or []:
        rows.append(
            _row(
                "Fire code",
                _clock(code.get("pressed_at"), day),
                " ".join(p for p in (code.get("code"), code.get("name")) if p),
            )
        )
    for missing in facts.get("no_reports") or []:
        team = missing["team"] or "Any fire team"
        rows.append(_row("No report from", f"{team}: {why_no_report(missing)}"))
    agencies = len(came) or len({_team(r) for r in reports})
    return _part(
        "resources",
        "V",
        "Resources and logistics",
        " \u00b7 ".join(
            p for p in (_sources(water), f"{_count(agencies, 'agency', 'agencies')} on scene") if p
        ),
        rows,
        groups=[_team_group(r, n, day) for n, r in enumerate(reports, start=1)],
    )


def build_parts(facts: dict[str, Any], narrative: str | None) -> list[Part]:
    """Parts I to VI. ``narrative`` is None while the AI has written none."""
    first = _moment(facts["timestamps"].get("reported_at"))
    day = first.date() if first else None
    return [
        _timeline(facts, day),
        _scene(facts),
        _evidence(facts, day),
        _command(facts, day),
        _resources(facts, day),
        _part(
            NARRATIVE,
            "VI",
            "Formal narrative",
            "Written by AI from parts I\u2013V" if narrative else "Not written yet",
            [],
            text=narrative,
        ),
    ]


# --------------------------------------------------------------------------- #
# What a correction can be about
# --------------------------------------------------------------------------- #
def correctable(parts: list[Part]) -> list[dict[str, str | None]]:
    """The fields an Admin can correct, in the document's order: ``field``, its
    ``label`` and what the CIAR says (``value``; None for the narrative, which
    is too long to quote)."""
    fields: list[dict[str, str | None]] = []
    for part in parts:
        fields += [
            {"field": r["key"], "label": r["label"], "value": r["text"]}
            for r in part["rows"]
            if r.get("key")
        ]
        several = len(part["groups"]) > 1
        for group in part["groups"]:
            fields += [
                {
                    "field": r["key"],
                    "label": f"{r['label']} \u00b7 {group['title']}" if several else r["label"],
                    "value": r["text"],
                }
                for r in group["rows"]
                if r.get("key")
            ]
        if part["key"] == NARRATIVE and part["text"]:
            fields.append({"field": NARRATIVE, "label": part["title"], "value": None})
    return fields
