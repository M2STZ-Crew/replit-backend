"""Water sources on the map: who checks a hydrant or fire tank, and who adds one.

19 Nov 2026 (v1.12.43), the user's answers: Fire Volunteer and BFP coordinators
and responders set a hydrant's status after checking it; coordinators add,
change and switch off water sources for an Admin to approve; citizens see where
water is, never its status.

25 Dec 2026 (v1.12.60): "downgrade hydrant from levels (0%, by 5% to 100%) to
unverified (and make all the hydrants unverified because they need to verify
it), functional, and non-functional only"; fire tanks follow the same rule.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import asyncpg
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.deps import get_current_user, get_database
from app.api.routes import field_requests
from app.core.config import get_settings
from app.main import app
from app.schemas.auth import AuthenticatedUser
from app.schemas.map_layer import CisternUpdate, HydrantCreate, HydrantUpdate, WaterCheckRequest
from app.services import map_layer_cache, water_status
from app.services.staff_copy import map_request_decided

NOW = datetime(2026, 11, 20, 2, 0, tzinfo=UTC)
MIGRATION = " ".join(
    (
        Path(__file__).resolve().parents[1]
        / "supabase/migrations/20261225100000_water_checks_and_metro_layers.sql"
    )
    .read_text(encoding="utf-8")
    .split()
)


@pytest.fixture(autouse=True)
def _gates(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "require_citizen_email_verification", False)
    monkeypatch.setattr(settings, "require_citizen_phone_verification", False)


def _hydrant(**kw: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": uuid4(),
        "code": "H-17",
        "latitude": 14.5378,
        "longitude": 121.0014,
        "address": "F. Victor Street, Pasay",
        "bfp_status": "unknown",
        "bfp_synced_at": None,
        "ground_truth_status": "non_operational",
        "ground_truth_by": uuid4(),
        "ground_truth_at": NOW,
        "ground_truth_notes": "No water at 8 PM.",
        "effective_status": "non_operational",
        "verified": True,
        "source": "openstreetmap:node/1",
        "is_active": True,
        "created_at": NOW,
        "updated_at": NOW,
        "checked_by_name": "Ana Cruz",
        "checked_by_org": "BFP Pasay",
    }
    row.update(kw)
    return row


def _cistern(**kw: Any) -> dict[str, Any]:
    row = _hydrant()
    for column in ("bfp_status", "bfp_synced_at", "ground_truth_status", "source"):
        del row[column]
    row |= {
        "name": "Harrison Plaza cistern",
        "capacity_liters": 50000,
        "description": None,
        "status": row.pop("effective_status"),
    }
    return row | kw


class _Db:
    """The map's tables, with every write kept in ``saved``."""

    def __init__(self) -> None:
        self.hydrants = [_hydrant()]
        self.cisterns = [_cistern()]
        self.inserted: dict[str, Any] | None = None
        self.on_the_map = True
        self.saved: list[tuple[str, tuple[Any, ...]]] = []

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[Any]:
        yield self

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        yield

    async def fetch(self, query: str, *args: Any) -> list[Any]:
        if "from public.hydrants" in query:
            return list(self.hydrants)
        if "from public.underground_cisterns" in query:
            return list(self.cisterns)
        return []

    async def fetchrow(self, query: str, *args: Any) -> Any:
        if "for update" in query:
            return {"status": None} if self.on_the_map else None
        if "insert into public.map_layer_update_requests" in query:
            self.inserted = {
                "id": uuid4(), "requested_by": args[0], "organization_id": args[1],
                "layer_type": args[2], "operation": args[3], "target_id": args[4],
                "proposed_data": args[5], "reason": args[6], "status": "pending",
                "reviewed_by": None, "reviewed_at": None, "review_notes": None,
                "applied_at": None, "created_at": NOW, "updated_at": NOW,
            }
            return self.inserted
        if "from public.hydrants" in query:
            return self.hydrants[0]
        if "from public.underground_cisterns" in query:
            return self.cisterns[0]
        return None

    async def fetchval(self, query: str, *args: Any) -> Any:
        return None

    async def execute(self, query: str, *args: Any) -> str:
        if query.strip().startswith(("update", "insert", "delete")):
            self.saved.append((" ".join(query.split()), args))
        return "OK"


@pytest.fixture
def db() -> _Db:
    return _Db()


@pytest.fixture
def client(db: _Db) -> Iterator[TestClient]:
    app.dependency_overrides[get_database] = lambda: db
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _as(role: str, agency: str | None = None, **kw: Any) -> AuthenticatedUser:
    person = AuthenticatedUser(
        id=uuid4(), role=role, email="staff@example.com", agency_type=agency, **kw
    )
    app.dependency_overrides[get_current_user] = lambda: person
    return person


