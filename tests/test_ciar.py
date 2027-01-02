"""The six-part CIAR: built from the records, locked, and closing the incident
(v1.12.57; hermetic).

Figma ADM-62 to 66 and COO-14 to 14d: Parts I to V come straight from the
records and Part VI is the AI's; the incident closes when it is attached; a try
that fails is made again without anyone asking; and nobody edits it. An Admin
puts a correction on record beside it.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user, get_database
from app.api.routes import ciar as ciar_routes
from app.core.exceptions import ConflictError, ExternalServiceError
from app.integrations.deepseek_ai import SummaryResult
from app.main import app
from app.schemas.auth import AuthenticatedUser
from app.services import ai_summary, ciar, corrections, incident_records
from app.services.ai_summary import SUMMARY_RETRY_AFTER, IncidentFacts
from app.services.ciar_parts import build_parts, correctable
from app.services.pdf_report import build_fire_out_pdf
from app.workers import ciar as ciar_worker
from tests.test_phase14 import _pdf_text

_AREA = uuid4()
_FILED = datetime(2026, 11, 28, 14, 24, tzinfo=UTC)  # 10:24 PM in Manila


# --------------------------------------------------------------------------- #
# The incident Figma's ADM-62 shows
# --------------------------------------------------------------------------- #
def _report(**over: Any) -> dict[str, Any]:
    return {
        "filed_by": "R. Alonzo",
        "filed_by_agency": "fire_volunteer",
        "organization": "Pasay Fire Volunteers",
        "incident_at": "2026-11-28T13:38:00+00:00",
        "fire_out_at": "2026-11-28T14:11:00+00:00",
        "units": [{"name": "Tanker 1", "type": "Tanker"}],
        "truck_label": "Tanker 1",
        "truck_type": "Tanker",
        "driver_name": "M. Bautista",
        "roster": [{"name": "M. Bautista"}, {"name": "J. Pineda"}],
        "equipment_taken": ["Hose line"],
        "smoke_colours": ["grey_white"],
        "scene_signs": ["electrical_arcing"],
        "water_used": [
            {
                "source_type": "hydrant",
                "name": "H-074 \u00b7 Taft Avenue hydrant",
                "worked": True,
            }
        ],
        "backup_arrived": [{"name": "BFP Pasay", "units": 2}],
        "notes": "Second floor well alight when we arrived.",
        "false_alarm": False,
        "false_alarm_note": None,
        "submitted_at": _FILED.isoformat(),
        **over,
    }


def _resident(at: str, badge: str = "yellow", **over: Any) -> dict[str, Any]:
    return {"at": at, "badge": badge, "photo": True, "video": False, **over}


def _facts(**over: Any) -> dict[str, Any]:
    reports = [
        _resident("2026-11-28T13:38:51+00:00", "green check"),
        *(_resident(f"2026-11-28T13:{m}:10+00:00") for m in (40, 41, 42)),
        _resident("2026-11-28T13:42:40+00:00", "light green"),
        _resident("2026-11-28T13:43:02+00:00", "green", video=True),
        _resident("2026-11-28T13:43:10+00:00"),
        _resident("2026-11-28T13:59:10+00:00", photo=False, video=True),
    ]
    records = {
        "reports": reports,
        "agencies_requested": ["medical", "fire_volunteer", "bfp"],
        "roll_call": {"safe": 12, "need_help": 0, "not_in_area": 1},
        "fire_out_votes": 3,
        "first_acknowledged": {
            "at": "2026-11-28T13:41:12+00:00",
            "by": "R. Alonzo",
            "organization": "Pasay Fire Volunteers",
        },
        "first_arrived": {
            "at": "2026-11-28T13:49:40+00:00",
            "by": "R. Alonzo",
            "organization": "Pasay Fire Volunteers",
            "unit": "Tanker 1",
        },
        "answered": [
            {"name": "Pasay Fire Volunteers", "agency": "fire_volunteer", "went": 3, "arrived": 2},
            {"name": "BFP Pasay", "agency": "bfp", "went": 2, "arrived": 2},
            {"name": "Barangay 76 Medical", "agency": "medical", "went": 1, "arrived": 0},
        ],
        "water": [],
        "requests": [
            {
                "at": "2026-11-28T13:55:00+00:00",
                "kind": "water",
                "what": "2,000 L",
                "urgency": "high",
                "status": "accepted",
                "organization": "Pasay Fire Volunteers",
                "to_organization": "BFP Pasay",
            }
        ],
        "entries": [
            {
                "at": "2026-11-28T13:41:12+00:00",
                "action": "incident.verify",
                "by": "R. Alonzo",
                "organization": "Pasay Fire Volunteers",
                "role": "sub_admin",
                "detail": None,
            },
            {
                "at": "2026-11-28T16:04:00+00:00",
                "action": "alarm.raise",
                "by": "E. Navarro",
                "organization": "BFP Pasay",
                "role": "admin",
                "detail": "2nd alarm. Strong wind",
            },
        ],
    }
    return {
        "designation": "Near F. Victor Street",
        "reference": "IR-2026-00142",
        "fire_type": "structural",
        "fire_subtype": "residential",
        "last_filed_at": _FILED.isoformat(),
        "area_code": "Area 3.2",
        "place_line": "F. Victor Street, Barangay 76, Pasay City",
        "status": "post_incident_report",
        "centroid": {"lat": 14.55, "lng": 121.0},
        "confidence": {"score": 0.86, "band": "high"},
        "report_count": len(reports),
        "alarm_level": "second_alarm",
        "timestamps": {
            "reported_at": "2026-11-28T13:38:51+00:00",
            "accepted_at": "2026-11-28T13:41:12+00:00",
            "dispatched_at": None,
            "en_route_at": "2026-11-28T13:42:00+00:00",
            "arrived_at": "2026-11-28T13:49:40+00:00",
            "under_control_at": None,
            "fire_out_at": "2026-11-28T14:11:02+00:00",
            "closed_at": None,
        },
        "acceptances": [],
        "neighborhood": {"alerted": 24, "responded": 9, "confirmed": 6},
        "post_incident_reports": [_report()],
        "fire_codes": [{"code": "FC-1", "name": "Arrived", "pressed_at": None}],
        "records": records,
        **over,
    }


def _parts(facts: dict[str, Any], narrative: str | None = "A narrative.") -> dict[str, Any]:
    return {p["key"]: p for p in build_parts(facts, narrative)}


def _rows(part: dict[str, Any]) -> dict[str, str]:
    return {r["label"]: r["text"] for r in part["rows"]}


# --------------------------------------------------------------------------- #
# The six parts
# --------------------------------------------------------------------------- #
def test_there_are_six_parts_in_the_design_s_order() -> None:
    parts = build_parts(_facts(), "A narrative.")
    assert [(p["numeral"], p["title"]) for p in parts] == [
        ("I", "Timeline and confidence"),
        ("II", "Scene profile"),
        ("III", "Evidence trail"),
        ("IV", "Command audit log"),
        ("V", "Resources and logistics"),
        ("VI", "Formal narrative"),
    ]
    assert parts[1]["heading"] == "Scene profile \u2014 Coordinator observations"
    assert parts[2]["heading"] == "Crowdsourced evidence trail"
    # The one line of each on the phone (COO-14d).
    assert [p["summary"] for p in parts] == [
        "Confidence 0.86 \u00b7 High",
        "Structural \u2014 Residential \u00b7 grey-white smoke",
        "8 reports \u00b7 12 safe, 0 need help",
        "2 entries, append-only",
        "1 hydrant \u00b7 2 agencies on scene",
        "Written by AI from parts I\u2013V",
    ]


def test_part_one_reads_as_the_design_does() -> None:
    assert _rows(_parts(_facts())["timeline"]) == {
        "Date": "November 28, 2026",
        "First report": "9:38:51 PM \u00b7 green check",
        # Seven of the eight came within five minutes; the last of them at 9:43:10.
        "Peak report volume": "9:43:10 PM \u00b7 7 clustered reports",
        "First acknowledge": "9:41:12 PM \u00b7 R. Alonzo, Pasay Fire Volunteers",
        "Arrived on scene": "9:49:40 PM \u00b7 R. Alonzo, Tanker 1",
        "Alarm level": "2nd alarm",
        "Fire out confirmed": "10:11:02 PM",
        "Final confidence": "0.86 \u00b7 High",
    }


def test_a_unit_nobody_named_is_the_one_the_team_reported() -> None:
    facts = _facts()
    facts["records"]["first_arrived"]["unit"] = None
    assert _rows(_parts(facts)["timeline"])["Arrived on scene"].endswith("R. Alonzo, Tanker 1")
    # With two units it cannot be told which arrived first: the team says enough.
    facts["post_incident_reports"][0]["units"].append({"name": "Engine 2", "type": "Engine"})
    assert _rows(_parts(facts)["timeline"])["Arrived on scene"].endswith("Pasay Fire Volunteers")


def test_under_control_is_there_only_when_it_was_declared() -> None:
    assert "Under control" not in _rows(_parts(_facts())["timeline"])
    facts = _facts()
    facts["timestamps"]["under_control_at"] = "2026-11-28T14:05:00+00:00"
    assert _rows(_parts(facts)["timeline"])["Under control"] == "10:05:00 PM"


def test_part_two_is_what_the_captains_saw() -> None:
    assert _rows(_parts(_facts())["scene"]) == {
        "Fire type": "Structural \u2014 Residential",
        "Smoke colour": "Grey-white (wood, paper)",
        "Sound and visual signs": "Electrical arcing",
        "Agencies requested": "Fire, Medical",
        "Narrative": "Second floor well alight when we arrived.",
    }


def test_teams_that_saw_different_things_are_named() -> None:
    bfp = _report(organization="BFP Pasay", smoke_colours=["thick_black"], notes=None)
    scene = _parts(_facts(post_incident_reports=[_report(), bfp]))["scene"]
    rows = _rows(scene)
    assert rows["Smoke colour"] == (
        "Pasay Fire Volunteers: Grey-white (wood, paper); "
        "BFP Pasay: Thick black (petrochemicals suspected)"
    )
    # They agree on this one, so it is said once.
    assert rows["Sound and visual signs"] == "Electrical arcing"
    assert "Narrative \u00b7 Pasay Fire Volunteers" in rows
    assert scene["summary"] == (
        "Structural \u2014 Residential \u00b7 grey-white and thick black smoke"
    )


def test_a_false_alarm_leads_part_two() -> None:
    facts = _facts(
        post_incident_reports=[_report(false_alarm=True, false_alarm_note="Smoke from a grill")]
    )
    scene = _parts(facts)["scene"]
    assert (scene["rows"][0]["label"], scene["rows"][0]["text"]) == (
        "False alarm",
        "Smoke from a grill",
    )
    assert scene["summary"] == "False alarm"


def test_part_three_counts_residents_and_names_none() -> None:
    part = _parts(_facts())["evidence"]
    assert _rows(part) == {
        "Reports": "8 \u00b7 7 photos, 2 videos",
        "Reporters' badges": "1 green check, 1 green, 1 light green, 5 yellow",
        "Citizens asked nearby": "24 citizens \u00b7 9 answered, 6 saw it too",
        "Safety roll call": "12 safe, 0 need help, 1 not in the area",
        "Said the fire looked out": "3 citizens",
    }
    listed = part["groups"][0]["rows"]
    assert listed[0]["text"] == "9:38:51 PM \u00b7 green check \u00b7 photo"
    assert listed[5]["text"] == "9:43:02 PM \u00b7 green badge \u00b7 photo and video"
    # The names are not even read for it.
    assert "full_name" not in incident_records._REPORTS_SQL
    assert "case when l.actor_role::text in ('admin', 'sub_admin', 'response_team')" in (
        " ".join(incident_records._ENTRIES_SQL.split())
    )


def test_a_hundred_reports_are_listed_and_the_rest_counted() -> None:
    facts = _facts()
    facts["records"]["reports"] = [
        _resident(f"2026-11-28T13:{m:02d}:{s:02d}+00:00") for m in range(40, 43) for s in range(60)
    ]
    group = _parts(facts)["evidence"]["groups"][0]
    assert len(group["rows"]) == 100
    assert group["sub"] == "and 80 more reports"


def test_part_four_is_the_audit_log_with_who_did_each() -> None:
    rows = _parts(_facts())["command"]["rows"]
    assert (rows[0]["label"], rows[0]["text"]) == (
        "Acknowledged",
        "9:41:12 PM \u00b7 R. Alonzo, Pasay Fire Volunteers",
    )
    # After midnight, the day is said.
    assert rows[1]["text"] == (
        "Nov 29, 12:04:00 AM \u00b7 E. Navarro, BFP Pasay \u00b7 2nd alarm. Strong wind"
    )
    entry = {"at": None, "action": "incident.verify", "by": None, "organization": None}
    facts = _facts()
    facts["records"]["entries"] = [
        {**entry, "role": None, "detail": None},
        {**entry, "role": "general_user", "detail": None},
    ]
    assert [r["text"] for r in _parts(facts)["command"]["rows"]] == ["System", "A citizen"]


def test_part_five_is_who_came_with_what() -> None:
    part = _parts(_facts())["resources"]
    assert _rows(part) == {
        "On scene": "Pasay Fire Volunteers (2 units), BFP Pasay (2 units)",
        "Water used": "H-074 \u00b7 Taft Avenue hydrant, worked",
        "Backup that arrived": "BFP Pasay (2 units)",
        "Water requested": (
            "9:55:00 PM \u00b7 2,000 L, asked by Pasay Fire Volunteers, high urgency "
            "\u00b7 BFP Pasay: accepted"
        ),
        "Fire code": "FC-1 Arrived",
    }
    team = part["groups"][0]
    assert (team["title"], team["sub"]) == (
        "Pasay Fire Volunteers",
        "Reported by R. Alonzo, 10:24:00 PM",
    )
    assert _rows(team) == {
        "Time of the incident": "9:38 PM",
        "Time the fire was out": "10:11 PM",
        "Units": "Tanker 1 (Tanker)",
        "Driver": "M. Bautista",
        "Crew": "M. Bautista, J. Pineda",
        "Equipment taken": "Hose line",
    }


def test_the_water_is_the_readings_when_no_report_has_any() -> None:
    facts = _facts(post_incident_reports=[_report(water_used=[])])
    facts["records"]["water"] = [
        {"source_type": "cistern", "name": "C-2", "worked": False}
    ]
    part = _parts(facts)["resources"]
    assert _rows(part)["Water used"] == "C-2, did not work"
    assert part["summary"] == "1 cistern \u00b7 2 agencies on scene"


def test_the_last_team_to_say_has_whether_a_source_worked() -> None:
    """Of one source in two reports; one filed before v1.12.60 had percentages."""
    hydrant = {"source_type": "hydrant", "name": "H-074"}
    for reports, said in (
        ([{**hydrant, "worked": True}, {**hydrant, "worked": False}], "H-074, did not work"),
        ([{**hydrant, "worked": False}, {**hydrant, "worked": None}], "H-074, did not work"),
        ([{**hydrant, "before_pct": 80, "after_pct": 0}], "H-074, worked"),
        ([{**hydrant, "before_pct": None, "after_pct": 0}], "H-074, did not work"),
        ([hydrant], "H-074"),
    ):
        facts = _facts(post_incident_reports=[_report(water_used=[used]) for used in reports])
        assert _rows(_parts(facts)["resources"])["Water used"] == said


def test_an_incident_from_before_any_of_this_still_has_its_parts() -> None:
    """The facts of an older incident have no records, no scene and no unit."""
    from tests.test_phase11 import _structured

    parts = {p["key"]: p for p in build_parts(_structured(), "Its narrative.")}
    assert _rows(parts["scene"])["Smoke colour"] == "Not recorded"
    assert _rows(parts["timeline"])["First report"] == "4:00:00 PM"
    assert parts["narrative"]["text"] == "Its narrative."


# --------------------------------------------------------------------------- #
# What the records say, in words
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("action", "before", "after", "meta", "said"),
    [
        (
            "incident.fire_type",
            {"fire_type": "grass"},
            {"fire_type": "structural", "fire_subtype": "residential"},
            {},
            "Structural \u2014 Residential (was Grass)",
        ),
        ("incident.arrived", {}, {}, {"detected": "gps", "distance_m": 38.4},
         "by GPS, 38 m from the fire"),
        ("incident.self_dispatch", {}, {}, {"vehicle_name": "Tanker 1"}, "Tanker 1"),
        ("alarm.request", {}, {"requested_alarm_level": "second_alarm", "justification": "Wind"},
         {}, "2nd alarm. Wind"),
        ("alarm.raise", {}, {"alarm_level": "second_alarm"}, {}, "2nd alarm"),
        ("field_request.create", {}, {}, {"kind": "water", "amount": "2,000 L"}, "Water 2,000 L"),
        ("field_request.create", {}, {},
         {"kind": "backup", "backup_agency": "medical", "to_organization": "Pasay Medical"},
         "Backup from medical, of Pasay Medical"),
        ("field_request.answer", {}, {}, {"kind": "water", "after": "declined", "note": "Empty"},
         "Water: declined (Empty)"),
        ("water_reading.create", {}, {}, {"worked": False, "source_type": "hydrant"},
         "Hydrant, did not work"),
        # An entry from before v1.12.60.
        ("water_reading.create", {}, {}, {"level_pct": 20, "source_type": "cistern"},
         "Cistern, worked"),
        ("incident.resolve", {}, {"status": "fire_out"}, {}, None),
    ],
)
def test_an_audit_entry_says_what_it_adds(
    action: str, before: dict[str, Any], after: dict[str, Any], meta: dict[str, Any],
    said: str | None,
) -> None:
    assert incident_records._entry_detail(action, before, after, meta) == said


def test_every_action_about_a_fire_has_words() -> None:
    """An action added later without any would print as its own name."""
    import re

    root = Path(incident_records.__file__).parents[1]
    about = "|".join(incident_records._ABOUT_THE_FIRE)
    found = {
        action
        for path in root.rglob("*.py")
        for action in re.findall(rf'action="((?:{about})\.[a-z_.]+)"', path.read_text("utf-8"))
    }
    assert {"incident.verify", "field_request.create"} <= found
    assert not found - set(incident_records._ACTION)


@pytest.mark.parametrize(
    ("percent", "badge"),
    [(None, "yellow"), (49, "yellow"), (50, "light green"), (89, "light green"),
     (90, "green"), (99, "green"), (100, "green check")],
)
def test_a_badge_is_the_one_the_reporter_had(percent: int | None, badge: str) -> None:
    assert incident_records.badge_of(percent) == badge


# --------------------------------------------------------------------------- #
# Writing it, and closing the incident
# --------------------------------------------------------------------------- #
class _Tx:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_exc: object) -> None:
        return None


class _Db:
    """One incident as the database holds it."""

    def __init__(self, status: str = "post_incident_report", *, reports: int = 1) -> None:
        self.status = status
        self.reports = reports
        self.waiting = 0
        self.closed_by: Any = None
        self.stored: list[dict[str, Any]] = []
        self.audit: list[tuple[Any, ...]] = []
        self.last_by = uuid4()

    def acquire(self) -> _Db:
        return self

    async def __aenter__(self) -> _Db:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    def transaction(self) -> _Tx:
        return _Tx()

    async def fetchval(self, query: str, *_args: Any) -> Any:
        return self.status if "status::text" in query else self.last_by

    async def fetchrow(self, query: str, *args: Any) -> Any:
        if "with joined as" in query:
            waiting = [uuid4() for _ in range(self.waiting)]
            return {
                "expected": waiting,
                "waiting_ids": waiting,
                "filed": [uuid4() for _ in range(self.reports)],
                "waiting_names": ["BFP Pasay"] * self.waiting,
            }
        if "count(*) as reports" in query:
            return {"reports": self.reports, "last_at": _FILED, "last_by": self.last_by}
        if "insert into public.ai_summaries" in query:
            self.stored.append(
                {
                    "id": uuid4(), "area_id": args[0], "model": args[1], "summary_text": args[8],
                    "structured_report": args[9], "cost_usd": args[7],
                    "generated_at": datetime(2026, 11, 28, 14, 26, tzinfo=UTC),
                }
            )
            return self.stored[-1]
        if "from public.ai_summaries" in query:
            return self.stored[-1] if self.stored else None
        raise AssertionError(query)

    async def fetch(self, _query: str, *_args: Any) -> list[dict[str, Any]]:
        return [{"id": _AREA}] if self.status == "post_incident_report" else []

    async def execute(self, query: str, *args: Any) -> None:
        if "set status = 'closed'" in query:
            self.status, self.closed_by = "closed", args[1]
        elif "insert into public.audit_logs" in query:
            self.audit.append(args)


class _Ai:
    """DeepSeek, answering each time with the next of ``answers``."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers) or ["A narrative."]
        self.asked: list[str] = []

    async def summarize_incident(self, facts_text: str) -> SummaryResult:
        self.asked.append(facts_text)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        return SummaryResult(
            model="deepseek-flash", summary_text=answer, prompt_tokens=10, completion_tokens=5,
            cached_tokens=0, total_tokens=15, cost_usd=0.01, request_id="r1",
        )


