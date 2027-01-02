"""A staff member's personal email (hermetic, 6 Nov 2026).

What these pin:
- a link's token says whose account, the address it went to, what it does and
  until when, and nothing else passes: not a changed signature, another
  purpose, or an old one;
- the emailed password link confirms the personal email, then opens the
  set-password page through a fresh recovery link, and does nothing for an
  account that no longer has that address or is turned off;
- the verify link confirms a personal email added from Profile;
- only coordinators and responders set one, never an @replit.com address, and
  a link to confirm it goes there;
- it takes their password (v1.12.74), and one that is confirmed stays until the new
  one is, and hears of it (tests/database/test_strangers.py has the rest).
"""

from __future__ import annotations

import base64
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_auth_client, get_current_user, get_database, get_email_client
from app.api.routes import staff_email
from app.integrations.supabase_auth import AuthError
from app.main import app
from app.schemas.auth import AuthenticatedUser
from app.services.staff_links import (
    LinkError,
    make_token,
    password_link,
    read_token,
    verify_link,
)

ADDRESS = "obryan.fircor@replit.com"
PERSONAL = "old.address@example.com"


# --------------------------------------------------------------------------- #
# The token
# --------------------------------------------------------------------------- #
def test_a_token_says_whose_account_and_where_it_went() -> None:
    uid = uuid4()
    token = make_token(uid, "Old.Address@Example.com", "password", timedelta(hours=1))
    assert read_token(token, "password") == (uid, PERSONAL)


def test_nothing_else_passes() -> None:
    uid = uuid4()
    token = make_token(uid, PERSONAL, "password", timedelta(hours=1))
    payload, sig = token.split(".")
    for bad in (f"{payload}.{sig[:-2]}xx", f"{payload}x.{sig}", "not-a-token", ""):
        with pytest.raises(LinkError):
            read_token(bad, "password")
    with pytest.raises(LinkError):
        read_token(token, "verify")
    old = make_token(uid, PERSONAL, "password", timedelta(hours=1), now=0)
    with pytest.raises(LinkError):
        read_token(old, "password")


# --------------------------------------------------------------------------- #
# The routes
# --------------------------------------------------------------------------- #
class _Db:
    def __init__(self, **user: Any) -> None:
        self.user: dict[str, Any] = {
            "email": ADDRESS,
            "personal_email": PERSONAL,
            "personal_email_verified_at": None,
            "is_active": True,
            **user,
        }
        self.updates: list[str] = []
        self.password = "$2a$10$of-the-day-it-was-sent"
        self.unreadable = False

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
        return dict(self.user)

    async def fetchval(self, query: str, *args: Any) -> str:
        assert "encrypted_password from auth.users" in query
        if self.unreadable:
            raise RuntimeError("permission denied for table users")
        return self.password

    async def execute(self, query: str, *args: Any) -> str:
        q = " ".join(query.split())
        self.updates.append(q)
        if "set personal_email_verified_at" in q:
            self.user["personal_email_verified_at"] = datetime.now(UTC)
        elif "set personal_email = $2, personal_email_verified_at = now()" in q:
            self.user["personal_email"] = args[1]
            self.user["personal_email_verified_at"] = datetime.now(UTC)
        elif "set personal_email = $2" in q:
            self.user["personal_email"] = args[1]
            self.user["personal_email_verified_at"] = None
        return "UPDATE 1"


class _Auth:
    def __init__(self) -> None:
        self.links: list[dict[str, Any]] = []
        self.signed_out: list[dict[str, Any]] = []

    async def sign_in_with_password(self, *, email: str, password: str) -> dict[str, Any]:
        if password != "right-password":
            raise AuthError("Invalid login credentials")
        return {"access_token": "of-the-check"}

    async def sign_out(self, **kwargs: Any) -> None:
        self.signed_out.append(kwargs)

    async def admin_generate_link(self, **kwargs: Any) -> dict[str, Any]:
        self.links.append(kwargs)
        return {"action_link": "https://auth.example.com/verify?token=fresh&type=recovery"}


class _Mail:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, **message: Any) -> None:
        self.sent.append(message)


@pytest.fixture
def client() -> Iterator[TestClient]:
    staff_email._last_verify.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _wire(db: _Db, auth: _Auth | None = None, mail: _Mail | None = None) -> None:
    app.dependency_overrides[get_database] = lambda: db
    app.dependency_overrides[get_auth_client] = lambda: auth or _Auth()
    app.dependency_overrides[get_email_client] = lambda: mail or _Mail()