# --------------------------------------------------------------------------- #
# Functional or Non-functional, once someone has checked it
# --------------------------------------------------------------------------- #
def test_a_check_finds_a_source_functional_or_not() -> None:
    assert WaterCheckRequest(status="operational").status == "operational"
    assert WaterCheckRequest(status="non_operational").status == "non_operational"
    for neither in ("unknown", "80", ""):
        with pytest.raises(ValidationError):
            WaterCheckRequest(status=neither)


@pytest.mark.parametrize(
    ("before", "now"),
    [
        ("low_pressure", "operational"),
        ("no_access", "non_operational"),
        ("under_maintenance", "non_operational"),
    ],
)
def test_what_app_2_0_3_can_still_say_becomes_one_of_the_two(before: str, now: str) -> None:
    assert WaterCheckRequest(status=before).status == now


def test_a_check_counts_for_six_months_and_nothing_else_does() -> None:
    for columns, table in (
        (water_status.HYDRANT_COLS, "hydrants"),
        (water_status.CISTERN_COLS, "underground_cisterns"),
    ):
        assert water_status.status_sql(table) in columns
        assert f"{water_status.verified_sql(table)} as verified" in columns
    assert "interval '6 months'" in water_status.verified_sql("hydrants")
    # What BFP's own list says is on record; the status never reads it.
    assert "bfp_status" not in water_status.status_sql("hydrants")
    # The nearest water leaves out a source known to be broken, by the same rule.
    nearest = field_requests._NEAREST_WATER_SQL
    assert water_status.status_sql("h") in nearest and water_status.status_sql("c") in nearest
    assert "s.status <> 'non_operational'" in nearest


def test_every_hydrant_starts_unverified_and_no_reading_is_a_percentage() -> None:
    assert (
        "update public.hydrants set bfp_status = 'unknown' where bfp_status <> 'unknown'"
        in MIGRATION
    )
    assert "alter table public.water_readings add column if not exists worked boolean" in MIGRATION
    # The server before v1.12.60 still saves a percentage and no answer.
    assert "alter column level_pct drop not null" in MIGRATION
    assert "check (worked is not null or level_pct is not null)" in MIGRATION


_SOURCES = [("hydrants", "hydrant", "effective_status"),
            ("underground-cisterns", "cistern", "status")]
_TABLE = {"hydrant": "hydrants", "cistern": "underground_cisterns"}


@pytest.mark.parametrize(("path", "kind", "_status"), _SOURCES)
@pytest.mark.parametrize(
    ("role", "agency"),
    [
        ("sub_admin", "fire_volunteer"),
        ("sub_admin", "bfp"),
        ("response_team", "fire_volunteer"),
        ("response_team", "bfp"),
    ],
)
def test_fire_coordinators_and_responders_check_a_source(
    client: TestClient, db: _Db, role: str, agency: str, path: str, kind: str, _status: str
) -> None:
    person, source = _as(role, agency), uuid4()
    response = client.post(
        f"/map/{path}/{source}/ground-truth",
        json={"status": "non_operational", "notes": "A car parked on it."},
    )
    assert response.status_code == 200, response.text
    (change, args), (logged, entry) = db.saved
    assert change.startswith(f"update public.{_TABLE[kind]}")
    assert args == (source, "non_operational", person.id, "A car parked on it.")
    assert "insert into public.audit_logs" in logged
    assert f"{kind}.override" in entry


@pytest.mark.parametrize(("path", "kind", "_status"), _SOURCES)
def test_a_check_can_be_taken_back(
    client: TestClient, db: _Db, path: str, kind: str, _status: str
) -> None:
    _as("response_team", "bfp")
    source = uuid4()
    response = client.delete(f"/map/{path}/{source}/ground-truth")
    assert response.status_code == 200, response.text
    (_, args), (_, entry) = db.saved
    assert args == (source, None, None, None)
    assert f"{kind}.override_cleared" in entry


@pytest.mark.parametrize(
    ("role", "agency"),
    [("sub_admin", "police"), ("response_team", "medical"), ("general_user", None)],
)
def test_nobody_else_checks_one(
    client: TestClient, db: _Db, role: str, agency: str | None
) -> None:
    _as(role, agency)
    for path, _, _ in _SOURCES:
        response = client.post(
            f"/map/{path}/{uuid4()}/ground-truth", json={"status": "operational"}
        )
        assert response.status_code == 403
    assert db.saved == []