@pytest.fixture(autouse=True)
def announced(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[UUID]]:
    """What was announced as closed; and nothing remembered between tests."""
    seen: list[UUID] = []

    async def _announce(_db: Any, area_id: UUID) -> None:
        seen.append(area_id)

    async def _gather(db: Any, _area: UUID) -> IncidentFacts:
        reports = [_report(organization=f"Team {n}") for n in range(getattr(db, "reports", 1))]
        return IncidentFacts(_facts(post_incident_reports=reports), f"{len(reports)} reports")

    monkeypatch.setattr(ciar, "_announce_closed", _announce)
    monkeypatch.setattr(ciar, "gather_incident_facts", _gather)
    for remembered in (ciar._running, ciar._failed, ai_summary._started):
        remembered.clear()
    yield seen
    for remembered in (ciar._running, ciar._failed, ai_summary._started):
        remembered.clear()


async def test_the_incident_closes_when_its_ciar_is_locked(announced: list[UUID]) -> None:
    db = _Db()
    row = await ciar.write_ciar(db, _Ai(), _AREA)  # type: ignore[arg-type]

    assert db.status == "closed"
    assert db.closed_by == db.last_by, "whoever sent the last report"
    assert announced == [_AREA]
    # Stored as it was locked: all six parts, beside the facts.
    kept = row["structured_report"]["ciar"]
    assert kept["version"] == 1
    assert [p["numeral"] for p in kept["parts"]] == ["I", "II", "III", "IV", "V", "VI"]
    assert kept["parts"][5]["text"] == "A narrative."


