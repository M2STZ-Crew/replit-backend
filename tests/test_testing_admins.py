"""Testing accounts for every role, Admins too (v1.12.66).

27 December 2026: "now we need a testing accounts in production ... it is only
for testing accounts only not including the real users". Citizens and crews were
kept apart already (v1.12.54, tests/test_practice_fires.py). What an Admin looks
after was not, so this pins:

- organizations carry the mark, and there is one central hub of each kind;
- a testing Admin has every right of its variant except to change the map, which
  is one for everybody; it still answers what testing Coordinators propose;
- applications, organizations, accounts, National IDs, strikes, requests, the
  action record and an organization's live channel keep to the Admin's kind;
- whoever a testing account makes is a testing account whose sign-in starts with
  "testing.";
- every sign-in chosen at Admin registration ends in a number.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.api import deps
from app.api.routes import (
    admin,
    affiliate_standing,
    affiliates,
    audit,
    equipment,
    field_requests,
    map_layer_requests,
    organizations,
    report_strikes,
    team,
    ws,
)
from app.core.exceptions import AppError, NotFoundError
from app.main import app
from app.realtime import events
from app.schemas.admin import AdminCreateUserRequest, VerificationApproveRequest
from app.schemas.affiliate import AffiliateReviewRequest
from app.schemas.auth import AuthenticatedUser
from app.schemas.field_request import OrganizationRequestCreate
from app.schemas.map_layer_request import MapLayerReviewRequest
from app.schemas.organization import AvailabilityUpdate
from app.services import access as A
from app.services import practice, staff_admin, staff_copy
from app.services import report_strikes as strikes
from app.services.responder_lifecycle import COORDINATOR, RESPONDER
from tests import test_admin_console_access as accounts
from tests import test_affiliation as applying
from tests import test_v1_12_53 as joining

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase/migrations/20261227090000_testing_organizations.sql"
OWN = UUID("77777777-7777-4777-8777-777777777777")
OTHER = UUID("88888888-8888-4888-8888-888888888888")
KINDS = pytest.mark.parametrize("testing", [True, False], ids=["testing", "real"])

# Every Admin there is: its organization's agency, and whether that is the hub.
VARIANTS = {
    "police": ("police", False),
    "medical": ("medical", False),
    "barangay": ("barangay", False),
    "fire_volunteer": ("fire_volunteer", False),
    "bfp": ("bfp", False),
    "central": ("barangay", True),
    "system": (None, False),
}


def _admin(variant: str = "central", *, testing: bool = True) -> AuthenticatedUser:
    agency, hub = VARIANTS[variant]
    return AuthenticatedUser(
        id=uuid4(),
        role="admin",
        is_practice=testing,
        primary_org_id=OWN if agency else None,
        org_name="Testing Central Hub" if agency else None,
        org_agency_type=agency,
        org_is_active=True if agency else None,
        org_is_central_hub=hub,
    )


class _Db:
    """Answers a statement by the words in it, and keeps every one."""

    def __init__(self, answers: dict[str, Any] | None = None) -> None:
        self.answers = answers or {}
        self.ran: list[tuple[str, tuple[Any, ...]]] = []

    def _answer(self, query: str, args: tuple[Any, ...], otherwise: Any) -> Any:
        q = " ".join(query.split())
        self.ran.append((q, args))
        return next((a for words, a in self.answers.items() if words in q), otherwise)

    async def fetch(self, query: str, *args: Any) -> Any:
        return self._answer(query, args, [])

    async def fetchrow(self, query: str, *args: Any) -> Any:
        return self._answer(query, args, None)

    async def fetchval(self, query: str, *args: Any) -> Any:
        return self._answer(query, args, None)

    async def execute(self, query: str, *args: Any) -> Any:
        return self._answer(query, args, "UPDATE 1")

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[_Db]:
        yield self

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        yield

    def sql(self) -> str:
        return "\n".join(q for q, _ in self.ran)


# --------------------------------------------------------------------------- #
# The database
# --------------------------------------------------------------------------- #
def _statements() -> list[str]:
    lines = MIGRATION.read_text("utf-8").splitlines()
    code = " ".join(" ".join(line for line in lines if not line.startswith("--")).split())
    return [s.strip() for s in code.lower().split(";") if s.strip()]


def test_the_migration_marks_organizations_and_deletes_nothing() -> None:
    first, *_ = _statements()
    assert first == (
        "alter table public.organizations add column if not exists is_practice "
        "boolean not null default false"
    )
    for statement in _statements():
        assert not re.search(r"\b(delete|truncate|drop (table|column)|insert)\b", statement)
    # It marks organizations, and changes nothing else about them.
    (update,) = [s for s in _statements() if s.startswith("update")]
    assert update.startswith("update public.organizations o set is_practice = true where")


def test_there_may_be_one_central_hub_of_each_kind() -> None:
    made, dropped = _statements()[-2:]
    assert made == (
        "create unique index if not exists organizations_one_central_hub_per_kind_idx "
        "on public.organizations (is_practice) where is_central_hub"
    )
    # Only then does the rule of one go, so there is never a moment without any.
    assert dropped == "drop index if exists public.organizations_one_central_hub_idx"


# --------------------------------------------------------------------------- #
# The predicates
# --------------------------------------------------------------------------- #
def test_the_predicates_are_literals_never_parameters() -> None:
    assert practice.org_kind_sql(True) == (
        "coalesce((to_jsonb(o) ->> 'is_practice')::boolean, false) is true"
    )
    assert practice.org_kind_sql(False, "x") == (
        "coalesce((to_jsonb(x) ->> 'is_practice')::boolean, false) is false"
    )
    assert practice.asked_by_kind_sql(True, "s.user_id") == (
        "coalesce((select ku.is_practice from public.users ku where ku.id = s.user_id), "
        "false) is true"
    )
    named = practice.application_kind_sql(False)
    assert r"coalesce(r.organization_name, '') ~* '^\s*testing\M'" in named
    assert "ku.id = r.requested_by and ku.is_practice" in named and named.endswith("is false")


@KINDS
async def test_an_organization_of_the_other_kind_is_not_found(testing: bool) -> None:
    user = _admin(testing=testing)
    want = practice.org_kind_sql(testing)
    found = _Db({"select exists": True})
    await practice.assert_same_kind_organization(found, OTHER, user)
    assert want in found.sql()
    with pytest.raises(NotFoundError):
        await practice.assert_same_kind_organization(_Db({"select exists": False}), OTHER, user)


async def test_nobody_is_kept_from_their_own_organization() -> None:
    db = _Db({"select exists": False})
    await practice.assert_same_kind_organization(db, OWN, _admin())
    assert not db.ran


# --------------------------------------------------------------------------- #
# What a testing Admin may do
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("variant", VARIANTS)
def test_a_testing_admin_has_all_of_its_variant_but_the_map(variant: str) -> None:
    real = A.admin_access(_admin(variant, testing=False))
    testing = A.admin_access(_admin(variant))
    assert real is not None and testing is not None
    assert testing.variant == real.variant and testing.act_agencies == real.act_agencies
    assert testing.permissions == real.permissions - A.CHANGES_THE_MAP
    assert not testing.can(A.MANAGE_MAP) and not testing.can(A.DELETE_WATER)
    # Whoever looks after the map answers what is proposed for it, testing too.
    assert testing.can(A.MAP_REQUESTS) is real.can(A.MAP_REQUESTS) is real.can(A.MANAGE_MAP)


def _calls(dependant: Any) -> Iterator[Any]:
    yield dependant.call
    for sub in dependant.dependencies:
        yield from _calls(sub)


def _guard(alias: Any) -> Any:
    return get_args(alias)[1].dependency


_MAP_GUARDS = {_guard(deps.MapManager), _guard(deps.WaterDeleter)}
_MAP_ROUTES = [
    (method, route.path)
    for route in app.routes
    if isinstance(route, APIRoute) and _MAP_GUARDS & set(_calls(route.dependant))
    for method in sorted(route.methods)
]


def test_every_way_to_change_the_map_is_guarded() -> None:
    changing = [
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/map/")
        for method in sorted(route.methods - {"GET", "HEAD"})
        # A crew's check on site: it changes nothing for a testing one (v1.12.60).
        if not route.path.endswith("/ground-truth")
    ]
    assert len(changing) >= 19
    assert sorted(changing) == sorted(_MAP_ROUTES)


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.mark.parametrize(("method", "path"), _MAP_ROUTES)
def test_a_testing_hub_changes_nothing_on_the_map(
    client: TestClient, method: str, path: str
) -> None:
    db = _Db()
    app.dependency_overrides[deps.get_current_user] = _admin
    app.dependency_overrides[deps.get_database] = lambda: db
    answer = client.request(method, re.sub(r"\{\w+\}", str(uuid4()), path))
    assert answer.status_code == 403, answer.text
    assert answer.json()["error"] == "practice_account"
    assert "look at the map" in answer.json()["message"]
    assert not db.ran


# --------------------------------------------------------------------------- #
# What it finds
# --------------------------------------------------------------------------- #
@KINDS
async def test_the_central_hub_reviews_applications_of_its_kind(testing: bool) -> None:
    hub, want = _admin(testing=testing), practice.application_kind_sql(testing)
    db = _Db()
    await affiliates.list_affiliate_requests(hub, db, None)  # type: ignore[arg-type]
    await affiliates.list_affiliate_requests(hub, db, "pending")  # type: ignore[arg-type]
    for call in (
        affiliates.certificate_link(uuid4(), hub, db, None),  # type: ignore[arg-type]
        affiliates.reject_affiliate_request(
            uuid4(), AffiliateReviewRequest(notes="No."),
            None, hub, db, None, None, None,  # type: ignore[arg-type]
        ),
        applying._accept(_as_applying(db), admin=hub),
    ):
        with pytest.raises(AppError):
            await call
    asked = [q for q, _ in db.ran if "public.affiliate_requests" in q]
    assert len(asked) >= 5
    assert "\n".join(asked).count(want) >= 5


def _as_applying(db: _Db) -> Any:
    db.id = uuid4()  # type: ignore[attr-defined]
    return db


class _Joining(applying._Db):
    """An application, and the mark its organization gets."""

    marked: UUID | None = None

    async def execute(self, query: str, *args: Any) -> str:
        if "update public.organizations set is_practice = true where id = $1" in query:
            self.marked = args[0]
            return "UPDATE 1"
        done = await super().execute(query, *args)
        if "is_practice = $8" in query:
            self.users[args[0]]["is_practice"] = args[7]
        return done


@KINDS
async def test_what_a_hub_accepts_is_of_its_kind(testing: bool) -> None:
    db = _Joining(organization_name="Testing Rescue Pasay")
    sign_in = applying._Auth(db)
    result = await applying._accept(db, sign_in, admin=_admin(testing=testing))
    ((org_id, _),) = db.orgs.items()
    assert db.marked == (org_id if testing else None)
    (made,) = [u for u in db.users.values() if u["role"] == "sub_admin"]
    assert made["is_practice"] is testing
    assert sign_in.created == [("testing." if testing else "") + applying.MADE]
    assert result.sign_in_address == sign_in.created[0]


@KINDS
async def test_it_looks_after_organizations_of_its_kind(testing: bool) -> None:
    hub, want = _admin(testing=testing), practice.org_kind_sql(testing)
    db = _Db({"select exists": False})
    await organizations.list_organizations(hub, db)  # type: ignore[arg-type]
    await equipment.list_equipment(hub, db, None)  # type: ignore[arg-type]
    for call in (
        organizations.list_org_personnel(OTHER, hub, db),  # type: ignore[arg-type]
        equipment.list_equipment(hub, db, OTHER),  # type: ignore[arg-type]
        affiliate_standing._locked(db, OTHER, hub),
        staff_admin._organization(db, hub, OTHER, COORDINATOR),  # type: ignore[arg-type]
        field_requests._organizations_to_ask(
            db,  # type: ignore[arg-type]
            OrganizationRequestCreate(
                area_id=uuid4(), kind="water", amount="2,000 L", to_organization_id=OTHER
            ),
            A.admin_access(hub),  # type: ignore[arg-type]
            testing,
        ),
        admin.create_user(
            AdminCreateUserRequest(
                email="someone@replit.com", password="Made-up-2026", role="admin",
                primary_org_id=OTHER,
            ),
            hub, db, None,  # type: ignore[arg-type]
        ),
    ):
        with pytest.raises(NotFoundError):
            await call
    assert len(db.ran) == 8
    for query, _ in db.ran:
        assert want in query, query


@KINDS
async def test_an_organizations_live_channel_is_for_admins_of_its_kind(testing: bool) -> None:
    hub = _admin(testing=testing)
    channel = f"org:{OTHER}"
    allowed = _Db({"select exists": True})
    assert await ws.authorize_channel(hub, channel, allowed)  # type: ignore[arg-type]
    assert practice.org_kind_sql(testing) in allowed.sql()
    refused = _Db({"select exists": False})
    assert not await ws.authorize_channel(hub, channel, refused)  # type: ignore[arg-type]
    assert not await ws.authorize_channel(hub, "org:nonsense", refused)  # type: ignore[arg-type]


@KINDS
async def test_away_is_told_to_admins_of_its_kind(
    monkeypatch: pytest.MonkeyPatch, testing: bool
) -> None:
    told: list[bool] = []

    async def note(_: dict[str, Any], kind: bool) -> None:
        told.append(kind)

    monkeypatch.setattr(events, "_note_to_admins", note)
    since = datetime.now(UTC)
    db = _Db({"from public.organizations": {"away_since": None}, "returning away_since": since})
    answer = await organizations.set_my_availability(
        AvailabilityUpdate(away=True), None, _admin("bfp", testing=testing), db  # type: ignore
    )
    assert answer.away_since == since
    assert told == [testing]


@KINDS
async def test_national_ids_are_reviewed_by_a_hub_of_their_kind(testing: bool) -> None:
    hub, want = _admin(testing=testing), practice.recipients_sql(testing)
    db = _Db()
    assert (await admin.list_waiting_verifications(hub, db)).items == []  # type: ignore[arg-type]
    with pytest.raises(NotFoundError):
        await admin.get_waiting_verification(uuid4(), hub, db, None)  # type: ignore[arg-type]
    with pytest.raises(NotFoundError):
        await admin.approve_verification(
            uuid4(), VerificationApproveRequest(philsys_result="verified"), hub, db, None  # type: ignore
        )
    assert len(db.ran) == 5 and all(want in q for q, _ in db.ran)
    # Not found means that nothing was decided about it either.
    assert "update public.user_verifications" not in db.sql()


@KINDS
async def test_strikes_are_a_testing_hubs_for_testing_citizens(testing: bool) -> None:
    hub, db = _admin(testing=testing), _Db({"select exists": False})
    assert await report_strikes.list_strikes(hub, db, "to_check") == []  # type: ignore[arg-type]
    with pytest.raises(AppError):
        await strikes.assert_markable(db, uuid4(), testing)
    assert practice.asked_by_kind_sql(testing, "s.user_id") in db.ran[0][0]
    assert practice.same_world_sql(testing, "a") in db.ran[1][0]
    for act in (
        strikes.check(db, strike_id=uuid4(), reviewer=hub, confirm=True, note=None),
        strikes.decide_appeal(db, strike_id=uuid4(), reviewer=hub, overturn=True, note=None),
    ):
        with pytest.raises(NotFoundError):
            await act
        assert practice.asked_by_kind_sql(testing, "user_id") in db.ran[-1][0]


@KINDS
async def test_the_action_record_goes_by_who_did_it(testing: bool) -> None:
    db = _Db()
    await audit.list_audit_logs(
        _admin(testing=testing), db, None, None, None, None, 100, 0  # type: ignore[arg-type]
    )
    ((query, _),) = db.ran
    assert (
        f"case when l.area_id is not null then {practice.same_world_sql(testing, 'a')} "
        f"else {practice.asked_by_kind_sql(testing, 'l.actor_user_id')} end"
    ) in query


# --------------------------------------------------------------------------- #
# Changes proposed for the map
# --------------------------------------------------------------------------- #
_PROPOSED = {
    "layer_type": "hydrant", "operation": "delete", "target_id": uuid4(),
    "proposed_data": "{}", "status": "pending",
}


@KINDS
async def test_a_testing_yes_changes_nothing_on_the_map(
    monkeypatch: pytest.MonkeyPatch, testing: bool
) -> None:
    applied: list[str] = []

    async def apply(_db: Any, _request: Any, _admin: Any, layer: str, *__: Any) -> UUID:
        applied.append(layer)
        return uuid4()

    async def tell(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(map_layer_requests, "apply_map_layer_request", apply)
    monkeypatch.setattr(map_layer_requests, "tell_requester", tell)
    monkeypatch.setattr(
        map_layer_requests.MapLayerRequestResponse, "model_validate", lambda row: row
    )
    db = _Db({"select layer_type::text": _PROPOSED, "set status = 'approved'": {}})
    fire = _admin("fire_volunteer", testing=testing)
    await map_layer_requests.approve_request(
        uuid4(), MapLayerReviewRequest(), None, fire, db  # type: ignore[arg-type]
    )
    asked, answered = (q for q, _ in db.ran)
    assert practice.asked_by_kind_sql(testing, "requested_by") in asked
    assert applied == ([] if testing else ["hydrant"])
    assert f"applied_at = {'null' if testing else 'now()'}," in answered


@KINDS
async def test_requests_for_the_map_are_answered_by_their_kind(testing: bool) -> None:
    want = practice.asked_by_kind_sql(testing, "requested_by")
    bfp, db = _admin("bfp", testing=testing), _Db()
    await map_layer_requests.list_requests(bfp, db, None)  # type: ignore[arg-type]
    await map_layer_requests.list_requests(bfp, db, "pending")  # type: ignore[arg-type]
    for answer in (
        map_layer_requests.approve_request(
            uuid4(), MapLayerReviewRequest(), None, bfp, db  # type: ignore[arg-type]
        ),
        map_layer_requests.reject_request(
            uuid4(), MapLayerReviewRequest(), bfp, db  # type: ignore[arg-type]
        ),
    ):
        with pytest.raises(AppError):
            await answer
    assert len(db.ran) >= 4
    for query, _ in db.ran[:4]:
        assert want in query, query


@pytest.mark.parametrize(
    ("language", "says"),
    [
        ("en", "This is a testing account, so nothing changed on the map. Thanks."),
        ("tl", "Testing account ito, kaya walang nagbago sa mapa. Thanks."),
    ],
)
def test_a_testing_coordinator_is_told_the_map_did_not_change(language: Any, says: str) -> None:
    def told(approved: bool, testing: bool) -> str:
        return staff_copy.map_request_decided(
            language, approved=approved, layer="hydrant", operation="create",
            notes="Thanks.", practice=testing,
        )[1]

    assert told(True, True) == says
    assert told(False, True) == told(False, False)
    assert told(True, False) != says


# --------------------------------------------------------------------------- #
# Whom it makes
# --------------------------------------------------------------------------- #
class _Accounts(accounts._AccountsDb):
    """The new account's mark, and which organizations and addresses were looked for."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.asked: list[str] = []
        self.testing: Any = None

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        self.asked.append(" ".join(query.split()))
        return await super().fetchrow(query, *args)

    async def execute(self, query: str, *args: Any) -> str:
        if "is_practice = $8" in query:
            self.testing = args[7]
        return await super().execute(query, *args)