def _path(link: str) -> str:
    return "/" + link.split("://", 1)[1].split("/", 1)[1]


async def test_the_password_link_confirms_then_opens_the_page(client: TestClient) -> None:
    db, auth = _Db(), _Auth()
    _wire(db, auth)
    uid = uuid4()
    link = await password_link(db, uid, PERSONAL, timedelta(days=3))
    says = base64.urlsafe_b64decode(link.split("token=")[1].split(".")[0] + "==").decode()
    assert '"m":"' in says and db.password not in says, "a mark of it, and no more"

    r = client.get(_path(link), follow_redirects=False)

    assert r.status_code == 303
    assert r.headers["location"].startswith("https://auth.example.com/verify")
    assert db.user["personal_email_verified_at"] is not None
    assert auth.links[0]["email"] == ADDRESS
    assert auth.links[0]["link_type"] == "recovery"
    assert auth.links[0]["redirect_to"].endswith("/auth/reset-password")


async def test_it_is_used_up_once_a_password_was_set(client: TestClient) -> None:
    """An old or forwarded email set it again, after its owner had (v1.12.75)."""
    db, auth = _Db(), _Auth()
    _wire(db, auth)
    link = await password_link(db, uuid4(), PERSONAL, timedelta(days=3))
    db.password = "$2a$10$their-own"
    r = client.get(_path(link), follow_redirects=False)
    assert r.status_code == 400 and "This link has been used" in r.text
    assert auth.links == [] and db.updates == []


async def test_a_link_without_a_mark_works_until_it_runs_out(client: TestClient) -> None:
    """Those sent before v1.12.75, and where the password's record can't be read."""
    db, auth = _Db(), _Auth()
    db.unreadable = True
    _wire(db, auth)
    link = await password_link(db, uuid4(), PERSONAL, timedelta(days=3))
    db.password, db.unreadable = "$2a$10$their-own", False
    assert client.get(_path(link), follow_redirects=False).status_code == 303


@pytest.mark.parametrize(
    "user", [{"personal_email": "someone.else@example.com"}, {"is_active": False}]
)
async def test_the_password_link_does_nothing_for_another_address_or_a_closed_account(
    client: TestClient, user: dict[str, Any]
) -> None:
    db, auth = _Db(**user), _Auth()
    _wire(db, auth)
    r = client.get(_path(await password_link(db, uuid4(), PERSONAL, timedelta(hours=1))))
    assert r.status_code == 400
    assert "This link has expired" in r.text
    assert auth.links == [] and db.updates == []


def test_the_verify_link_confirms_the_address(client: TestClient) -> None:
    db = _Db()
    _wire(db)
    r = client.get(_path(verify_link(uuid4(), PERSONAL)))
    assert r.status_code == 200
    assert "Your email is confirmed" in r.text
    assert db.user["personal_email_verified_at"] is not None


def _staff(role: str = "response_team") -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role=role, email=ADDRESS, agency_type="fire_volunteer",
        phone_verified=True,
    )


def _asks_for(email: str, password: str | None = "right-password") -> dict[str, Any]:
    return {"json": {"email": email, "current_password": password}}


def test_staff_set_their_own_and_a_link_goes_there(client: TestClient) -> None:
    db, mail, auth = _Db(personal_email=None), _Mail(), _Auth()
    _wire(db, auth, mail)
    user = _staff()
    app.dependency_overrides[get_current_user] = lambda: user

    r = client.put("/auth/me/personal-email", **_asks_for("New.Me@Example.com"))

    assert r.status_code == 200, r.text
    # The sign-in that checked the password is over again.
    assert auth.signed_out == [{"access_token": "of-the-check", "scope": "local"}]
    assert r.json()["message"] == "We sent a link to new.me@example.com. Open it to confirm."
    assert db.user["personal_email"] == "new.me@example.com"
    (sent,) = mail.sent
    assert sent["to"] == "new.me@example.com"
    assert "/auth/personal-email/verify?token=" in sent["text"]
    token = sent["text"].split("token=", 1)[1].split()[0]
    assert read_token(token, "verify") == (user.id, "new.me@example.com")