async def test_locking_it_is_the_server_s_own_act_in_the_audit_log() -> None:
    db = _Db()
    await ciar.write_ciar(db, _Ai(), _AREA)  # type: ignore[arg-type]
    (entry,) = db.audit
    assert entry[:4] == (None, None, None, "incident.ciar_locked"), "no actor: System"
    assert '"reference": "IR-2026-00142"' in entry[9]


async def test_a_report_that_comes_in_meanwhile_is_read_as_well() -> None:
    db = _Db(reports=1)

    def another_team_files() -> str:
        db.reports = 2
        return "Written without it."

    ai = _Ai(another_team_files, "Written with both.")
    row = await ciar.write_ciar(db, ai, _AREA)  # type: ignore[arg-type]
    assert ai.asked == ["1 reports", "2 reports"]
    assert row["summary_text"] == "Written with both."
    assert len(db.stored) == 1


async def test_one_that_already_covers_every_report_is_kept() -> None:
    db = _Db()
    first = await ciar.write_ciar(db, _Ai("The first."), _AREA)  # type: ignore[arg-type]
    again = await ciar.write_ciar(db, _Ai("The second."), _AREA)  # type: ignore[arg-type]
    assert again["id"] == first["id"] and again["summary_text"] == "The first."
    assert len(db.stored) == 1 and len(db.audit) == 1


