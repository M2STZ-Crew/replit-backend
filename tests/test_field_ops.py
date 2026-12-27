"""Declined on scene, each unit's arrival, Runs and on-scene requests (v1.12.56).

Figma Stage 3 (17 Dec 2026): a unit at the scene may find no fire and close the
incident as Declined with a short decline report (RES-15 to 17); every unit's
own arrival is kept for its Runs (RES-12); on scene, units and Coordinators ask
their own Admin for water, equipment or backup (RES-18, COO-20) and record
whether the water source they used worked (RES-11; percentages before v1.12.60).
"""

from __future__ import annotations

import io
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from PIL import Image
from pydantic import ValidationError

from app.api.routes import field_requests, incidents
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.schemas.auth import AuthenticatedUser
from app.schemas.field_request import (
    FieldRequestAnswer,
    FieldRequestCreate,
    WaterReadingCreate,
)
from app.services import citizen_copy, staff_copy
from app.services.incident import (
    ALLOWED_TRANSITIONS,
    OFF_FEED_STATUSES,
    TERMINAL_STATUSES,
    UNVERSIONABLE_STATUSES,
    assert_transition,
)

ROOT = Path(__file__).resolve().parents[1]
STATUS_MIGRATION = ROOT / "supabase/migrations/20261217090000_declined_status.sql"
FIELD_MIGRATION = ROOT / "supabase/migrations/20261217090100_field_ops.sql"
AREA = UUID("33333333-3333-4333-8333-333333333333")
ORG = UUID("44444444-4444-4444-8444-444444444444")


def _responder(agency: str = "fire_volunteer", org: UUID | None = ORG) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role="response_team", agency_type=agency, primary_org_id=org,
        full_name="Juan dela Cruz",
    )


def _coordinator(agency: str = "fire_volunteer") -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role="sub_admin", agency_type=agency, primary_org_id=ORG
    )


def _admin(org: UUID = ORG, *, practice: bool = False) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role="admin", primary_org_id=org, org_name="Pasay Fire Volunteers",
        org_agency_type="fire_volunteer", org_is_active=True, is_practice=practice,
    )


async def _nothing(*args: Any, **kwargs: Any) -> None:
    return None


class _Db:
    """Answers by what each statement reads, and records every statement."""

    def __init__(
        self,
        *,
        status: str = "en_route",
        fire_type: str | None = None,
        updated: int = 1,
        completed: int = 2,
        exists: bool = False,
        rows: list[dict[str, Any] | None] | None = None,
        lists: list[list[dict[str, Any]]] | None = None,
        new_id: UUID | None = None,
    ) -> None:
        self.status = status
        self.fire_type = fire_type
        self.updated = updated
        self.completed = completed
        self.exists = exists
        self.rows = list(rows or [])
        self.lists = list(lists or [])
        self.new_id = new_id or uuid4()
        self.statements: list[tuple[str, tuple[Any, ...]]] = []

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[_Db]:
        yield self

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        yield

    def _note(self, query: str, args: tuple[Any, ...]) -> str:
        q = " ".join(query.split())
        self.statements.append((q, args))
        return q

    async def fetchval(self, query: str, *args: Any) -> Any:
        q = self._note(query, args)
        if "for update" in q:
            return self.status
        if "->> 'fire_type'" in q:
            return self.fire_type
        if q.startswith("insert"):
            return self.new_id
        if "exists" in q:
            return self.exists
        return None

    async def fetchrow(self, query: str, *args: Any) -> Any:
        self._note(query, args)
        return self.rows.pop(0) if self.rows else None

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        q = self._note(query, args)
        if q.startswith("update public.dispatch_logs"):
            return [{"id": uuid4()} for _ in range(self.completed)]
        return self.lists.pop(0) if self.lists else []

    async def execute(self, query: str, *args: Any) -> str:
        self._note(query, args)
        return f"UPDATE {self.updated}"

    def ran(self, fragment: str) -> list[tuple[str, tuple[Any, ...]]]:
        return [(q, a) for q, a in self.statements if fragment in q]


# --------------------------------------------------------------------------- #
# The status rules and the migrations
# --------------------------------------------------------------------------- #
def test_declined_is_an_ending_reached_only_from_the_road_or_the_scene() -> None:
    assert "declined" in TERMINAL_STATUSES
    assert "declined" in OFF_FEED_STATUSES
    # A second fire at the same place starts a fresh chain, not "Area 1.2".
    assert "declined" in UNVERSIONABLE_STATUSES
    assert ALLOWED_TRANSITIONS["declined"] == set()
    assert_transition("en_route", "declined")
    assert_transition("arrived", "declined")
    for before in ("reported", "verified", "fire_out", "post_incident_report", "closed"):
        with pytest.raises(ConflictError):
            assert_transition(before, "declined")