@pytest.mark.parametrize(("path", "_kind", "status"), _SOURCES)
def test_a_practice_account_changes_nothing_on_the_real_map(
    client: TestClient, db: _Db, path: str, _kind: str, status: str
) -> None:
    """Google's reviewers sign in as practice staff: they see their answer, and
    no real hydrant changes."""
    _as("response_team", "bfp", is_practice=True, full_name="Practice Responder")
    answered = client.post(f"/map/{path}/{uuid4()}/ground-truth", json={"status": "operational"})
    assert answered.status_code == 200, answered.text
    seen = answered.json()
    assert (seen[status], seen["verified"]) == ("operational", True)
    assert seen["checked_by_name"] == "Practice Responder"
    assert client.delete(f"/map/{path}/{uuid4()}/ground-truth").status_code == 200
    assert db.saved == []


def test_a_source_off_the_map_is_not_found(client: TestClient, db: _Db) -> None:
    db.on_the_map = False
    _as("response_team", "bfp")
    for path, _, _ in _SOURCES:
        response = client.post(
            f"/map/{path}/{uuid4()}/ground-truth", json={"status": "operational"}
        )
        assert response.status_code == 404
    assert db.saved == []


@pytest.mark.parametrize(("path", "kind", "status"), _SOURCES)
def test_citizens_see_where_water_is_never_whether_it_works(
    client: TestClient, db: _Db, path: str, kind: str, status: str
) -> None:
    _as("general_user")
    (citizen_view,) = client.get(f"/map/{path}").json()
    assert citizen_view["latitude"] == 14.5378
    assert citizen_view[status] == "unknown"
    assert citizen_view.get("ground_truth_status") is None
    assert citizen_view["ground_truth_notes"] is None
    assert citizen_view["checked_by_org"] is None
    # Broken looks like Unverified: gray, on their map.
    assert citizen_view["verified"] is False

    works = {"verified": True, status: "operational"}
    if kind == "hydrant":
        db.hydrants = [_hydrant(ground_truth_status="operational", **works)]
    else:
        db.cisterns = [_cistern(**works)]
    map_layer_cache.forget()
    (citizen_view,) = client.get(f"/map/{path}").json()
    assert (citizen_view[status], citizen_view["verified"]) == ("unknown", True)

    _as("response_team", "bfp")
    (staff_view,) = client.get(f"/map/{path}").json()
    assert (staff_view[status], staff_view["checked_by_org"]) == ("operational", "BFP Pasay")
    assert "levels" not in staff_view


def test_only_a_check_sets_a_status() -> None:
    """Not an Admin's form, nor a Coordinator's proposal from before v1.12.60."""
    old = {"latitude": 14.5, "longitude": 121.0, "bfp_status": "operational"}
    assert "bfp_status" not in HydrantCreate.model_validate(old).model_dump()
    assert HydrantUpdate.model_validate(old).model_dump(exclude_unset=True) == {
        "latitude": 14.5, "longitude": 121.0,
    }
    assert CisternUpdate.model_validate({"status": "operational"}).model_dump(
        exclude_unset=True
    ) == {}


# --------------------------------------------------------------------------- #
# Adding, changing and switching off a source
# --------------------------------------------------------------------------- #
def test_water_changes_are_proposed_by_fire_coordinators(
    client: TestClient, db: _Db
) -> None:
    proposal = {
        "layer_type": "hydrant",
        "operation": "create",
        "proposed_data": {"latitude": 14.54, "longitude": 121.0, "address": "Taft Avenue"},
        "reason": "Found during a run.",
    }
    _as("sub_admin", "police")
    refused = client.post("/map-layer-requests", json=proposal)
    assert refused.status_code == 403
    assert refused.json()["error"] == "not_fire_coordinator"

    _as("sub_admin", "bfp")
    accepted = client.post("/map-layer-requests", json=proposal)
    assert accepted.status_code == 201, accepted.text
    assert db.inserted is not None
    assert json.loads(db.inserted["proposed_data"])["address"] == "Taft Avenue"


def test_the_answer_says_what_was_asked_in_the_readers_language() -> None:
    title, body = map_request_decided(
        "en", approved=True, layer="hydrant", operation="create"
    )
    assert title == "Map change approved"
    assert body == "The hydrant you added is on the map now."
    _, off = map_request_decided(
        "en", approved=False, layer="bodies_of_water", operation="delete",
        notes="It still has water.",
    )
    assert off == "Switching off the body of water was not approved. It still has water."
    tl_title, tl_body = map_request_decided(
        "tl", approved=True, layer="underground_cistern", operation="update"
    )
    assert tl_title == "Naaprubahan ang pagbabago sa mapa"
    assert "cistern" in tl_body