async def test_it_does_not_close_an_incident_that_still_waits_for_a_team() -> None:
    db = _Db()
    db.waiting = 1
    await ciar.write_ciar(db, _Ai(), _AREA)  # type: ignore[arg-type]
    assert db.status == "post_incident_report"


async def test_a_failed_try_closes_nothing_and_says_so(
    monkeypatch: pytest.MonkeyPatch, announced: list[UUID]
) -> None:
    db = _Db()
    row = {"last_filed_at": _FILED, "generated_at": None, "pir_waiting": 0}
    monkeypatch.setattr(ciar, "database", db)
    monkeypatch.setattr(ciar, "get_settings", lambda: SimpleNamespace(deepseek_configured=True))

    monkeypatch.setattr(ciar, "DeepSeekClient", lambda: _Ai(ExternalServiceError("down")))
    await ciar.summarize_in_background(_AREA)
    assert (db.status, db.stored, announced) == ("post_incident_report", [], [])
    assert ciar.ciar_state(_AREA, row, configured=True) == ("failed", "ai_error")

    # The next try works: nobody had to ask for it.
    monkeypatch.setattr(ciar, "DeepSeekClient", _Ai)
    await ciar.summarize_in_background(_AREA)
    assert db.status == "closed" and announced == [_AREA]
    assert ciar.ciar_state(_AREA, row, configured=True) == ("writing", None)


