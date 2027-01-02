"""Backend v1.12.70 (hermetic): the central hub sends fire codes and asks BFP to
raise the alarm without going to the fire.

28 Dec 2026, asked "May the central hub send fire codes and ask BFP without
going to the fire?", answered "Yes, let it": only the central hub, whose Admin
has no crews to send. Fire out, and with it FC-3 "Fire Out", stays with those at
the fire, and everybody else still has to be going (26 Nov 2026).
"""

from __future__ import annotations

import inspect
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user, get_database
from app.api.routes import alarm_requests, fire_codes, incidents
from app.core.exceptions import ConflictError
from app.main import app
from app.schemas.auth import AuthenticatedUser
from app.schemas.incident import IncidentSummary
from app.services.fire_code_rules import FIRE_OUT_CODE
from app.services.incident import assert_org_going

AREA = uuid4()
NOW = datetime(2026, 12, 28, 1, 0, tzinfo=UTC)


def _admin(agency: str, *, hub: bool = False, practice: bool = False) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role="admin", full_name="An Admin", primary_org_id=uuid4(),
        org_name="An Org", org_agency_type=agency, org_is_active=True,
        org_is_central_hub=hub, is_practice=practice,
    )


def _hubs_coordinator() -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role="sub_admin", agency_type="fire_volunteer", primary_org_id=uuid4(),
        org_name="Barangay 76", org_agency_type="barangay", org_is_active=True,
        org_is_central_hub=True,
    )


class _Going:
    """Whether the caller's organization is going, and how often that was asked."""

    def __init__(self, going: bool) -> None:
        self.going = going
        self.asked = 0

    async def fetchval(self, query: str, *_: Any) -> bool:
        assert "from public.dispatch_logs d" in query
        assert "d.status in ('active', 'completed')" in query
        self.asked += 1
        return self.going


# --------------------------------------------------------------------------- #
# The rule
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("practice", [False, True])
async def test_the_hubs_admin_acts_without_going_where_it_may(practice: bool) -> None:
    db: Any = _Going(False)
    await assert_org_going(db, AREA, _admin("barangay", hub=True, practice=practice),
                           "press fire codes on it", hub_may=True)
    assert not db.asked


async def test_the_hub_too_must_be_there_for_the_rest() -> None:
    db: Any = _Going(False)
    with pytest.raises(ConflictError) as refused:
        await assert_org_going(db, AREA, _admin("barangay", hub=True), "mark it fire out")
    assert refused.value.error_code == "not_going"
    # Today's hub, Barangay 76, has crews of its own.
    there: Any = _Going(True)
    await assert_org_going(there, AREA, _admin("barangay", hub=True), "mark it fire out")


@pytest.mark.parametrize(
    "who", [_admin("bfp"), _admin("fire_volunteer"), _admin("barangay"), _hubs_coordinator()]
)
async def test_nobody_else_acts_without_going(who: AuthenticatedUser) -> None:
    db: Any = _Going(False)
    with pytest.raises(ConflictError) as refused:
        await assert_org_going(db, AREA, who, "press fire codes on it", hub_may=True)
    assert refused.value.error_code == "not_going"
    # A Coordinator is told which button; an Admin's console has no such button.
    told = refused.value.message
    assert told.startswith("Tap I am going first" if who.role == "sub_admin" else "Only an org")
    assert told.endswith("nly an organization going to this fire can press fire codes on it.")


@pytest.mark.parametrize(
    ("route", "hub_may"),
    [
        (fire_codes.press_fire_code, True),
        (alarm_requests.create_alarm_request, True),
        (incidents.resolve_incident, False),
    ],
)
def test_only_codes_and_asking_are_the_hubs_from_its_desk(route: Any, hub_may: bool) -> None:
    source = inspect.getsource(route)
    assert "assert_org_going(" in source
    assert ("hub_may=" in source) is hub_may


