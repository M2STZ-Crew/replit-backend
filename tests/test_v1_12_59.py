"""v1.12.59: SOS is free again after "no fire found", crews are not asked about
their own fire, and RepLiT says "citizen".

Found on 25 Dec 2026, trying app 2.0.2 with the practice accounts. A unit closed
a report on scene as no fire ('declined', v1.12.56); the citizen's app did not
know that ending, showed "Waiting to be accepted" at 60 % and led SOS back to it
for twelve hours. The crew parked at the fire was asked "Is there a fire near
you?" ten times.
"""

from __future__ import annotations

import ast
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.api.routes import areas, reports
from app.schemas.auth import AuthenticatedUser
from app.services import audit
from app.services.incident import ALLOWED_TRANSITIONS, status_for_citizen_app
from app.workers import neighborhood

ROOT = Path(__file__).resolve().parents[1]
AREA = UUID("22222222-2222-4222-8222-222222222222")
WHEN = datetime(2026, 12, 25, 5, 20, 53, tzinfo=UTC)

# The endings the report screen of app 2.0.2 and older knows (its list of
# phases, lib/screens/report_status_screen.dart): anything else is "Confirming".
KNOWN_TO_EVERY_APP = {
    "reported", "verified", "en_route", "arrived", "fire_out",
    "post_incident_report", "closed", "rejected", "merged",
}


class _Db:
    """A database with one incident, on which one report was filed."""

    def __init__(self, status: str, *, declined_at: datetime | None = None) -> None:
        self.area = {
            "id": AREA, "designation": "Near P. Zamora St.", "status": status,
            "centroid_lat": 14.5411, "centroid_lng": 121.0012, "report_count": 1,
            "confidence_score": 20.0, "confidence_band": "low", "alarm_level": None,
            "reported_at": WHEN, "updated_at": WHEN, "n_score": 0.0, "s_score": 0.0,
            "v_score": 0.0, "parent_area_id": None, "version": 1,
            "declined_at": declined_at,
        }
        self.report = {
            "id": uuid4(), "device_lat": 14.5411, "device_lng": 121.0012,
            "has_exif": True, "gps_discrepancy_m": None, "gps_discrepancy_flag": False,
            "compass_bearing": None, "selected_agencies": ["fire_volunteer"],
            "user_verified_percent": 100, "photo_url": None, "video_url": None,
            "created_at": WHEN, "area_id": AREA, "area_designation": "Near P. Zamora St.",
            "area_status": status, "area_declined_at": declined_at,
            "area_confidence_band": "low",
        }
        self.queries: list[str] = []

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
        self.queries.append(query)
        return self.area

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        self.queries.append(query)
        return [self.report]


def _user(role: str = "general_user") -> AuthenticatedUser:
    return AuthenticatedUser(id=uuid4(), role=role, phone_verified=True)


# --------------------------------------------------------------------------- #
# "No fire found" ends the report on every phone
# --------------------------------------------------------------------------- #
async def test_a_citizen_is_told_an_ending_their_app_knows() -> None:
    db = _Db("declined", declined_at=WHEN)
    area = await areas.get_area(AREA, _user(), db)  # type: ignore[arg-type]
    assert area.status == "rejected"
    # Which of the two endings it was, for an app that knows both.
    assert area.declined_at == WHEN
    assert "a.declined_at" in db.queries[0]


async def test_a_rejected_report_is_not_called_declined() -> None:
    db = _Db("rejected")
    area = await areas.get_area(AREA, _user(), db)  # type: ignore[arg-type]
    assert (area.status, area.declined_at) == ("rejected", None)


@pytest.mark.parametrize("role", ["response_team", "sub_admin", "admin"])
async def test_staff_are_told_the_status_as_it_is(role: str) -> None:
    db = _Db("declined", declined_at=WHEN)
    area = await areas.get_area(AREA, _user(role), db)  # type: ignore[arg-type]
    assert area.status == "declined"


async def test_your_reports_says_the_same() -> None:
    db = _Db("declined", declined_at=WHEN)
    mine = await reports.list_my_reports(_user(), db, None)  # type: ignore[arg-type]
    assert (mine[0].area_status, mine[0].area_declined_at) == ("rejected", WHEN)
    assert "a.declined_at as area_declined_at" in db.queries[0]


def test_every_status_reaches_a_citizen_as_one_every_app_knows() -> None:
    told = {status_for_citizen_app(status) for status in ALLOWED_TRANSITIONS}
    assert told <= KNOWN_TO_EVERY_APP
    # Only the ending the older apps lack is told differently.
    assert {s for s in ALLOWED_TRANSITIONS if status_for_citizen_app(s) != s} == {"declined"}
    assert status_for_citizen_app(None) is None


# --------------------------------------------------------------------------- #
# The neighbours' question is for neighbours
# --------------------------------------------------------------------------- #
async def test_the_teams_at_a_fire_are_not_asked_about_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def not_held(*args: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr(neighborhood.report_strikes, "held_for_verification", not_held)
    asked: list[tuple[str, tuple[Any, ...]]] = []

    class _Asked:
        async def fetch(self, query: str, *args: Any) -> list[Any]:
            asked.append((query, args))
            return []

    await neighborhood.notify_area_neighbors(
        _Asked(), object(), AREA, 14.5411, 121.0012  # type: ignore[arg-type]
    )
    query, args = asked[0]
    assert f"and not {neighborhood._at_work_on_it_sql('$1', 'u')}" in query
    assert args[0] == AREA


def test_who_counts_as_at_work_on_a_fire() -> None:
    rule = re.sub(r"\s+", " ", neighborhood._at_work_on_it_sql("$1", "u")).strip()
    # Whoever was sent or went, unless they were taken off it again.
    assert "d.area_id = $1 and d.responder_id = u.id and d.status <> 'withdrawn'" in rule
    # The staff of a team that has a unit there, or that acknowledged it. Never
    # a citizen, whatever organisation their account may carry.
    staff = rule.split("or (u.role::text <> 'general_user' and exists (")[1]
    assert "d.organization_id = u.primary_org_id and d.status <> 'withdrawn'" in staff
    assert "x.area_id = $1 and x.organization_id = u.primary_org_id" in staff


# --------------------------------------------------------------------------- #
# "Citizen", wherever a person reads it (25 Dec 2026)
# --------------------------------------------------------------------------- #
_RESIDENT = re.compile(r"(?i)\bresident(s|e|eng)?\b")


def _texts(path: Path) -> list[tuple[int, str]]:
    """The strings of a module, without its docstrings and comments."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs
    ]


def test_every_log_entry_has_words_in_the_console() -> None:
    """The Audit log shows the server's own name for an action it has no words
    for: "Map layer: Delete", as ID reviews and map changes did until now."""
    words = (ROOT / "admin-web/src/lib/audit.js").read_text(encoding="utf-8")
    actions = {rule.action for rule in audit._RULES} | {
        keyword.value.value
        for path in (ROOT / "app").rglob("*.py")
        for call in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(call, ast.Call)
        for keyword in call.keywords
        if keyword.arg == "action"
        and isinstance(keyword.value, ast.Constant)
        and "." in str(keyword.value.value)
    }
    assert {"incident.verify", "kyc.approve", "map_layer.delete", "alarm.raise"} <= actions
    assert sorted(a for a in actions if f"get '{a}'()" not in words) == []


def test_the_server_says_citizen() -> None:
    old = [
        f"{path.relative_to(ROOT).as_posix()}:{line}: {text[:80]}"
        for path in sorted((ROOT / "app").rglob("*.py"))
        for line, text in _texts(path)
        if _RESIDENT.search(text)
    ]
    assert old == []