async def test_only_one_is_written_at_a_time() -> None:
    db = _Db()
    ciar._running.add(_AREA)
    with pytest.raises(ConflictError):
        await ciar.write_ciar(db, _Ai(), _AREA)  # type: ignore[arg-type]
    await ciar.summarize_in_background(_AREA)
    assert db.stored == []


# --------------------------------------------------------------------------- #
# The worker
# --------------------------------------------------------------------------- #
@pytest.fixture
def worker(monkeypatch: pytest.MonkeyPatch) -> Any:
    state = SimpleNamespace(owed=[uuid4() for _ in range(5)], written=[], closed=[], key=True)

    async def _awaiting(_db: Any, *, limit: int) -> list[UUID]:
        return list(state.owed[:limit])

    async def _write(area_id: UUID) -> None:
        state.written.append(area_id)

    async def _close(_db: Any, area_id: UUID) -> bool:
        state.closed.append(area_id)
        return True

    monkeypatch.setattr(ciar_worker, "database", SimpleNamespace(is_connected=True))
    monkeypatch.setattr(ciar_worker, "awaiting_ciar", _awaiting)
    monkeypatch.setattr(ciar_worker, "summarize_in_background", _write)
    monkeypatch.setattr(ciar_worker, "close_without_ciar", _close)
    monkeypatch.setattr(
        ciar_worker, "get_settings", lambda: SimpleNamespace(deepseek_configured=state.key)
    )
    return state


