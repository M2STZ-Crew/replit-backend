"""A coordinator's responder accounts (hermetic, v1.12.4).

What these pin:
- the address follows the account directory: first initial + full surname,
  the agency + ``res``, ``@replit.com`` (agency first since 6 Nov 2026);
  numbered after the surname when the same role already has that name, the
  first keeping the plain address;
- with the responder's own email, a link there sets the password and none is
  returned; an older app that sends none still gets a temporary one;
- a coordinator makes responders of their own agency and team only, and only a
  sub-admin can;
- the password is generated, strong, and returned once;
- deactivating bans the sign-in, releases a live response, stops pushes and
  keeps the account; a deactivated account is refused on every request.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.deps import (
    get_auth_client,
    get_current_user,
    get_database,
    get_email_client,
)
from app.core.exceptions import BadRequestError, UnauthorizedError
from app.main import app
from app.schemas.auth import AuthenticatedUser
from app.services import crews
from app.services.responder_accounts import (
    InvalidNameError,
    local_base,
    responder_email,
    responder_suffix,
    temporary_password,
)

ORG = uuid4()
FIRE = uuid4()


# --------------------------------------------------------------------------- #
# The address rule
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("agency", "email"),
    [
        ("fire_volunteer", "jdelacruz.firres@replit.com"),
        ("bfp", "jdelacruz.bfpres@replit.com"),
        ("police", "jdelacruz.polres@replit.com"),
        ("medical", "jdelacruz.medres@replit.com"),
        ("barangay", "jdelacruz.barres@replit.com"),
    ],
)
def test_the_address_is_initial_surname_agency_and_role(agency: str, email: str) -> None:
    assert responder_email("Juan", "Dela Cruz", agency, []) == email


def test_the_directory_examples() -> None:
    assert responder_email("Bhora", "Thitot", "police", []) == "bthitot.polres@replit.com"
    assert responder_email("Sakura", "Haruno", "medical", []) == "sharuno.medres@replit.com"
    assert responder_email("Lolo", "Donat", "barangay", []) == "ldonat.barres@replit.com"


def test_accents_spaces_and_case_are_flattened() -> None:
    assert local_base("Ñino", "Peña-Santos") == "npenasantos"
    assert local_base("  maria ", "DE LOS REYES") == "mdelosreyes"


def test_a_name_with_no_letters_is_refused() -> None:
    with pytest.raises(InvalidNameError):
        local_base("Juan", "123")


def test_the_first_keeps_the_plain_address_and_later_ones_are_numbered() -> None:
    taken = ["jmoral.barres@replit.com"]
    assert responder_email("Justine", "Moral", "barangay", taken) == (
        "jmoral1.barres@replit.com"
    )
    taken.append("jmoral1.barres@replit.com")
    assert responder_email("Jose", "Moral", "barangay", taken) == "jmoral2.barres@replit.com"


def test_numbers_count_only_the_same_role_and_name() -> None:
    taken = [
        "jmoral.barobs@replit.com",  # an observer, not a responder
        "jmoral.polres@replit.com",  # a police responder
        "jmorales.barres@replit.com",  # a different surname
    ]
    assert responder_email("Justine", "Moral", "barangay", taken) == (
        "jmoral.barres@replit.com"
    )


def test_numbers_run_on_rather_than_refill() -> None:
    # jmoral1 was removed; the next is still after the highest.
    taken = ["jmoral.barres@replit.com", "jmoral2.barres@replit.com"]
    assert responder_email("J", "Moral", "barangay", taken) == "jmoral3.barres@replit.com"


def test_no_responders_for_an_unknown_agency() -> None:
    with pytest.raises(ValueError):
        responder_suffix("coastguard")


def test_the_temporary_password_is_strong_and_readable() -> None:
    seen = {temporary_password() for _ in range(50)}
    assert len(seen) == 50
    for pw in seen:
        assert re.fullmatch(r"[A-Za-z2-9]{4}-[A-Za-z2-9]{4}-[A-Za-z2-9]{4}", pw)
        assert not set(pw) & set("0O1lI")
        assert any(c.isupper() for c in pw) and any(c.islower() for c in pw)
        assert any(c.isdigit() for c in pw)


# --------------------------------------------------------------------------- #
# The routes
# --------------------------------------------------------------------------- #
def _coordinator(agency: str = "barangay", role: str = "sub_admin") -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role=role, agency_type=agency, primary_org_id=ORG, phone_verified=True
    )


class _Conn:
    def __init__(self, db: _Db) -> None:
        self.db = db

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        return await self.db.fetchrow(query, *args)

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        return await self.db.fetch(query, *args)

    async def execute(self, query: str, *args: Any) -> str:
        return await self.db.execute(query, *args)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        yield


class _Db:
    """public.users and the audit log, as far as the team routes need them."""

    def __init__(self) -> None:
        self.users: dict[UUID, dict[str, Any]] = {}
        self.audit: list[str] = []
        self.roster: dict[UUID, str] = {}
        self.dispatches_released = 0
        self.tokens_off = 0

    def add(self, email: str, **cols: Any) -> UUID:
        uid = uuid4()
        self.users[uid] = {
            "id": uid,
            "email": email,
            "full_name": cols.get("full_name"),
            "mobile": None,
            "role": cols.get("role", "response_team"),
            "agency_type": cols.get("agency_type", "barangay"),
            "primary_org_id": cols.get("primary_org_id", ORG),
            "is_active": cols.get("is_active", True),
            "created_at": datetime.now(UTC),
            "deactivated_at": None,
            "responding": cols.get("responding", False),
            "personal_email": cols.get("personal_email"),
            "personal_email_verified": False,
            "last_vehicle": cols.get("last_vehicle"),
            "signed_in": cols.get("signed_in", False),
        }
        return uid

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[_Conn]:
        yield _Conn(self)

    def _row(self, u: dict[str, Any]) -> dict[str, Any]:
        return {k: u[k] for k in (
            "id", "full_name", "email", "mobile", "agency_type", "is_active",
            "created_at", "deactivated_at", "responding", "personal_email",
            "personal_email_verified", "last_vehicle", "signed_in",
        )} | {"title": self.roster.get(u["id"])}

    def _in_scope(self, u: dict[str, Any], agency: str, org: Any) -> bool:
        return (
            u["role"] == "response_team"
            and u["agency_type"] == agency
            and u["primary_org_id"] == org
        )

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        if "lower(email) like" in query:
            pattern = re.escape(args[0]).replace("%", ".*")
            return [
                {"email": u["email"]}
                for u in self.users.values()
                if re.fullmatch(pattern, u["email"].lower())
            ]
        if "from public.dispatch_logs d" in query and query.lstrip().startswith("select distinct"):
            return [{"area_id": FIRE}] if self.users[args[1]]["responding"] else []
        if "for no key update" in query:
            return [{"id": FIRE, "status": "en_route"}]
        if "update public.dispatch_logs" in query:
            self.users[args[1]]["responding"] = False
            self.dispatches_released += 1
            return [{"area_id": FIRE}]
        if "from public.areas a" in query:
            return []  # somebody else is still going
        agency, org = args[0], args[1]
        return [self._row(u) for u in self.users.values() if self._in_scope(u, agency, org)]

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        if query.lstrip().startswith("update public.users"):
            uid, agency, full_name, org, mobile, _by, personal, practice = args
            u = self.users[uid]
            u.update(
                role="response_team", agency_type=agency, full_name=full_name,
                primary_org_id=org, mobile=mobile, is_active=True,
                personal_email=personal, is_practice=practice,
            )
            return self._row(u)
        agency, org, uid = args
        u = self.users.get(uid)
        return self._row(u) if u and self._in_scope(u, agency, org) else None

    async def fetchval(self, query: str, *args: Any) -> Any:
        if "from public.organizations" in query:
            return "Barangay 76 Response Team"
        raise AssertionError(f"unexpected fetchval: {query[:80]}")

    async def execute(self, query: str, *args: Any) -> str:
        if "insert into public.audit_logs" in query:
            self.audit.extend(a for a in args if isinstance(a, str) and a.startswith("user."))
        elif "insert into public.org_roster" in query:
            _org, uid, title = args
            self.roster[uid] = title
        elif "device_tokens" in query:
            self.tokens_off += 1
        elif "set is_active = false" in query:
            self.users[args[0]]["is_active"] = False
            self.users[args[0]]["deactivated_at"] = datetime.now(UTC)
        elif "set is_active = true" in query:
            self.users[args[0]]["is_active"] = True
            self.users[args[0]]["deactivated_at"] = None
        return "OK"


class _Auth:
    """Supabase Auth's admin calls, recorded. Creating makes the profile row,
    as the handle_new_user trigger does."""

    def __init__(self, db: _Db) -> None:
        self.db = db
        self.created: list[tuple[str, str]] = []
        self.updates: list[tuple[str, dict[str, Any]]] = []
        self.deleted: list[str] = []
        self.race_on: str | None = None

    async def admin_create_user(self, *, email: str, password: str | None = None, **_: Any) -> Any:
        if email == self.race_on:
            self.race_on = None
            self.db.add(email, role="general_user")
            raise BadRequestError("A user with this email address has already been registered")
        assert password is not None
        self.created.append((email, password))
        uid = self.db.add(email, role="general_user", agency_type=None, primary_org_id=None)
        return {"id": str(uid)}

    async def admin_update_user(self, *, user_id: str, attributes: dict[str, Any]) -> Any:
        self.updates.append((user_id, attributes))
        return {}

    async def admin_delete_user(self, *, user_id: str) -> None:
        self.deleted.append(user_id)


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class _Email:
    """Brevo, recorded."""

    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.fail = fail

    async def send(self, *, to: str, subject: str, html: str, text: str | None = None) -> None:
        if self.fail:
            from app.core.exceptions import AppError

            raise AppError("Brevo is down")
        self.sent.append((to, subject, text or ""))


def _wire(
    user: AuthenticatedUser, db: _Db, auth: _Auth, email: _Email | None = None
) -> _Email:
    mail = email or _Email()
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_database] = lambda: db
    app.dependency_overrides[get_auth_client] = lambda: auth
    app.dependency_overrides[get_email_client] = lambda: mail
    return mail


def test_a_coordinator_creates_a_responder_of_their_agency_and_team(
    client: TestClient,
) -> None:
    db = _Db()
    db.add("ldonat.barres@replit.com", full_name="Lolo Donat")
    auth = _Auth(db)
    coordinator = _coordinator("barangay")
    _wire(coordinator, db, auth)

    resp = client.post(
        "/team/responders",
        json={"first_name": "Lito", "last_name": "Donat", "mobile": "0917 123 4567"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["email"] == "ldonat1.barres@replit.com", "the second Lito/Lolo Donat"
    assert body["temporary_password"] == auth.created[0][1]
    responder = body["responder"]
    assert responder["agency_type"] == "barangay" and responder["is_active"] is True
    assert responder["full_name"] == "Lito Donat"
    assert responder["mobile"] == "+639171234567"
    made = db.users[UUID(responder["id"])]
    assert made["role"] == "response_team" and made["primary_org_id"] == ORG
    assert db.audit == ["user.responder_created"]


def test_with_their_own_email_a_link_sets_the_password(client: TestClient) -> None:
    db = _Db()
    auth = _Auth(db)
    mail = _wire(_coordinator("fire_volunteer"), db, auth)

    resp = client.post(
        "/team/responders",
        json={
            "first_name": "Juan",
            "last_name": "Dela Cruz",
            "personal_email": "Juan.DelaCruz@Gmail.com",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["email"] == "jdelacruz.firres@replit.com"
    assert body["temporary_password"] is None
    assert body["personal_email"] == "juan.delacruz@gmail.com"
    assert body["invite_email_sent"] is True
    assert body["responder"]["personal_email"] == "juan.delacruz@gmail.com"
    (to, subject, text), = mail.sent
    assert to == "juan.delacruz@gmail.com"
    assert "Responder" in subject
    assert "jdelacruz.firres@replit.com" in text
    assert "/auth/staff/password-link?token=" in text


def test_a_replit_address_is_not_a_personal_email(client: TestClient) -> None:
    db = _Db()
    auth = _Auth(db)
    _wire(_coordinator("fire_volunteer"), db, auth)
    resp = client.post(
        "/team/responders",
        json={
            "first_name": "Juan",
            "last_name": "Dela Cruz",
            "personal_email": "someone.firres@replit.com",
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "not_personal"
    assert auth.created == []


def test_an_email_that_does_not_go_still_leaves_the_account(client: TestClient) -> None:
    db = _Db()
    auth = _Auth(db)
    _wire(_coordinator("fire_volunteer"), db, auth, _Email(fail=True))
    resp = client.post(
        "/team/responders",
        json={"first_name": "Juan", "last_name": "Dela Cruz", "personal_email": "j@x.ph"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["invite_email_sent"] is False
    assert "Forgot password" in body["detail"]


def test_what_they_do_on_the_team_is_kept(client: TestClient) -> None:
    # v1.12.57 (Figma COO-22b): "Position (optional)", on the roster.
    db = _Db()
    auth = _Auth(db)
    _wire(_coordinator("barangay"), db, auth)
    body = {"first_name": "D", "last_name": "Soriano", "personal_email": "d@example.com"}

    made = client.post("/team/responders", json={**body, "title": "  Driver "}).json()
    assert made["responder"]["title"] == "Driver"
    assert db.roster == {UUID(made["responder"]["id"]): "Driver"}

    # Without one nothing goes on the roster, as before.
    plain = client.post("/team/responders", json={**body, "first_name": "E", "title": " "})
    assert plain.status_code == 201
    assert plain.json()["responder"]["title"] is None
    assert len(db.roster) == 1


def test_the_roster_says_who_has_signed_in_and_what_they_last_drove(
    client: TestClient,
) -> None:
    db = _Db()
    db.add(
        "mbautista.barres@replit.com",
        full_name="M. Bautista",
        signed_in=True,
        last_vehicle="Tanker 1",
    )
    db.add("kramos.barres@replit.com", full_name="K. Ramos")
    _wire(_coordinator("barangay"), db, _Auth(db))

    rows = {r["full_name"]: r for r in client.get("/team/responders").json()}
    assert rows["M. Bautista"]["signed_in"] is True
    assert rows["M. Bautista"]["last_vehicle"] == "Tanker 1"
    assert rows["K. Ramos"]["signed_in"] is False
    assert rows["K. Ramos"]["last_vehicle"] is None


def test_a_race_for_the_address_takes_the_next_number(client: TestClient) -> None:
    db = _Db()
    auth = _Auth(db)
    auth.race_on = "bthitot.polres@replit.com"
    _wire(_coordinator("police"), db, auth)
    resp = client.post("/team/responders", json={"first_name": "Bhora", "last_name": "Thitot"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["email"] == "bthitot1.polres@replit.com"


def test_the_preview_shows_the_address_the_name_would_get(client: TestClient) -> None:
    db = _Db()
    db.add("sharuno.medres@replit.com", agency_type="medical")
    _wire(_coordinator("medical"), db, _Auth(db))
    resp = client.get(
        "/team/responders/email-preview",
        params={"first_name": "Sasuke", "last_name": "Haruno"},
    )
    assert resp.json() == {"email": "sharuno1.medres@replit.com"}


@pytest.mark.parametrize("role", ["response_team", "general_user", "admin"])
def test_only_a_sub_admin_makes_responders(client: TestClient, role: str) -> None:
    db = _Db()
    user = AuthenticatedUser(
        id=uuid4(),
        role=role,
        agency_type="fire_volunteer" if role == "response_team" else None,
        phone_verified=True,
    )
    _wire(user, db, _Auth(db))
    resp = client.post("/team/responders", json={"first_name": "A", "last_name": "B"})
    assert resp.status_code == 403
    assert not db.users


def test_the_roster_is_the_coordinator_s_own_team_and_agency(client: TestClient) -> None:
    db = _Db()
    mine = db.add("amine.barres@replit.com")
    db.add("bother.barres@replit.com", primary_org_id=uuid4())  # another team
    db.add("cpolice.polres@replit.com", agency_type="police")  # another agency
    db.add("dcaptain.corbar@replit.com", role="sub_admin")  # not a responder
    _wire(_coordinator("barangay"), db, _Auth(db))
    ids = [r["id"] for r in client.get("/team/responders").json()]
    assert ids == [str(mine)]


def test_another_team_s_responder_cannot_be_touched(client: TestClient) -> None:
    db = _Db()
    theirs = db.add("bother.barres@replit.com", primary_org_id=uuid4())
    auth = _Auth(db)
    _wire(_coordinator("barangay"), db, auth)
    for action in ("reset-password", "deactivate", "reactivate"):
        assert client.post(f"/team/responders/{theirs}/{action}").status_code == 404
    assert not auth.updates


def test_reset_password_gives_a_new_one_once(client: TestClient) -> None:
    db = _Db()
    rid = db.add("amine.barres@replit.com")
    auth = _Auth(db)
    _wire(_coordinator("barangay"), db, auth)
    resp = client.post(f"/team/responders/{rid}/reset-password")
    assert resp.status_code == 200, resp.text
    new = resp.json()["temporary_password"]
    assert auth.updates == [(str(rid), {"password": new})]


def test_deactivate_bans_releases_and_keeps_the_account(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[Any] = []
    monkeypatch.setattr(crews, "tell", lambda _db, left, **_: told.extend(left))
    db = _Db()
    rid = db.add("amine.barres@replit.com", responding=True)
    auth = _Auth(db)
    _wire(_coordinator("barangay"), db, auth)

    resp = client.post(f"/team/responders/{rid}/deactivate")
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_active"] is False
    assert auth.updates[0][1]["ban_duration"] != "none"
    # The fire they were going to goes on without them (tests/database/test_crews.py).
    assert db.audit == ["user.responder_deactivated"]
    assert told == [crews.Left(FIRE, open_again=False)]
    assert db.dispatches_released == 1 and db.tokens_off == 1
    assert rid in db.users, "kept, with its history"

    # A deactivated account gets no new password until it is reactivated.
    assert client.post(f"/team/responders/{rid}/reset-password").status_code == 409

    resp = client.post(f"/team/responders/{rid}/reactivate")
    assert resp.json()["is_active"] is True
    assert auth.updates[-1][1] == {"ban_duration": "none"}


async def test_a_deactivated_account_is_refused_on_every_request() -> None:
    from app.api import deps

    class _OneUser:
        async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
            assert "is_active" in query
            return {
                "id": uuid4(), "email": "x.barres@replit.com", "phone": None,
                "role": "response_team", "agency_type": "barangay",
                "verified_percent": 0, "badge": "yellow", "full_name": "X",
                "primary_org_id": None, "mobile": None, "date_of_birth": None,
                "gender": None, "phone_verified": False, "is_active": False,
            }

    class _Creds:
        credentials = "token"

    class _Req:
        class state:  # noqa: N801
            pass

    async def _claims(token: str, client: Any) -> dict[str, str]:
        return {"sub": str(uuid4())}

    original = deps.decode_access_token
    deps.decode_access_token = _claims  # type: ignore[assignment]
    try:
        with pytest.raises(UnauthorizedError, match="deactivated"):
            await deps.get_current_user(
                _Req(), _Creds(), _OneUser(), None  # type: ignore[arg-type]
            )
    finally:
        deps.decode_access_token = original  # type: ignore[assignment]