@KINDS
async def test_an_admin_makes_coordinators_of_its_own_kind(testing: bool) -> None:
    db, sign_in = _Accounts(), accounts._Auth()
    police = _admin("police", testing=testing)
    await accounts._create(db, police, accounts._new_coordinator(), sign_in)
    lead = "testing." if testing else ""
    assert sign_in.created == [f"{lead}dvillareal.polcor@replit.com"]
    assert db.testing is testing
    assert any(practice.org_kind_sql(testing) in q for q in db.asked)
    # And the account it hands back is found among its own kind.
    assert practice.recipients_sql(testing) in db.asked[-1]


async def test_numbers_of_testing_and_real_sign_ins_run_apart() -> None:
    db = _Accounts(taken=["dvillareal.polcor@replit.com"])
    shown = await staff_admin.preview_address(
        db, _admin("police"), COORDINATOR,  # type: ignore[arg-type]
        first="Dante", last="Villareal", organization_id=None,
    )
    assert shown == "testing.dvillareal.polcor@replit.com"
    db.taken.append(shown)
    shown = await staff_admin.preview_address(
        db, _admin("police"), COORDINATOR,  # type: ignore[arg-type]
        first="Dante", last="Villareal", organization_id=None,
    )
    assert shown == "testing.dvillareal1.polcor@replit.com"


