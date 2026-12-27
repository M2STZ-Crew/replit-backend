"""Requests between organizations, declining on-scene ones, and Away (v1.12.57).

Figma ADM-41 to 44: an Admin asks another organization for water, equipment or
backup, on its own or to pass an on-scene request on; the ones asked accept,
decline or acknowledge; whoever is waiting hears it. ADM-71, 72: an
organization's Admin says it is away from the console, which blocks nothing.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.api.routes import field_requests, organizations, ws
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.realtime import events
from app.schemas.auth import AuthenticatedUser
from app.schemas.field_request import FieldRequestAnswer, OrganizationRequestCreate
from app.schemas.organization import AvailabilityUpdate
from app.services import incident_notify, staff_copy

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase/migrations/20261224090000_console_features.sql"
AREA = UUID("33333333-3333-4333-8333-333333333333")
PASAY = UUID("44444444-4444-4444-8444-444444444444")
BFP = UUID("55555555-5555-4555-8555-555555555555")
HUB = UUID("66666666-6666-4666-8666-666666666666")
NOW = datetime(2026, 12, 24, 13, 54, tzinfo=UTC)


def _admin(
    org: UUID | None = PASAY,
    *,
    agency: str = "fire_volunteer",
    hub: bool = False,
    active: bool = True,
    practice: bool = False,
) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role="admin", primary_org_id=org,
        org_name="Pasay Fire Volunteers" if org == PASAY else "Another organization",
        org_agency_type=agency if org else None, org_is_active=active if org else None,
        org_is_central_hub=hub, is_practice=practice,
    )


def _item(status: str = "sent", **changes: Any) -> dict[str, Any]:
    """An on-scene request, as the database returns it."""
    return {
        "id": uuid4(), "area_id": AREA, "area_designation": "Near F. Victor Street",
        "place_line": None, "area_status": "arrived", "fire_type": "structural",
        "fire_subtype": "residential", "is_practice": False, "kind": "water",
        "amount": "2,000 L", "equipment": None, "backup_agency": None, "urgency": "high",
        "status": status, "requested_by": uuid4(), "requested_by_name": "R. Alonzo",
        "requested_by_role": "sub_admin", "on_scene_since": NOW,
        "organization_id": PASAY, "organization_name": "Pasay Fire Volunteers",
        "organization_agency": "fire_volunteer", "to_organization_id": None,
        "to_organization_name": None, "to_organization_agency": None, "passes_on": None,
        "on_behalf_of_name": None, "passed_on": None, "answered_by": None,
        "answered_by_name": None, "answered_at": None, "answer_note": None,
        "created_at": NOW, **changes,
    }


def _between(status: str = "sent", **changes: Any) -> dict[str, Any]:
    """Pasay Fire Volunteers' Admin asked BFP Pasay."""
    return _item(status, **{
        "requested_by_name": "E. Navarro", "requested_by_role": "admin",
        "to_organization_id": BFP, "to_organization_name": "BFP Pasay",
        "to_organization_agency": "bfp", **changes,
    })


class _Db:
    """Hands out queued answers, and keeps every statement."""

    def __init__(
        self,
        *,
        items: list[dict[str, Any] | None] | None = None,
        organization: dict[str, Any] | None = None,
        lists: list[list[dict[str, Any]]] | None = None,
        locked: Any = "sent",
        asker: UUID | None = None,
    ) -> None:
        self.items = list(items or [])
        self.organization = organization
        self.lists = list(lists or [])
        self.locked = locked
        self.asker = asker
        self.new_ids: list[UUID] = []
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

    def ran(self, words: str) -> list[tuple[str, tuple[Any, ...]]]:
        return [(q, a) for q, a in self.statements if words in q]

    async def fetchval(self, query: str, *args: Any) -> Any:
        q = self._note(query, args)
        if q.startswith("insert into public.field_requests"):
            self.new_ids.append(uuid4())
            return self.new_ids[-1]
        if q.startswith("select requested_by"):
            return self.asker
        if q.startswith("update public.organizations"):
            return NOW if args[1] else None
        return self.locked

    async def fetchrow(self, query: str, *args: Any) -> Any:
        q = self._note(query, args)
        if "from public.organizations" in q:
            return self.organization
        return self.items.pop(0) if self.items else None

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        self._note(query, args)
        return self.lists.pop(0) if self.lists else []

    async def execute(self, query: str, *args: Any) -> str:
        self._note(query, args)
        return "UPDATE 1"