async def test_the_worker_writes_a_few_owed_ones_at_a_time(worker: Any) -> None:
    await ciar_worker.ciar_tick()
    assert worker.written == worker.owed[:3]
    # Next time the others: those three were tried less than ten minutes ago.
    await ciar_worker.ciar_tick()
    assert worker.written == worker.owed
    await ciar_worker.ciar_tick()
    assert worker.written == worker.owed
    assert SUMMARY_RETRY_AFTER == 600.0


async def test_with_no_ai_key_the_worker_closes_what_only_waited_for_a_ciar(worker: Any) -> None:
    worker.key = False
    await ciar_worker.ciar_tick()
    assert worker.closed == worker.owed and worker.written == []


async def test_closing_without_a_ciar_is_on_record(announced: list[UUID]) -> None:
    db = _Db()
    assert await ciar.close_without_ciar(db, _AREA) is True  # type: ignore[arg-type]
    assert (db.status, db.closed_by, announced) == ("closed", db.last_by, [_AREA])
    assert db.audit[0][:4] == (None, None, None, "incident.close")
    waiting = _Db()
    waiting.waiting = 1
    assert await ciar.close_without_ciar(waiting, _AREA) is False  # type: ignore[arg-type]
    assert waiting.status == "post_incident_report"


# --------------------------------------------------------------------------- #
# Reading it
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("row", "configured", "expected"),
    [
        ({"last_filed_at": None, "generated_at": None, "pir_waiting": 0}, True,
         ("waiting", None)),
        ({"last_filed_at": _FILED, "generated_at": None, "pir_waiting": 1}, True,
         ("waiting", None)),
        ({"last_filed_at": _FILED, "generated_at": None, "pir_waiting": 0}, True,
         ("writing", None)),
        ({"last_filed_at": _FILED, "generated_at": None, "pir_waiting": 0}, False,
         ("failed", "no_ai_key")),
        ({"last_filed_at": _FILED, "generated_at": _FILED, "pir_waiting": 0}, False,
         ("ready", None)),
    ],
)
def test_where_a_ciar_stands(
    row: dict[str, Any], configured: bool, expected: tuple[str, str | None]
) -> None:
    assert ciar.ciar_state(_AREA, row, configured=configured) == expected


def _user(role: str = "admin", org: UUID | None = None) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role=role, agency_type=None if role == "admin" else "fire_volunteer",
        primary_org_id=org or uuid4(), org_agency_type="fire_volunteer", full_name="E. Navarro",
    )


def _ciar(state: str = "ready", **over: Any) -> dict[str, Any]:
    ready = state == "ready"
    return {
        "area_id": _AREA, "reference": "IR-2026-00142", "designation": "Near F. Victor Street",
        "place_line": None, "status": "closed" if ready else "post_incident_report",
        "fire_type": "structural", "fire_subtype": "residential", "state": state, "reason": None,
        "waiting_on": [], "fire_out_at": _FILED, "reports_filed": 1, "report_sent_at": _FILED,
        "report_sent_by": "R. Alonzo", "lead_organization": "Pasay Fire Volunteers",
        "locked_at": _FILED if ready else None, "model": "deepseek-flash" if ready else None,
        "parts": build_parts(_facts(), "A narrative.") if ready else [], **over,
    }