@KINDS
@pytest.mark.parametrize("kind", [COORDINATOR, RESPONDER], ids=["coordinators", "responders"])
async def test_it_lists_accounts_of_its_own_kind(kind: Any, testing: bool) -> None:
    db = _Db()
    hub = _admin(testing=testing)
    assert await staff_admin.everyone(db, hub, kind) == []  # type: ignore[arg-type]
    with pytest.raises(NotFoundError):
        await staff_admin.one(db, hub, uuid4(), kind)  # type: ignore[arg-type]
    for query, _ in db.ran:
        assert practice.recipients_sql(testing) in query


@KINDS
def test_a_coordinators_responders_are_of_its_own_kind(testing: bool) -> None:
    """A testing coordinator made real responders until v1.12.66."""
    coordinator = AuthenticatedUser(
        id=uuid4(), role="sub_admin", agency_type="fire_volunteer",
        primary_org_id=OWN, is_practice=testing,
    )
    assert team._in_scope(coordinator).endswith(f"and {practice.recipients_sql(testing)}")
    made = Path(team.__file__).read_text("utf-8")
    assert "is_practice = $8," in made and made.count("practice=user.is_practice") == 2


# --------------------------------------------------------------------------- #
# The sign-in an organization's Admin chooses
# --------------------------------------------------------------------------- #
class _Org(joining._Org):
    """An organization on the network, testing or real."""

    def __init__(self, testing: bool) -> None:
        super().__init__()
        self.testing = testing
        self.marked: Any = None
        self.looked_for: list[str] = []

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        row = await super().fetchrow(query, *args)
        return row and {**row, "is_practice": self.testing}

    async def fetchval(self, query: str, *args: Any) -> bool:
        if "lower(email) = lower($1)" in query:
            self.looked_for.append(args[0])
        return await super().fetchval(query, *args)

    async def execute(self, query: str, *args: Any) -> str:
        if "is_practice = $5" in query:
            self.marked = args[4]
        return await super().execute(query, *args)


@KINDS
def test_every_admins_sign_in_has_the_city_and_a_number(client: TestClient, testing: bool) -> None:
    org = _Org(testing)
    sign_in, _ = joining._admin_wire(org)
    lead = "testing." if testing else ""
    page = client.get(
        "/affiliates/admin-registration", params={"token": joining._link(org)}
    ).json()
    assert (page["lead"], page["suffix"]) == (lead, ".admin1@replit.com")
    assert "bfp-makati" in page["prefix_help"]

    asked = client.get(
        "/affiliates/admin-registration/check",
        params={"token": joining._link(org), "prefix": "bfp-makati"},
    )
    assert asked.json() == {"status": "available"}
    made = client.post(
        "/affiliates/admin-registration",
        json={"token": joining._link(org), "prefix": "bfp-makati"},
    )
    address = f"{lead}bfp-makati.admin1@replit.com"
    assert made.status_code == 201, made.text
    assert made.json()["email"] == address
    assert sign_in.created == [address]
    assert org.marked is testing
    assert set(org.looked_for) == {address}