def test_the_migrations_add_the_status_tables_and_columns() -> None:
    status_sql = STATUS_MIGRATION.read_text(encoding="utf-8")
    assert "add value if not exists 'declined'" in status_sql
    sql = FIELD_MIGRATION.read_text(encoding="utf-8")
    for table in ("decline_reports", "field_requests", "water_readings"):
        assert f"create table if not exists public.{table}" in sql
        # Only the server reads and writes them.
        assert f"alter table public.{table} enable row level security" in sql
    assert "add column if not exists declined_at" in sql
    assert "add column if not exists arrived_at" in sql
    index = sql.split("create index areas_active_idx")[-1].split(";")[0]
    assert "'declined'" in index


# --------------------------------------------------------------------------- #
# Decline on scene (RES-15 to 17)
# --------------------------------------------------------------------------- #
@pytest.fixture
def declining(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: dict[str, Any] = {"audits": [], "strikes": [], "events": []}

    async def load_status(db: Any, incident_id: UUID, user: Any = None) -> str:
        return str(db.status)

    async def active_dispatch(db: Any, incident_id: UUID, responder_id: UUID) -> UUID | None:
        return seen.get("dispatch", uuid4())

    async def audit(*args: Any, **kwargs: Any) -> None:
        seen["audits"].append(kwargs)

    async def strike(*args: Any, **kwargs: Any) -> None:
        seen["strikes"].append(kwargs)

    async def finish(db: Any, incident_id: UUID, event: str, **kwargs: Any) -> str:
        seen["events"].append(event)
        return "detail"

    monkeypatch.setattr(incidents, "_load_status", load_status)
    monkeypatch.setattr(incidents, "_assert_visible", _nothing)
    monkeypatch.setattr(incidents, "_active_dispatch_id", active_dispatch)
    monkeypatch.setattr(incidents, "_audit_transition", audit)
    monkeypatch.setattr(incidents, "_strike_first_report", strike)
    monkeypatch.setattr(incidents, "finish_incident_change", finish)
    return seen


class _Storage:
    def __init__(self) -> None:
        self.uploads: list[dict[str, Any]] = []

    async def upload(self, **kwargs: Any) -> None:
        self.uploads.append(kwargs)


async def _decline(db: _Db, user: AuthenticatedUser, **kwargs: Any) -> Any:
    params: dict[str, Any] = {"category": "other", "narrative": "Smoke from a grill", "photo": None}
    params.update(kwargs)
    return await incidents.decline_incident(
        incident_id=AREA, request=None, user=user, db=db,  # type: ignore[arg-type]
        storage=kwargs.pop("storage", _Storage()),  # type: ignore[arg-type]
        category=params["category"], narrative=params["narrative"], photo=params["photo"],
    )


async def test_a_unit_on_the_way_closes_it_as_declined(declining: dict[str, Any]) -> None:
    db = _Db(status="en_route", completed=2)
    user = _responder()
    detail = await _decline(db, user, narrative="  Smoke   from a grill  ")
    assert detail == "detail"
    assert db.ran("set status = 'declined'")
    (_, args), = db.ran("insert into public.decline_reports")
    assert args == (AREA, user.id, ORG, "other", "Smoke from a grill", None)
    # Every unit stands down and stops sharing; the decliner was at the scene.
    assert db.ran("set status = 'completed'")
    assert db.ran("set arrived_at = now()")
    (audit,) = declining["audits"]
    assert audit["action"] == "incident.decline"
    assert audit["before"] == "en_route" and audit["after"] == "declined"
    assert audit["metadata"]["narrative"] == "Smoke from a grill"
    assert audit["metadata"]["responders_completed"] == 2
    assert declining["events"] == ["incident_declined"]
    assert declining["strikes"] == []


async def test_a_prank_gives_the_first_report_a_strike(declining: dict[str, Any]) -> None:
    db = _Db(status="arrived")
    await _decline(db, _responder(), category="prank", narrative="Nobody was burning anything")
    (strike,) = declining["strikes"]
    assert strike == {
        "reason": "Nobody was burning anything", "serious": False, "source": "decline",
    }


async def test_a_photo_is_kept_with_the_report(declining: dict[str, Any]) -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "white").save(buffer, format="PNG")

    class _Upload:
        filename = "scene.png"
        content_type = "image/png"

        async def read(self) -> bytes:
            return buffer.getvalue()

    db = _Db(status="arrived")
    storage = _Storage()
    user = _responder()
    await incidents.decline_incident(
        incident_id=AREA, request=None, user=user, db=db,  # type: ignore[arg-type]
        storage=storage,  # type: ignore[arg-type]
        category="wrong_address", narrative="Nothing at this address", photo=_Upload(),  # type: ignore[arg-type]
    )
    (upload,) = storage.uploads
    assert upload["bucket"] == "incident-photos"
    assert upload["path"] == f"{user.id}/decline-{AREA}.png"
    (_, args), = db.ran("insert into public.decline_reports")
    assert args[-1] == upload["path"]