# --------------------------------------------------------------------------- #
# Through the API
# --------------------------------------------------------------------------- #
class _Db:
    """One live fire, routed to everyone, to which nobody of the caller's goes."""

    def __init__(self, code: str, *, going: bool = False) -> None:
        self.code = code
        self.going = going
        self.pressed = 0

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[_Db]:
        yield self

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        yield

    async def execute(self, query: str, *_: Any) -> None:
        assert "pg_advisory_xact_lock" in query

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        if "from public.fire_codes" in query:
            return {
                "code_number": self.code, "name": "A code", "target_role": "response_team",
                "target_agency": None, "is_active": True,
            }
        if "from public.fire_code_events" in query:
            return None  # Not pressed a moment ago.
        assert "insert into public.fire_code_events" in query
        self.pressed += 1
        return {
            "id": uuid4(), "fire_code_id": args[0], "area_id": args[1],
            "pressed_by": args[2], "pressed_at": NOW, "notes": args[3],
        }

    async def fetchval(self, query: str, *_: Any) -> Any:
        if "dispatch_logs" in query:
            return self.going
        return 1  # the fire exists, and is routed to the caller


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def quiet(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(fire_codes, "finish_incident_change", quiet)
    monkeypatch.setattr(fire_codes, "notify_fire_code", quiet)
    monkeypatch.setattr(fire_codes.manager, "broadcast", quiet)
    monkeypatch.setattr(fire_codes.fire_broadcast, "spawn", lambda job: job.close())
    # Declaring it under control has its own tests (test_alarm_status.py).
    monkeypatch.setattr(fire_codes, "UNDER_CONTROL_CODE", "not in these tests")
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _press(client: TestClient, db: _Db, user: AuthenticatedUser) -> Any:
    app.dependency_overrides[get_database] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    return client.post(f"/fire-codes/{uuid4()}/press", json={"area_id": str(AREA)})


@pytest.mark.parametrize("code", ["FC-1", "FC-2", "FC-4", "FC-5", "FC-6", "FC-7", "FC-8"])
def test_the_hub_sends_a_code_from_its_desk(client: TestClient, code: str) -> None:
    db = _Db(code)
    response = _press(client, db, _admin("barangay", hub=True))
    assert response.status_code == 201, response.text
    assert db.pressed == 1


def test_only_those_at_the_fire_say_that_it_is_out(client: TestClient) -> None:
    db = _Db(FIRE_OUT_CODE)
    response = _press(client, db, _admin("barangay", hub=True))
    assert response.status_code == 409
    assert response.json()["error"] == "not_going"
    assert response.json()["message"].endswith("going to this fire can say it is out.")
    assert db.pressed == 0
    there = _Db(FIRE_OUT_CODE, going=True)
    assert _press(client, there, _admin("barangay", hub=True)).status_code == 201


@pytest.mark.parametrize("agency", ["bfp", "fire_volunteer"])
def test_another_organizations_admin_must_be_going(client: TestClient, agency: str) -> None:
    db = _Db("FC-6")
    response = _press(client, db, _admin(agency))
    assert response.status_code == 409
    assert response.json()["error"] == "not_going"
    assert db.pressed == 0
    there = _Db("FC-6", going=True)
    assert _press(client, there, _admin(agency)).status_code == 201


# --------------------------------------------------------------------------- #
# What the console is told
# --------------------------------------------------------------------------- #
def test_an_incident_says_whose_people_are_going() -> None:
    # As assert_org_going counts them: an active response, the caller's or of
    # anyone of their organization.
    columns = " ".join(incidents._SUMMARY_COLS.split())
    assert (
        "coalesce((select array_agg(distinct d.organization_id) from public.dispatch_logs d "
        "where d.area_id = a.id and d.status = 'active' and d.organization_id is not null), "
        "'{}') as going_organization_ids"
    ) in columns
    org = uuid4()
    said = {
        "id": AREA, "designation": "Near F. Victor St., Brgy 76, Pasay", "status": "en_route",
        "centroid_lat": 14.5378, "centroid_lng": 121.0014, "report_count": 1,
        "confidence_score": 0.5, "confidence_band": "medium", "reported_at": NOW,
        "updated_at": NOW,
    }
    summary = IncidentSummary.model_validate({**said, "going_organization_ids": [org]})
    assert summary.model_dump(mode="json")["going_organization_ids"] == [str(org)]
    assert IncidentSummary.model_validate(said).going_organization_ids == []