@pytest.mark.parametrize(
    ("password", "why"), [(None, "password_needed"), ("a-guess", "wrong_password")]
)
def test_it_takes_their_password(client: TestClient, password: str | None, why: str) -> None:
    db, mail = _Db(personal_email_verified_at=datetime.now(UTC)), _Mail()
    _wire(db, mail=mail)
    app.dependency_overrides[get_current_user] = _staff
    r = client.put("/auth/me/personal-email", **_asks_for("somebody.else@example.com", password))
    assert (r.status_code, r.json()["error"]) == (400, why)
    assert db.user["personal_email"] == PERSONAL and mail.sent == []


def test_a_confirmed_one_stays_until_the_new_one_is(client: TestClient) -> None:
    db, mail = _Db(personal_email_verified_at=datetime.now(UTC)), _Mail()
    _wire(db, mail=mail)
    app.dependency_overrides[get_current_user] = _staff
    r = client.put("/auth/me/personal-email", **_asks_for("new.me@example.com"))
    assert r.status_code == 200, r.text
    assert db.user["personal_email"] == PERSONAL and db.user["personal_email_verified_at"]

    link = next(w for w in mail.sent[0]["text"].split() if "/personal-email/verify?" in w)
    assert client.get(_path(link)).status_code == 200
    assert db.user["personal_email"] == "new.me@example.com"
    assert [m["to"] for m in mail.sent] == ["new.me@example.com", PERSONAL]
    assert "was changed" in mail.sent[1]["subject"] and ADDRESS in mail.sent[1]["text"]

    # Once more, and it stays; but not after yet another change.
    assert client.get(_path(link)).status_code == 200
    assert len(mail.sent) == 2
    db.user["personal_email"] = "a.third@example.com"
    assert client.get(_path(link)).status_code == 400


def test_the_wait_counts_for_the_account_whatever_the_address(client: TestClient) -> None:
    """A new address in each request skipped it: the day's emails were gone (v1.12.75)."""
    db, mail = _Db(personal_email=None), _Mail()
    _wire(db, mail=mail)
    user = _staff()
    app.dependency_overrides[get_current_user] = lambda: user
    assert client.put("/auth/me/personal-email", **_asks_for("one@example.com")).is_success
    # The same once more: the first email is on its way.
    assert client.put("/auth/me/personal-email", **_asks_for("one@example.com")).is_success
    r = client.put("/auth/me/personal-email", **_asks_for("two@example.com"))
    assert (r.status_code, r.json()["error"]) == (429, "email_link_cooldown")
    assert "one@example.com" in r.json()["message"]
    assert [m["to"] for m in mail.sent] == ["one@example.com"]
    assert db.user["personal_email"] == "one@example.com", "the one the link went to"


def test_ten_links_a_day_for_one_account(client: TestClient) -> None:
    db, mail = _Db(personal_email=None), _Mail()
    _wire(db, mail=mail)
    user = _staff()
    app.dependency_overrides[get_current_user] = lambda: user
    for n in range(12):
        staff_email._last_verify.clear()  # not the wait of a minute
        r = client.put("/auth/me/personal-email", **_asks_for(f"mine{n}@example.com"))
    assert (r.status_code, r.json()["error"]) == (429, "limit_reached")
    assert len(mail.sent) == 10 and db.user["personal_email"] == "mine9@example.com"


def test_a_confirmed_address_is_not_sent_again(client: TestClient) -> None:
    db, mail = _Db(personal_email_verified_at=datetime.now(UTC)), _Mail()
    _wire(db, mail=mail)
    app.dependency_overrides[get_current_user] = lambda: _staff("sub_admin")
    r = client.put("/auth/me/personal-email", json={"email": PERSONAL})
    assert r.json()["message"] == "That email is already confirmed."
    assert mail.sent == []


def test_not_a_replit_address_and_not_for_residents(client: TestClient) -> None:
    db = _Db()
    _wire(db)
    app.dependency_overrides[get_current_user] = lambda: _staff()
    r = client.put("/auth/me/personal-email", json={"email": "x.firres@replit.com"})
    assert r.status_code == 400 and r.json()["error"] == "not_personal"

    app.dependency_overrides[get_current_user] = lambda: _staff("general_user")
    r = client.put("/auth/me/personal-email", json={"email": "me@example.com"})
    assert r.status_code == 403
    assert db.updates == []


def test_me_carries_the_personal_email() -> None:
    fields = AuthenticatedUser.model_fields
    assert "personal_email" in fields and "personal_email_verified" in fields