async def test_a_few_words_are_needed(declining: dict[str, Any]) -> None:
    db = _Db()
    with pytest.raises(BadRequestError):
        await _decline(db, _responder(), narrative=" ok ")
    assert db.statements == []


async def test_only_a_fire_team_going_may_decline(declining: dict[str, Any]) -> None:
    with pytest.raises(ForbiddenError):
        await _decline(_Db(), _responder(agency="police"))
    declining["dispatch"] = None
    with pytest.raises(ConflictError) as raised:
        await _decline(_Db(), _responder())
    assert raised.value.error_code == "not_going"


async def test_not_before_the_road_nor_once_a_fire_type_is_set(
    declining: dict[str, Any],
) -> None:
    with pytest.raises(ConflictError):
        await _decline(_Db(status="verified"), _responder())
    db = _Db(status="arrived", fire_type="structural")
    with pytest.raises(ConflictError) as raised:
        await _decline(db, _responder())
    assert raised.value.error_code == "fire_confirmed"
    assert not db.ran("set status = 'declined'")


# --------------------------------------------------------------------------- #
# Each unit's own arrival, and Runs (RES-12)
# --------------------------------------------------------------------------- #
async def test_a_later_unit_records_its_own_arrival(monkeypatch: pytest.MonkeyPatch) -> None:
    async def on_scene(*args: Any, **kwargs: Any) -> str:
        return "arrived"

    async def detail(*args: Any) -> str:
        return "detail"

    monkeypatch.setattr(incidents, "_load_status", on_scene)
    monkeypatch.setattr(incidents, "_assert_visible", _nothing)
    monkeypatch.setattr(incidents, "_assert_responder_or_coordinator", _nothing)
    monkeypatch.setattr(incidents, "build_incident_detail", detail)
    db = _Db(updated=1)
    user = _responder()
    result = await incidents.mark_arrived(
        incident_id=AREA, request=None, user=user, db=db  # type: ignore[arg-type]
    )
    assert result == "detail"
    (_, args), = db.ran("set arrived_at = now()")
    assert args == (AREA, user.id)
    assert not db.ran("set status = 'arrived'")
    # Without a dispatch of its own (or once recorded) it is the 409 it was.
    with pytest.raises(ConflictError):
        await incidents.mark_arrived(
            incident_id=AREA, request=None, user=user, db=_Db(updated=0)  # type: ignore[arg-type]
        )


def test_this_month_starts_at_midnight_in_manila() -> None:
    assert incidents._month_start(datetime(2026, 12, 1, 15, 30, tzinfo=UTC)) == datetime(
        2026, 11, 30, 16, 0, tzinfo=UTC
    )
    assert incidents._month_start(datetime(2026, 11, 30, 15, 59, tzinfo=UTC)) == datetime(
        2026, 10, 31, 16, 0, tzinfo=UTC
    )


async def test_runs_lists_the_callers_runs_with_the_months_counts() -> None:
    now = datetime(2026, 12, 17, 13, 49, tzinfo=UTC)
    run = {
        "dispatch_id": uuid4(), "area_id": AREA, "designation": "Near F. Victor Street",
        "place_line": "F. Victor Street, Pasay", "status": "fire_out", "is_practice": False,
        "fire_type": "structural", "fire_subtype": "residential",
        "dispatch_status": "completed", "dispatched_at": now, "arrived_at": now,
        "ended_at": now,
    }
    db = _Db(
        lists=[[run]],
        rows=[{"this_month": 12, "arrived": 11, "stood_down": 1}],
    )
    user = _responder()
    result = await incidents.my_runs(user=user, db=db, limit=100)  # type: ignore[arg-type]
    assert (result.this_month, result.arrived, result.stood_down) == (12, 11, 1)
    assert [r.designation for r in result.runs] == ["Near F. Victor Street"]
    (query, args), = db.ran("order by dispatched_at desc")
    assert args == (user.id, 100)
    assert "where d.responder_id = $1" in query