# --------------------------------------------------------------------------- #
# What may be asked
# --------------------------------------------------------------------------- #
def test_water_names_who_is_asked_and_backup_names_an_agency() -> None:
    water = OrganizationRequestCreate(
        area_id=AREA, kind="water", amount=" 2,000  L ", to_organization_id=BFP
    )
    assert (water.amount, water.to_organization_id) == ("2,000 L", BFP)
    with pytest.raises(ValidationError):
        OrganizationRequestCreate(area_id=AREA, kind="water", amount="2,000 L")
    with pytest.raises(ValidationError):
        OrganizationRequestCreate(area_id=AREA, kind="backup")
    # Backup goes to every Admin of the agency, whoever was named.
    backup = OrganizationRequestCreate(
        area_id=AREA, kind="backup", backup_agency="medical", to_organization_id=BFP
    )
    assert backup.to_organization_id is None


def test_an_answers_note_is_trimmed() -> None:
    assert FieldRequestAnswer(status="accepted", note="  water  tender ").note == "water tender"
    assert FieldRequestAnswer(status="declined", note="   ").note is None
    with pytest.raises(ValidationError):
        FieldRequestAnswer(status="sent")  # type: ignore[arg-type]


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The incident is on scene and routed to the caller unless a test says not."""
    seen: dict[str, Any] = {
        "status": "arrived", "routed": True, "audits": [], "told": [], "shown": [],
        "passed_on": [],
    }

    async def load_status(db: Any, incident_id: UUID, user: Any = None) -> str:
        return str(seen["status"])

    async def routed(db: Any, incident_id: UUID, user: Any, action: str) -> None:
        if not seen["routed"]:
            raise ForbiddenError("Not routed.")

    async def audit(*args: Any, **kwargs: Any) -> None:
        seen["audits"].append(kwargs)

    async def tell(db: Any, item: dict[str, Any]) -> int:
        seen["told"].append(item)
        return 1

    async def tell_passed_on(db: Any, item: dict[str, Any], names: list[str]) -> int:
        seen["passed_on"].append((item["id"], names))
        return 1

    async def show(item: dict[str, Any], event: str) -> None:
        seen["shown"].append((event, item["status"], item["to_organization_name"]))

    monkeypatch.setattr(field_requests, "_load_status", load_status)
    monkeypatch.setattr(field_requests, "assert_admin_routed", routed)
    monkeypatch.setattr(field_requests, "record_audit", audit)
    monkeypatch.setattr(field_requests, "notify_field_request", tell)
    monkeypatch.setattr(field_requests, "notify_field_request_answered", tell)
    monkeypatch.setattr(field_requests, "notify_field_request_passed_on", tell_passed_on)
    monkeypatch.setattr(field_requests, "broadcast_field_request", show)
    return seen


async def _ask(db: _Db, user: AuthenticatedUser, **changes: Any) -> Any:
    fields: dict[str, Any] = {
        "area_id": AREA, "kind": "water", "amount": "2,000 L", "urgency": "high",
        "to_organization_id": BFP, **changes,
    }
    return await field_requests.ask_organizations(
        payload=OrganizationRequestCreate(**fields),
        request=None,  # type: ignore[arg-type]
        user=user,
        db=db,  # type: ignore[arg-type]
    )


_BFP_ROW = {"id": BFP, "name": "BFP Pasay", "answers": True}


async def test_an_admin_asks_another_organization_for_water(world: dict[str, Any]) -> None:
    db = _Db(organization=_BFP_ROW, items=[_between()])
    admin = _admin()
    (item,) = await _ask(db, admin)
    assert (item.status, item.to_organization_name) == ("sent", "BFP Pasay")
    (_, args), = db.ran("insert into public.field_requests")
    assert args == (AREA, "water", "2,000 L", None, None, "high", admin.id, PASAY, BFP, None)
    (audit,) = world["audits"]
    assert audit["action"] == "field_request.create"
    assert audit["metadata"]["to_organization"] == "BFP Pasay"
    assert [t["to_organization_name"] for t in world["told"]] == ["BFP Pasay"]
    assert world["shown"] == [("sent", "sent", "BFP Pasay")]
    # One Admin's double tap waits for the first.
    assert db.ran("pg_advisory_xact_lock")


async def test_passing_a_request_on_marks_it_seen_and_tells_its_asker(
    world: dict[str, Any],
) -> None:
    original = _item()
    seen_now = {
        **original, "status": "acknowledged",
        "passed_on": json.dumps([{
            "id": str(uuid4()), "organization_id": str(BFP), "organization_name": "BFP Pasay",
            "status": "sent", "answer_note": None, "answered_at": None,
            "created_at": NOW.isoformat(),
        }]),
    }
    db = _Db(
        organization=_BFP_ROW,
        items=[original, _between(passes_on=original["id"]), seen_now],
    )
    await _ask(db, _admin(), passes_on=original["id"])
    (query, args), = db.ran("update public.field_requests")
    assert "set status = 'acknowledged'" in query and "status = 'sent'" in query
    assert args[0] == original["id"]
    assert world["passed_on"] == [(original["id"], ["BFP Pasay"])]
    assert world["shown"][-1] == ("passed_on", "acknowledged", None)


async def test_backup_goes_to_every_admin_of_the_agency(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[tuple[UUID, str]] = []
    monkeypatch.setattr(
        field_requests, "_alert_backup", lambda _db, area, agency: called.append((area, agency))
    )
    asked = [
        {"id": uuid4(), "name": n, "city": "Pasay"} for n in ("BFP Pasay", "Malibay Volunteers")
    ]
    db = _Db(
        lists=[asked, []],
        items=[_between(kind="backup", amount=None, backup_agency="bfp") for _ in asked],
    )
    items = await _ask(
        db, _admin(), kind="backup", amount=None, backup_agency="bfp", to_organization_id=None
    )
    assert len(items) == 2
    (query, args), = db.ran("o.agency_type = any($1::public.agency_type[])")
    # "Firefighter" is both fire services; the caller's own is never asked.
    assert args == (["fire_volunteer", "bfp"], PASAY) and "o.id <> $2" in query
    assert [a[8] for _, a in db.ran("insert into public.field_requests")] == [
        o["id"] for o in asked
    ]
    # And their stations are alerted to the fire (v1.12.69).
    assert called == [(AREA, "bfp")]


async def test_nobody_who_could_answer_is_a_refusal(world: dict[str, Any]) -> None:
    with pytest.raises(ConflictError) as raised:
        await _ask(_Db(organization={**_BFP_ROW, "answers": False}), _admin())
    assert raised.value.error_code == "nobody_to_ask"
    with pytest.raises(ConflictError) as raised:
        await _ask(
            _Db(lists=[[]]), _admin(), kind="backup", amount=None, backup_agency="medical"
        )
    assert raised.value.error_code == "nobody_to_ask"
    with pytest.raises(NotFoundError):
        await _ask(_Db(), _admin())
    with pytest.raises(BadRequestError) as own:
        await _ask(_Db(), _admin(), to_organization_id=PASAY)
    assert own.value.error_code == "own_organization"


async def test_the_same_organization_is_not_asked_twice(world: dict[str, Any]) -> None:
    db = _Db(organization=_BFP_ROW, lists=[[{"to_organization_id": BFP}]])
    with pytest.raises(ConflictError) as raised:
        await _ask(db, _admin())
    assert raised.value.error_code == "already_sent"
    assert "BFP Pasay" in raised.value.message
    assert not db.ran("insert into public.field_requests")


async def test_only_an_organizations_admin_on_a_live_routed_incident_asks(
    world: dict[str, Any],
) -> None:
    with pytest.raises(ConflictError) as raised:
        await _ask(_Db(), _admin(None))
    assert raised.value.error_code == "no_organization"
    with pytest.raises(ForbiddenError):
        await _ask(_Db(), _admin(active=False))
    for status, code in (
        ("reported", "not_acknowledged"), ("fire_out", "incident_over"),
        ("closed", "incident_over"), ("declined", "incident_over"),
    ):
        world["status"] = status
        with pytest.raises(ConflictError) as raised:
            await _ask(_Db(organization=_BFP_ROW), _admin())
        assert raised.value.error_code == code
    world.update(status="arrived", routed=False)
    with pytest.raises(ForbiddenError):
        await _ask(_Db(organization=_BFP_ROW), _admin())


async def test_only_an_open_on_scene_request_of_its_own_is_passed_on(
    world: dict[str, Any],
) -> None:
    elsewhere = _item(area_id=uuid4())
    for wrong in (None, elsewhere, _between()):
        with pytest.raises(NotFoundError):
            await _ask(_Db(items=[wrong]), _admin(), passes_on=uuid4())
    with pytest.raises(ForbiddenError):
        await _ask(_Db(items=[_item(organization_id=BFP)]), _admin(), passes_on=uuid4())
    with pytest.raises(ConflictError) as raised:
        await _ask(_Db(items=[_item("done")]), _admin(), passes_on=uuid4())
    assert raised.value.error_code == "already_answered"
    with pytest.raises(BadRequestError) as other:
        await _ask(
            _Db(items=[_item()]), _admin(), passes_on=uuid4(), kind="equipment",
            amount=None, equipment="Foam",
        )
    assert other.value.error_code == "another_kind"


# --------------------------------------------------------------------------- #
# Answers
# --------------------------------------------------------------------------- #
async def _answer(
    db: _Db, user: AuthenticatedUser, status: str, note: str | None = None
) -> Any:
    return await field_requests.answer_field_request(
        request_id=uuid4(),
        payload=FieldRequestAnswer(status=status, note=note),  # type: ignore[arg-type]
        request=None,  # type: ignore[arg-type]
        user=user,
        db=db,  # type: ignore[arg-type]
    )


async def test_the_organization_asked_accepts_and_says_what_is_coming(
    world: dict[str, Any],
) -> None:
    original = _item("acknowledged")
    accepted = _between(
        "accepted", passes_on=original["id"], answer_note="water tender dispatched"
    )
    db = _Db(items=[_between(passes_on=original["id"]), accepted, original])
    admin = _admin(BFP, agency="bfp")
    result = await _answer(db, admin, "accepted", "water tender dispatched")
    assert (result.status, result.answer_note) == ("accepted", "water tender dispatched")
    (_, args), = db.ran("update public.field_requests")
    assert args[1:] == ("accepted", admin.id, "water tender dispatched")
    (audit,) = world["audits"]
    assert audit["metadata"]["to_organization"] == "BFP Pasay"
    assert audit["metadata"]["from_organization"] == "Pasay Fire Volunteers"
    assert world["told"] == [{**accepted, "passed_on": []}]
    # The unit's own request shows the answer; nobody is told twice.
    assert world["shown"] == [
        ("accepted", "accepted", "BFP Pasay"), ("passed_on", "acknowledged", None),
    ]
    assert world["passed_on"] == []


async def test_an_on_scene_request_can_be_declined_with_a_reason(world: dict[str, Any]) -> None:
    db = _Db(items=[_item(), _item("declined", answer_note="H-074 is closer")])
    result = await _answer(db, _admin(), "declined", "H-074 is closer")
    assert result.status == "declined" and result.answer_note == "H-074 is closer"


async def test_each_kind_of_request_takes_its_own_answers(world: dict[str, Any]) -> None:
    for item, status in (
        (_item(), "accepted"), (_item(), "cancelled"), (_between(), "done"),
    ):
        with pytest.raises(BadRequestError) as raised:
            await _answer(_Db(items=[item]), _admin(hub=True), status)
        assert raised.value.error_code == "wrong_answer"
    for locked in ("accepted", "declined", "cancelled"):
        with pytest.raises(ConflictError):
            await _answer(
                _Db(items=[_between()], locked=locked), _admin(BFP, agency="bfp"), "accepted"
            )


async def test_who_answers_and_who_takes_back(world: dict[str, Any]) -> None:
    # The sender takes it back; it does not answer it, even as the central hub.
    db = _Db(items=[_between(), _between("cancelled")])
    assert (await _answer(db, _admin(), "cancelled")).status == "cancelled"
    with pytest.raises(ForbiddenError):
        await _answer(_Db(items=[_between()]), _admin(), "accepted")
    hub_asked = _between(organization_id=HUB, organization_name="Barangay 76 Zone 10")
    with pytest.raises(ForbiddenError):
        await _answer(
            _Db(items=[hub_asked]), _admin(HUB, agency="barangay", hub=True), "accepted"
        )
    # The ones asked do not take it back, and a third organization does neither.
    with pytest.raises(ForbiddenError):
        await _answer(_Db(items=[_between()]), _admin(BFP, agency="bfp"), "cancelled")
    for status in ("accepted", "cancelled"):
        with pytest.raises(ForbiddenError):
            await _answer(_Db(items=[_between()]), _admin(uuid4(), agency="police"), status)
    # The hub answers for an organization that cannot.
    db = _Db(items=[_between(), _between("accepted")])
    hub = _admin(HUB, agency="barangay", hub=True)
    assert (await _answer(db, hub, "accepted")).status == "accepted"
    # An organization turned off answers nothing.
    with pytest.raises(ForbiddenError):
        await _answer(
            _Db(items=[_between()]), _admin(BFP, agency="bfp", active=False), "accepted"
        )


# --------------------------------------------------------------------------- #
# Lists
# --------------------------------------------------------------------------- #
async def test_the_console_lists_both_directions(world: dict[str, Any]) -> None:
    db = _Db(lists=[[_between(), _item()]])
    rows = await field_requests.list_field_requests(
        user=_admin(), db=db, status_filter=None, area_id=AREA, limit=50,  # type: ignore[arg-type]
    )
    assert [r.to_organization_name for r in rows] == ["BFP Pasay", None]
    assert rows[1].passed_on == []
    (query, args), = db.statements
    assert "(f.organization_id = $2 or f.to_organization_id = $2)" in query
    assert args == (["sent", "acknowledged"], PASAY, AREA, 50)
    assert "a.is_practice is false" in query


async def test_the_hub_lists_every_organizations(world: dict[str, Any]) -> None:
    db = _Db(lists=[[]])
    await field_requests.list_field_requests(
        user=_admin(HUB, agency="barangay", hub=True), db=db,  # type: ignore[arg-type]
        status_filter=["sent"], area_id=None, limit=100,
    )
    (query, args), = db.statements
    assert "f.to_organization_id = $" not in query and args == (["sent"], 100)


async def test_phones_read_only_what_units_asked(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def visible(*args: Any) -> None:
        return None

    monkeypatch.setattr(field_requests, "_assert_visible", visible)
    responder = AuthenticatedUser(
        id=uuid4(), role="response_team", agency_type="fire_volunteer", primary_org_id=PASAY
    )
    loner = AuthenticatedUser(id=uuid4(), role="response_team", agency_type="bfp")
    for user in (responder, loner, _admin(HUB, agency="barangay", hub=True)):
        db = _Db(lists=[[]])
        await field_requests.list_incident_requests(
            incident_id=AREA, user=user, db=db,  # type: ignore[arg-type]
        )
        (query, _), = db.statements
        assert "f.to_organization_id is null" in query


async def test_the_nearest_working_water(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def visible(*args: Any) -> None:
        return None

    monkeypatch.setattr(field_requests, "_assert_visible", visible)
    row = {
        "source_type": "hydrant", "source_id": uuid4(), "name": "H-074", "distance_m": 120,
        "status": "operational", "checked_at": NOW,
        "checked_by_organization": "Malibay VFB",
    }
    found = await field_requests.nearest_water(
        incident_id=AREA, user=_admin(), db=_Db(items=[row]),  # type: ignore[arg-type]
    )
    assert found is not None and (found.name, found.distance_m) == ("H-074", 120)
    nothing = await field_requests.nearest_water(
        incident_id=AREA, user=_admin(), db=_Db(),  # type: ignore[arg-type]
    )
    assert nothing is None


# --------------------------------------------------------------------------- #
# Who hears it, and where it shows
# --------------------------------------------------------------------------- #
@pytest.fixture
def alerts(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[UUID], str, str]]:
    """What reached the inbox: to whom, title, body."""
    sent: list[tuple[list[UUID], str, str]] = []

    async def languages(db: Any, ids: list[UUID]) -> dict[UUID, str]:
        return {i: "en" for i in ids}

    async def inbox(
        db: Any, ids: list[UUID], type_: str, title: str, body: str, data: Any = None
    ) -> int:
        sent.append((list(ids), title, body))
        return len(ids)

    monkeypatch.setattr(incident_notify, "languages_of", languages)
    monkeypatch.setattr(incident_notify, "record_inbox", inbox)
    return sent


async def test_the_organization_asked_hears_who_asks(alerts: list[Any]) -> None:
    admin = uuid4()
    db = _Db(lists=[[{"id": admin}], []])
    assert await incident_notify.notify_field_request(db, _between()) == 1  # type: ignore[arg-type]
    (ids, title, body), = alerts
    assert ids == [admin] and title == "Water requested"
    assert body.startswith("Pasay Fire Volunteers asks for 2,000 L of water")
    assert db.statements[0][1] == (BFP,)


async def test_an_answer_reaches_the_admins_and_the_unit(alerts: list[Any]) -> None:
    admin, unit = uuid4(), uuid4()
    item = _between("accepted", passes_on=uuid4(), answer_note="water tender dispatched")
    db = _Db(lists=[[{"id": admin}], []], asker=unit)
    await incident_notify.notify_field_request_answered(db, item)  # type: ignore[arg-type]
    (ids, title, body), = alerts
    assert ids == [admin, unit] and title == "BFP Pasay accepted"
    assert body.endswith("Water tender dispatched.")
    # Only seen: the Admins hear it, the unit waits for an answer.
    alerts.clear()
    db = _Db(lists=[[{"id": admin}], []], asker=unit)
    await incident_notify.notify_field_request_answered(
        db, _between("acknowledged", passes_on=uuid4())  # type: ignore[arg-type]
    )
    assert [a[0] for a in alerts] == [[admin]]
    # Taken back: the ones who were asked hear it.
    alerts.clear()
    db = _Db(lists=[[{"id": admin}], []])
    await incident_notify.notify_field_request_answered(db, _between("cancelled"))  # type: ignore[arg-type]
    assert alerts[0][1] == "Request taken back" and db.statements[0][1] == (BFP,)


async def test_the_unit_hears_a_declined_request_and_who_was_asked(alerts: list[Any]) -> None:
    item = _item("declined", answer_note="use H-074")
    await incident_notify.notify_field_request_answered(_Db(lists=[[]]), item)  # type: ignore[arg-type]
    assert alerts[0][0] == [item["requested_by"]]
    assert alerts[0][2].endswith("Use H-074.")
    alerts.clear()
    await incident_notify.notify_field_request_passed_on(
        _Db(lists=[[]]), _item("acknowledged"), ["BFP Pasay"]  # type: ignore[arg-type]
    )
    assert alerts[0][1] == "Your Admin asked BFP Pasay"


def test_the_words_in_both_languages() -> None:
    where = {"kind": "water", "designation": "Near F. Victor Street"}
    for language in ("en", "tl"):
        for status in ("accepted", "declined", "acknowledged"):
            title, body = staff_copy.organization_request_answered(
                language, status=status, organization="BFP Pasay", **where,  # type: ignore[arg-type]
            )
            assert "BFP Pasay" in title and "F. Victor Street" in body
        title, body = staff_copy.field_request_passed_on(
            language, organizations=["A", "B", "C"], **where,  # type: ignore[arg-type]
        )
        assert "3" in title and "3" in body
        _, body = staff_copy.organization_request_taken_back(
            language, organization="Pasay Fire Volunteers", **where,  # type: ignore[arg-type]
        )
        assert "Pasay Fire Volunteers" in body
    _, body = staff_copy.field_request_answered("tl", status="declined", note=None, **where)
    assert body.startswith("Tinanggihan") and body.endswith(".")


@pytest.fixture
def channels(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    sent: list[tuple[str, dict[str, Any]]] = []

    async def broadcast(channel: str, message: dict[str, Any]) -> None:
        sent.append((channel, message))

    monkeypatch.setattr(events.manager, "broadcast", broadcast)
    return sent


async def test_a_request_between_organizations_shows_only_to_the_two(
    channels: list[tuple[str, dict[str, Any]]],
) -> None:
    item = {
        "id": "r1", "area_id": str(AREA), "status": "sent", "organization_id": str(PASAY),
        "to_organization_id": str(BFP), "is_practice": False,
    }
    await events.broadcast_field_request(item, "sent")
    assert [c for c, _ in channels] == [f"org:{PASAY}", f"org:{BFP}", "role:admin"]
    # Every console hears that something changed, never what.
    assert "request" not in channels[-1][1]
    channels.clear()
    # An on-scene one is on the incident's screens too, as before.
    await events.broadcast_field_request({**item, "to_organization_id": None}, "sent")
    assert [c for c, _ in channels] == [f"incident:{AREA}", f"org:{PASAY}", "role:admin"]
    channels.clear()
    # A practice request never reaches a real console.
    await events.broadcast_field_request({**item, "is_practice": True}, "sent")
    assert channels[-1][0] == "practice|role:admin"


def test_practice_admins_listen_to_their_own_feed() -> None:
    assert ws._heard_on("role:admin", _admin()) == "role:admin"
    assert ws._heard_on("role:admin", _admin(practice=True)) == "practice|role:admin"


# --------------------------------------------------------------------------- #
# Away from the console
# --------------------------------------------------------------------------- #
async def _switch(db: _Db, user: AuthenticatedUser, away: bool) -> Any:
    return await organizations.set_my_availability(
        payload=AvailabilityUpdate(away=away),
        request=None,  # type: ignore[arg-type]
        admin=user,
        db=db,  # type: ignore[arg-type]
    )


async def test_an_admin_goes_away_and_comes_back(
    monkeypatch: pytest.MonkeyPatch, channels: list[tuple[str, dict[str, Any]]]
) -> None:
    audits: list[str] = []

    async def audit(*args: Any, **kwargs: Any) -> None:
        audits.append(kwargs["action"])

    monkeypatch.setattr(organizations, "record_audit", audit)
    admin = _admin()
    gone = await _switch(_Db(organization={"away_since": None}), admin, True)
    assert gone.away_since == NOW and gone.organization_id == PASAY
    back = await _switch(_Db(organization={"away_since": NOW}), admin, False)
    assert back.away_since is None
    assert audits == ["organization.away", "organization.available"]
    assert [m["away_since"] for _, m in channels] == [NOW.isoformat(), None]
    # Pressing it twice keeps the first time, and says nothing again.
    db = _Db(organization={"away_since": NOW})
    assert (await _switch(db, admin, True)).away_since == NOW
    assert not db.ran("update public.organizations") and len(audits) == 2


async def test_only_an_organizations_own_admin_switches_it() -> None:
    with pytest.raises(ConflictError):
        await _switch(_Db(), _admin(None), True)
    with pytest.raises(NotFoundError):
        await _switch(_Db(), _admin(), True)


# --------------------------------------------------------------------------- #
# The migration
# --------------------------------------------------------------------------- #
def test_the_migration_only_adds() -> None:
    sql = " ".join(MIGRATION.read_text(encoding="utf-8").lower().split())
    for column in (
        "to_organization_id uuid", "passes_on uuid", "answer_note text",
        "away_since timestamptz", "smoke_colours text[]", "scene_signs text[]",
        "water_used jsonb", "backup_arrived jsonb", "report_ref text",
    ):
        assert f"add column if not exists {column}" in sql
    assert "'sent', 'acknowledged', 'accepted', 'declined', 'done', 'cancelled'" in sql
    for forbidden in ("drop table", "drop column", "delete from", "truncate"):
        assert forbidden not in sql
    # New tables are the backend's alone, and nobody calls the counters.
    assert "report_ref_counters enable row level security" in sql
    assert "from public, anon, authenticated" in sql