@pytest.fixture
def route(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """The routes with the incident, its corrections and the writer stood in for."""
    state = SimpleNamespace(ciar=_ciar(), started=[], corrections=[], refused=None)

    async def _allowed(*_a: Any) -> str:
        if state.refused is not None:
            raise state.refused
        return "closed"

    async def _read(_db: Any, _area: UUID) -> dict[str, Any]:
        return dict(state.ciar)

    async def _corrections(_db: Any, _area: UUID) -> list[Any]:
        return state.corrections

    async def _document(_db: Any, _area: UUID) -> dict[str, Any]:
        return {"facts": _facts(), "parts": build_parts(_facts(), None)}

    async def _start(area_id: UUID) -> None:
        state.started.append(area_id)

    monkeypatch.setattr(ciar_routes, "assert_incident_visible", _allowed)
    monkeypatch.setattr(ciar_routes, "assert_responded", _allowed)
    monkeypatch.setattr(ciar_routes, "read_ciar", _read)
    monkeypatch.setattr(ciar_routes, "list_corrections", _corrections)
    monkeypatch.setattr(ciar_routes, "document", _document)
    monkeypatch.setattr(ciar_routes, "summarize_in_background", _start)
    with TestClient(app) as client:
        state.client = client
        app.dependency_overrides[get_database] = lambda: None
        state.sign_in = lambda user: app.dependency_overrides.__setitem__(
            get_current_user, lambda: user
        )
        yield state
    app.dependency_overrides.clear()


def test_an_admin_reads_it_and_what_can_be_corrected(route: Any) -> None:
    route.sign_in(_user())
    body = route.client.get(f"/incidents/{_AREA}/ciar").json()
    assert (body["state"], body["reference"]) == ("ready", "IR-2026-00142")
    assert len(body["parts"]) == 6
    assert body["can_correct"] is True
    fields = {f["field"]: f for f in body["correctable"]}
    assert fields["fire_type"] == {
        "field": "fire_type", "label": "Fire type", "value": "Structural \u2014 Residential",
    }
    assert fields["report1.driver"]["value"] == "M. Bautista"
    assert fields["narrative"]["value"] is None
    assert route.started == []


@pytest.mark.parametrize("role", ["sub_admin", "response_team"])
def test_a_coordinator_and_a_responder_read_it_and_correct_nothing(
    route: Any, role: str
) -> None:
    route.sign_in(_user(role))
    body = route.client.get(f"/incidents/{_AREA}/ciar").json()
    assert len(body["parts"]) == 6
    assert body["can_correct"] is False and body["correctable"] == []


def test_opening_one_that_failed_tries_again_once_in_ten_minutes(route: Any) -> None:
    route.sign_in(_user())
    route.ciar = _ciar("failed", reason="ai_error")
    first = route.client.get(f"/incidents/{_AREA}/ciar").json()
    assert (first["state"], first["reason"]) == ("writing", None)
    second = route.client.get(f"/incidents/{_AREA}/ciar").json()
    assert (second["state"], second["reason"]) == ("failed", "ai_error")
    assert route.started == [_AREA]
    # An Admin may correct the report before there is a CIAR.
    assert second["parts"] == [] and second["correctable"]


def test_nothing_is_started_without_an_ai_key_or_before_the_reports(route: Any) -> None:
    route.sign_in(_user())
    for ciar_now in (_ciar("failed", reason="no_ai_key"), _ciar("waiting", waiting_on=["BFP"])):
        route.ciar = ciar_now
        assert route.client.get(f"/incidents/{_AREA}/ciar").status_code == 200
    assert route.started == []


# --------------------------------------------------------------------------- #
# Corrections
# --------------------------------------------------------------------------- #
class _AuditDb(_Db):
    """The audit log, which is where corrections are kept."""

    async def fetch(self, query: str, *_args: Any) -> list[dict[str, Any]]:
        assert "from public.audit_logs l" in query
        return [
            {
                "id": uuid4(), "created_at": _FILED, "by_role": a[1], "metadata": a[9],
                "by_name": "E. Navarro", "organization": "Pasay Fire Volunteers",
            }
            for a in self.audit
            if a[3] == "incident.correction"
        ]


@pytest.fixture
def desk(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    db = _AuditDb("closed")
    state = SimpleNamespace(db=db, reports=1)

    async def _allowed(*_a: Any) -> str:
        return "closed"

    async def _document(_db: Any, _area: UUID) -> dict[str, Any]:
        facts = _facts(post_incident_reports=[_report()] * state.reports)
        return {"facts": facts, "parts": build_parts(facts, "A narrative.")}

    monkeypatch.setattr(ciar_routes, "assert_incident_visible", _allowed)
    monkeypatch.setattr(ciar_routes, "assert_responded", _allowed)
    monkeypatch.setattr(corrections, "document", _document)
    with TestClient(app) as client:
        app.dependency_overrides[get_database] = lambda: db

        def send(user: AuthenticatedUser, **body: Any) -> Any:
            app.dependency_overrides[get_current_user] = lambda: user
            sent = {"field": "fire_type", "value": "Structural \u2014 Commercial",
                    "reason": "The ground floor is a shop.", **body}
            return client.post(f"/incidents/{_AREA}/corrections", json=sent)

        state.send = send
        yield state
    app.dependency_overrides.clear()


def test_a_correction_goes_on_record_beside_the_ciar(desk: Any) -> None:
    admin = _user()
    response = desk.send(admin)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["label"], body["was"], body["now"]) == (
        "Fire type", "Structural \u2014 Residential", "Structural \u2014 Commercial",
    )
    assert (body["by_name"], body["reason"]) == ("E. Navarro", "The ground floor is a shop.")
    (entry,) = desk.db.audit
    assert entry[0] == admin.id and entry[3] == "incident.correction"
    assert desk.db.stored == [], "the CIAR is not touched"


def test_what_it_corrects_is_never_taken_from_the_caller(desk: Any) -> None:
    body = desk.send(_user(), was="Grass", label="Something else").json()
    assert (body["label"], body["was"]) == ("Fire type", "Structural \u2014 Residential")


@pytest.mark.parametrize("role", ["sub_admin", "response_team"])
def test_only_an_admin_puts_one_on_record(desk: Any, role: str) -> None:
    assert desk.send(_user(role)).status_code == 403
    assert desk.db.audit == []


@pytest.mark.parametrize(
    ("sent", "error"),
    [
        # What the server measured is not a matter of opinion.
        ({"field": "confidence"}, "unknown_field"),
        ({"value": "structural \u2014  residential"}, "same_value"),
    ],
)
def test_a_correction_that_corrects_nothing_is_refused(
    desk: Any, sent: dict[str, Any], error: str
) -> None:
    response = desk.send(_user(), **sent)
    assert (response.status_code, response.json()["error"]) == (400, error)
    assert desk.db.audit == []


def test_a_correction_can_itself_be_corrected(desk: Any) -> None:
    assert desk.send(_user()).status_code == 201
    # The same again says nothing new.
    assert desk.send(_user()).json()["error"] == "same_value"
    # Back to what the CIAR says is new: the correction was wrong.
    back = desk.send(_user(), value="Structural \u2014 Residential", reason="It was a home.")
    assert back.status_code == 201
    assert len(desk.db.audit) == 2


def test_there_is_nothing_to_correct_before_a_report(desk: Any) -> None:
    desk.reports = 0
    assert desk.send(_user()).json()["error"] == "no_report"


@pytest.mark.parametrize("field", ["value", "reason"])
def test_a_correction_needs_a_value_and_a_reason(desk: Any, field: str) -> None:
    assert desk.send(_user(), **{field: "   "}).status_code == 422


def test_what_people_reported_can_be_corrected_and_what_was_measured_cannot() -> None:
    two = _facts(post_incident_reports=[_report(), _report(organization="BFP Pasay")])
    fields = {f["field"]: f["label"] for f in correctable(build_parts(two, "N."))}
    assert {"first_acknowledge", "arrived", "fire_out", "fire_type", "water_used"} <= set(fields)
    # Each team's own answers, by its name when there are several.
    assert fields["report2.driver"] == "Driver \u00b7 BFP Pasay"
    assert not {"Date", "Peak report volume", "Final confidence", "Alarm level"} & set(
        fields.values()
    )
    # Not the residents' reports, nor the audit log.
    assert not any(label.startswith("Report ") for label in fields.values())


# --------------------------------------------------------------------------- #
# The PDF
# --------------------------------------------------------------------------- #
def test_the_pdf_is_the_locked_ciar_with_its_corrections() -> None:
    from app.schemas.ciar import CiarCorrection

    correction = CiarCorrection(
        id=uuid4(), at=_FILED, by_name="E. Navarro", by_role="admin",
        organization="Pasay Fire Volunteers", field="fire_type", label="Fire type",
        was="Structural \u2014 Residential", now="Structural \u2014 Commercial",
        reason="The ground floor is a shop.",
    )
    text = _pdf_text(
        build_fire_out_pdf(
            _facts(), None, summary_model="deepseek-flash", compress=False,
            parts=build_parts(_facts(), "A narrative."), locked_at=_FILED,
            corrections=[correction],
        )
    )
    for numeral in ("I", "II", "III", "IV", "V", "VI"):
        assert f"PART {numeral}" in text
    assert "IR-2026-00142" in text and "Area 3.2" not in text
    assert "Locked 28 Nov 2026, 10:24 PM, read only" in text
    assert "The CIAR below is unchanged." in text and "The ground floor is a shop." in text
    assert "Taft Avenue hydrant, worked" in text


def test_the_pdf_says_when_there_is_no_ciar_yet() -> None:
    text = _pdf_text(build_fire_out_pdf(_facts(), None, compress=False))
    assert "Not locked yet" in text and "Not written yet." in text
    assert "Fire out - report pending" in text