# --------------------------------------------------------------------------- #
# On-scene requests (RES-18, COO-20)
# --------------------------------------------------------------------------- #
def test_each_request_carries_its_own_field() -> None:
    water = FieldRequestCreate(kind="water", amount=" 2,000  litres ", equipment="hose")
    assert (water.amount, water.equipment, water.backup_agency) == ("2,000 litres", None, None)
    gear = FieldRequestCreate(kind="equipment", equipment="Two more  SCBA sets", urgency="high")
    assert gear.equipment == "Two more SCBA sets" and gear.urgency == "high"
    backup = FieldRequestCreate(kind="backup", backup_agency="medical", amount="x")
    assert (backup.backup_agency, backup.amount) == ("medical", None)
    for missing in ({"kind": "water"}, {"kind": "equipment", "equipment": "  "},
                    {"kind": "backup"}):
        with pytest.raises(ValidationError):
            FieldRequestCreate(**missing)


def test_water_used_says_whether_the_source_worked() -> None:
    source = {"source_type": "hydrant", "source_id": uuid4()}
    assert WaterReadingCreate(**source, worked=False).worked is False
    # App 2.0.3 says how much was left: any water at all, and it worked.
    assert WaterReadingCreate(**source, level_pct=35).worked is True
    assert WaterReadingCreate(**source, level_pct=0).worked is False
    for bad in ({}, {"level_pct": -5}, {"level_pct": 105}, {"level_pct": "full"},
                {"worked": None}):
        with pytest.raises(ValidationError):
            WaterReadingCreate(**source, **bad)


def _item(status: str = "sent", *, org: UUID = ORG, practice: bool = False) -> dict[str, Any]:
    return {
        "id": uuid4(), "area_id": AREA, "area_designation": "Near F. Victor Street",
        "place_line": None, "area_status": "arrived", "fire_type": "structural",
        "fire_subtype": "residential", "is_practice": practice, "kind": "water",
        "amount": "2,000 litres", "equipment": None, "backup_agency": None,
        "urgency": "high", "status": status, "requested_by": uuid4(),
        "requested_by_name": "Juan dela Cruz", "requested_by_role": "response_team",
        "on_scene_since": None, "organization_id": org,
        "organization_name": "Pasay Fire Volunteers",
        "organization_agency": "fire_volunteer", "to_organization_id": None,
        "to_organization_name": None, "to_organization_agency": None, "passes_on": None,
        "on_behalf_of_name": None, "passed_on": [], "answered_by": None,
        "answered_by_name": None, "answered_at": None, "answer_note": None,
        "created_at": datetime(2026, 12, 17, 13, 54, tzinfo=UTC),
    }