def test_a_coordinators_water_delete_is_a_switch_off_kept_on_record(
    client: TestClient, db: _Db
) -> None:
    _as("sub_admin", "fire_volunteer")
    response = client.post(
        "/map-layer-requests",
        json={
            "layer_type": "bodies_of_water",
            "operation": "delete",
            "target_id": str(uuid4()),
            "reason": "Dried up.",
        },
    )
    assert response.status_code == 201, response.text
    assert db.inserted is not None
    assert db.inserted["operation"] == "update"
    assert json.loads(db.inserted["proposed_data"]) == {"is_active": False}


# --------------------------------------------------------------------------- #
# Before migration 20261120090000: everything else keeps working
# --------------------------------------------------------------------------- #
def _water(**kw: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": uuid4(),
        "name": "Tripa de Gallina",
        "water_type": "river",
        "latitude": 14.536,
        "longitude": 121.004,
        "is_accessible": True,
        "description": None,
        "area_geojson": None,
        "created_at": NOW,
        "updated_at": NOW,
    }
    row.update(kw)
    return row


def _no_column() -> asyncpg.exceptions.UndefinedColumnError:
    return asyncpg.exceptions.UndefinedColumnError('column "is_active" does not exist')


class _BeforeMigration(_Db):
    """No bodies_of_water.is_active yet."""

    def __init__(self) -> None:
        super().__init__()
        self.approved = False

    async def fetch(self, query: str, *args: Any) -> list[Any]:
        if "from public.bodies_of_water" in query:
            if "is_active" in query:
                raise _no_column()
            return [_water()]
        return await super().fetch(query, *args)

    async def fetchrow(self, query: str, *args: Any) -> Any:
        if "from public.bodies_of_water" in query:
            if "is_active" in query:
                raise _no_column()
            return _water()
        if "update public.bodies_of_water" in query:
            if "is_active" in query:
                raise _no_column()
            return {"whole_row": json.dumps({"name": args[1]}), **_water(name=args[1])}
        if "select layer_type::text" in query:
            return {
                "layer_type": "bodies_of_water", "operation": "update",
                "target_id": uuid4(), "proposed_data": json.dumps({"is_active": False}),
                "status": "pending",
            }
        if "set status = 'approved'" in query:
            self.approved = True
        return await super().fetchrow(query, *args)

    async def fetchval(self, query: str, *args: Any) -> Any:
        if "from public.bodies_of_water" in query:
            return json.dumps({"name": "Tripa de Gallina"})
        return await super().fetchval(query, *args)

    async def execute(self, query: str, *args: Any) -> str:
        assert "insert into public.audit_logs" in query
        return "INSERT 0 1"


@contextmanager
def _client_for(database: Any) -> Iterator[TestClient]:
    app.dependency_overrides[get_database] = lambda: database
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _system_admin() -> None:
    admin = AuthenticatedUser(id=uuid4(), role="admin", full_name="System Administrator")
    app.dependency_overrides[get_current_user] = lambda: admin


def test_water_is_on_every_map_before_its_migration() -> None:
    with _client_for(_BeforeMigration()) as client:
        _as("general_user")
        response = client.get("/map/bodies-of-water")
        one = client.get(f"/map/bodies-of-water/{uuid4()}")
    assert response.status_code == 200, response.text
    (water,) = response.json()
    assert (water["name"], water["is_active"]) == ("Tripa de Gallina", True)
    assert one.status_code == 200, one.text


def test_switching_water_off_waits_for_its_migration_other_edits_do_not() -> None:
    with _client_for(_BeforeMigration()) as client:
        _system_admin()
        off = client.patch(f"/map/bodies-of-water/{uuid4()}", json={"is_active": False})
        renamed = client.patch(
            f"/map/bodies-of-water/{uuid4()}",
            json={"name": "Estero de Tripa de Gallina", "is_active": True},
        )
    assert off.status_code == 409
    assert off.json()["error"] == "migration_pending"
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Estero de Tripa de Gallina"
    assert renamed.json()["is_active"] is True


def test_approving_a_switch_off_before_its_migration_leaves_it_pending() -> None:
    db = _BeforeMigration()
    with _client_for(db) as client:
        _system_admin()
        response = client.post(f"/map-layer-requests/{uuid4()}/approve", json={})
    assert response.status_code == 409
    assert response.json()["error"] == "migration_pending"
    assert db.approved is False