@pytest.fixture
def requesting(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: dict[str, Any] = {"audits": [], "told": [], "broadcasts": [], "going": True}

    async def load_status(db: Any, incident_id: UUID, user: Any = None) -> str:
        return str(db.status)

    async def going(db: Any, incident_id: UUID, user: Any) -> bool:
        return bool(seen["going"])

    async def audit(*args: Any, **kwargs: Any) -> None:
        seen["audits"].append(kwargs)

    async def tell(db: Any, item: dict[str, Any]) -> int:
        seen["told"].append(item)
        return 1

    async def broadcast(item: dict[str, Any], event: str) -> None:
        seen["broadcasts"].append((event, item["status"]))

    monkeypatch.setattr(field_requests, "_load_status", load_status)
    monkeypatch.setattr(field_requests, "_assert_visible", _nothing)
    monkeypatch.setattr(field_requests, "org_is_going", going)
    monkeypatch.setattr(field_requests, "record_audit", audit)
    monkeypatch.setattr(field_requests, "notify_field_request", tell)
    monkeypatch.setattr(field_requests, "notify_field_request_answered", tell)
    monkeypatch.setattr(field_requests, "broadcast_field_request", broadcast)
    return seen


async def _ask(db: _Db, user: AuthenticatedUser, payload: FieldRequestCreate | None = None) -> Any:
    return await field_requests.create_field_request(
        incident_id=AREA,
        payload=payload or FieldRequestCreate(kind="water", amount="2,000 litres", urgency="high"),
        request=None,  # type: ignore[arg-type]
        user=user,
        db=db,  # type: ignore[arg-type]
    )


async def test_a_unit_on_scene_asks_its_admin_for_water(requesting: dict[str, Any]) -> None:
    item = _item()
    db = _Db(status="arrived", fire_type="structural", new_id=item["id"], rows=[item])
    user = _responder()
    result = await _ask(db, user)
    assert result.status == "sent" and result.amount == "2,000 litres"
    (_, args), = db.ran("insert into public.field_requests")
    assert args == (AREA, "water", "2,000 litres", None, None, "high", user.id, ORG)
    (audit,) = requesting["audits"]
    assert audit["action"] == "field_request.create"
    assert requesting["told"] == [item]
    assert requesting["broadcasts"] == [("sent", "sent")]


async def test_asking_for_backup_calls_the_next_stations(
    requesting: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """v1.12.69: "someone asks for more units" (app/services/alert_reach.py)."""
    called: list[tuple[UUID, str]] = []
    monkeypatch.setattr(
        field_requests, "_alert_backup", lambda _db, area, agency: called.append((area, agency))
    )
    for payload in (FieldRequestCreate(kind="backup", backup_agency="bfp"), None):
        item = _item()
        db = _Db(status="arrived", fire_type="structural", new_id=item["id"], rows=[item])
        await _ask(db, _responder(), payload)
    assert called == [(AREA, "bfp")], "not for water"


async def test_requests_wait_for_the_scene_and_the_fire_type(
    requesting: dict[str, Any],
) -> None:
    with pytest.raises(ConflictError) as raised:
        await _ask(_Db(status="en_route", fire_type="structural"), _responder())
    assert raised.value.error_code == "not_on_scene"
    with pytest.raises(ConflictError) as raised:
        await _ask(_Db(status="arrived", fire_type=None), _responder())
    assert raised.value.error_code == "fire_type_needed"
    with pytest.raises(ConflictError) as raised:
        await _ask(_Db(status="arrived", fire_type="structural", exists=True), _responder())
    assert raised.value.error_code == "already_sent"


async def test_only_the_team_going_sends_requests(requesting: dict[str, Any]) -> None:
    db = _Db(status="arrived", fire_type="structural")
    with pytest.raises(ForbiddenError):
        await _ask(db, _admin())
    with pytest.raises(ForbiddenError):
        await _ask(db, _coordinator(agency="police"))
    with pytest.raises(ConflictError) as raised:
        await _ask(db, _responder(org=None))
    assert raised.value.error_code == "no_organization"
    requesting["going"] = False
    with pytest.raises(ConflictError) as raised:
        await _ask(db, _responder())
    assert raised.value.error_code == "not_going"
    assert not db.ran("insert into public.field_requests")


async def _answer(db: _Db, user: AuthenticatedUser, status: str) -> Any:
    return await field_requests.answer_field_request(
        request_id=uuid4(),
        payload=FieldRequestAnswer(status=status),  # type: ignore[arg-type]
        request=None,  # type: ignore[arg-type]
        user=user,
        db=db,  # type: ignore[arg-type]
    )


async def test_the_admin_marks_it_done_and_the_asker_hears(requesting: dict[str, Any]) -> None:
    done = _item("done")
    db = _Db(status="sent", rows=[_item("sent"), done])
    admin = _admin()
    result = await _answer(db, admin, "done")
    assert result.status == "done"
    (_, args), = db.ran("update public.field_requests")
    assert args[1:] == ("done", admin.id, None)
    assert requesting["told"] == [done]
    assert requesting["broadcasts"] == [("done", "done")]


async def test_only_the_asked_organizations_admins_answer(requesting: dict[str, Any]) -> None:
    with pytest.raises(ForbiddenError):
        await _answer(_Db(status="sent", rows=[_item()]), _admin(org=uuid4()), "done")
    with pytest.raises(NotFoundError):
        await _answer(_Db(status="sent", rows=[_item(practice=True)]), _admin(), "done")
    with pytest.raises(ConflictError) as raised:
        await _answer(_Db(status="done", rows=[_item("done")]), _admin(), "acknowledged")
    assert raised.value.error_code == "already_answered"


@pytest.fixture
def using_water(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    async def on_scene(*args: Any, **kwargs: Any) -> str:
        return "fire_out"

    seen: dict[str, list[Any]] = {"sent": [], "checked": []}

    async def broadcast(incident_id: UUID, item: dict[str, Any]) -> None:
        seen["sent"].append(item["worked"])

    async def save_check(
        conn: Any, request: Any, user: AuthenticatedUser, source_type: str, source_id: UUID,
        found: str, *, area_id: UUID,
    ) -> bool:
        seen["checked"].append((source_type, source_id, found, area_id))
        return True

    monkeypatch.setattr(field_requests, "_load_status", on_scene)
    monkeypatch.setattr(field_requests, "_assert_visible", _nothing)
    monkeypatch.setattr(field_requests, "record_audit", _nothing)
    monkeypatch.setattr(field_requests, "broadcast_water_reading", broadcast)
    monkeypatch.setattr(field_requests, "save_check", save_check)
    return seen


async def _use_water(
    user: AuthenticatedUser, *, source_type: str = "hydrant", worked: bool = True,
    went: bool = True,
) -> tuple[WaterReadingCreate, _Db]:
    payload = WaterReadingCreate(source_type=source_type, source_id=uuid4(), worked=worked)
    reading = {
        "id": uuid4(), "area_id": AREA, "source_type": source_type,
        "source_id": payload.source_id, "worked": worked, "note": None,
        "recorded_by": None, "recorded_by_name": "Juan dela Cruz",
        "organization_name": "Pasay Fire Volunteers",
        "created_at": datetime(2026, 12, 17, 14, 0, tzinfo=UTC),
    }
    db = _Db(exists=went, rows=[reading])
    result = await field_requests.create_water_reading(
        incident_id=AREA, payload=payload, request=None,  # type: ignore[arg-type]
        user=user, db=db,  # type: ignore[arg-type]
    )
    assert result.worked is worked
    return payload, db


async def test_water_is_recorded_by_a_team_that_went(using_water: dict[str, list[Any]]) -> None:
    _, db = await _use_water(_responder())
    assert using_water["sent"] == [True]
    assert db.ran("from public.hydrants")
    (_, saved), = db.ran("insert into public.water_readings")
    assert saved[3] is True
    with pytest.raises(ConflictError):
        await _use_water(_responder(), went=False)


@pytest.mark.parametrize("source_type", ["hydrant", "cistern"])
@pytest.mark.parametrize(
    ("worked", "found"), [(True, "operational"), (False, "non_operational")]
)
async def test_did_it_work_is_a_fire_teams_check_of_the_source(
    using_water: dict[str, list[Any]], source_type: str, worked: bool, found: str
) -> None:
    payload, _ = await _use_water(_coordinator("bfp"), source_type=source_type, worked=worked)
    assert using_water["checked"] == [(source_type, payload.source_id, found, AREA)]


async def test_what_else_is_used_changes_no_map(using_water: dict[str, list[Any]]) -> None:
    """A river has no status, police and medical teams don't check hydrants, and
    a practice fire changes nothing real. The CIAR has each all the same."""
    await _use_water(_responder(), source_type="body_of_water")
    await _use_water(_responder("medical"))
    practice = _responder()
    practice.is_practice = True
    await _use_water(practice)
    assert using_water["checked"] == []
    assert using_water["sent"] == [True, True, True]


# --------------------------------------------------------------------------- #
# Words
# --------------------------------------------------------------------------- #
def test_the_reporter_hears_no_emergency_was_found() -> None:
    title, body = citizen_copy.REPORTER_MESSAGES["incident_declined"]["en"]
    assert title == "No emergency found"
    assert "found no fire" in body
    assert citizen_copy.REPORTER_MESSAGES["incident_declined"]["tl"][0] == (
        "Walang nakitang emergency"
    )


def test_the_admin_reads_what_was_asked_and_how_urgent() -> None:
    title, body = staff_copy.field_request_sent(
        "en", kind="water", requester="Juan dela Cruz",
        designation="Near F. Victor Street", amount="2,000 litres", urgency="high",
    )
    assert title == "Water requested"
    assert body.startswith("Juan dela Cruz asks for 2,000 litres of water at the fire")
    assert "F. Victor Street" in body and body.endswith("Urgency: High.")
    title, body = staff_copy.field_request_sent(
        "tl", kind="backup", requester=None, designation="Near F. Victor Street",
        backup_agency="medical",
    )
    assert title == "Humihingi ng backup"
    assert body.startswith("Isang unit: humihingi ng backup mula sa medical")
    title, body = staff_copy.field_request_answered(
        "en", kind="equipment", status="done", designation="Near F. Victor Street"
    )
    assert title == "Your request was handled"
    assert "equipment request" in body
