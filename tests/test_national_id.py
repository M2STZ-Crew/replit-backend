"""National ID review with PSA's PhilSys Check (hermetic).

What these pin:
- A submission carries the QR photo and the holder's consent, or nothing is kept.
- Only the central hub reviews, and approving needs PhilSys Check's "Verified".
- The resident is told why, and in which words.

What is decided about which photos, and that none stay, is
tests/database/test_national_id.py since v1.12.75.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.deps import get_current_user, get_database, get_storage_client
from app.core.exceptions import ExternalServiceError
from app.integrations.supabase_storage import SupabaseStorageClient
from app.main import app
from app.schemas.admin import VerificationApproveRequest, VerificationReviewRequest
from app.schemas.auth import AuthenticatedUser
from app.services import national_id

_ORG = uuid4()
_VERIFIED = {"philsys_result": "verified"}
_JPEG = ("photo.jpg", b"jpeg bytes", "image/jpeg")


def _hub_admin() -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role="admin", full_name="Hub Admin", primary_org_id=_ORG, org_name="Hub",
        org_agency_type="barangay", org_is_active=True, org_is_central_hub=True,
    )


def _other_admin() -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role="admin", full_name="BFP Admin", primary_org_id=_ORG, org_name="BFP",
        org_agency_type="bfp", org_is_active=True,
    )


def _citizen() -> AuthenticatedUser:
    return AuthenticatedUser(id=uuid4(), role="general_user", phone_verified=True)


class _Storage:
    """Records what reached Storage; ``failing`` makes the named call raise."""

    def __init__(self, failing: str | None = None) -> None:
        self.uploaded: list[tuple[str, str, str]] = []
        self.removed: list[tuple[str, str]] = []
        self.failing = failing

    async def upload(self, *, bucket: str, path: str, content: bytes, content_type: str) -> str:
        if self.failing == path.rsplit("/", 1)[-1]:
            raise ExternalServiceError("Storage rejected the upload.")
        self.uploaded.append((bucket, path, content_type))
        return path

    async def remove(self, *, bucket: str, path: str) -> None:
        if self.failing == "remove":
            raise ExternalServiceError("Storage delete error.")
        self.removed.append((bucket, path))

    async def create_signed_url(self, *, bucket: str, path: str, expires_in: int) -> str:
        assert expires_in <= 15 * 60
        return f"https://storage.test/{path}?token=signed"


class _Db:
    """One ID that waits for its review."""

    def __init__(self) -> None:
        self.user_id = uuid4()
        self.queries: list[str] = []
        self.args: list[tuple[Any, ...]] = []

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[_Db]:
        yield self

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        yield

    def _note(self, query: str, args: tuple[Any, ...]) -> str:
        q = " ".join(query.split())
        self.queries.append(q)
        self.args.append(args)
        return q

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        self._note(query, args)
        return []

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        q = self._note(query, args)
        if q.startswith("select uv.id"):
            assert "u.is_practice is false" in q
            return {
                "id": uuid4(), "user_id": self.user_id, "email": "r@example.test",
                "full_name": "Example Resident", "date_of_birth": None, "type": "national_id",
                "status": "manual_review", "provider": "manual", "seen": "these",
                "submitted_at": datetime.now(UTC), "id_path": "u/national_id",
                "selfie_path": "u/selfie", "qr_path": "u/national_id_qr",
            }
        if q.startswith("select status::text"):
            return None
        return {"verified_percent": 50, "badge": "light_green"}

    async def execute(self, query: str, *args: Any) -> str:
        self._note(query, args)
        return "INSERT 0 1"

    def write(self, starts: str) -> tuple[Any, ...]:
        return next(a for q, a in zip(self.queries, self.args, strict=True) if q.startswith(starts))


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _wire(user: AuthenticatedUser, db: _Db, storage: _Storage) -> None:
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_database] = lambda: db
    app.dependency_overrides[get_storage_client] = lambda: storage


def _submit(client: TestClient, *, qr: bool = True, consent: bool = True) -> Any:
    files = {"id_image": _JPEG, "selfie_image": _JPEG}
    if qr:
        files["qr_image"] = _JPEG
    return client.post(
        "/verification/national-id/manual",
        files=files,
        data={"philsys_consent": "true"} if consent else {},
    )


# --------------------------------------------------------------------------- #
# Submitting
# --------------------------------------------------------------------------- #
def test_a_submission_keeps_three_photos_and_the_consent(client: TestClient) -> None:
    user, db, storage = _citizen(), _Db(), _Storage()
    _wire(user, db, storage)
    assert _submit(client).status_code == 200
    metadata = json.loads(db.write("insert into public.user_verifications")[1])
    assert storage.uploaded == [
        ("national-ids", metadata[key], "image/jpeg")
        for key in ("id_path", "selfie_path", "qr_path")
    ]
    [folder] = {path.rsplit("/", 1)[0] for _, path, _ in storage.uploaded}
    assert folder.startswith(f"{user.id}/"), "a folder of this submission"
    assert datetime.fromisoformat(metadata["philsys_consent_at"])


def test_an_older_app_is_told_why_and_nothing_is_kept(client: TestClient) -> None:
    db, storage = _Db(), _Storage()
    _wire(_citizen(), db, storage)
    answer = _submit(client, qr=False, consent=False)
    assert answer.status_code == 400
    assert "Update RepLiT" in answer.json()["message"]
    assert storage.uploaded == [] and db.queries == []


def test_no_consent_no_upload(client: TestClient) -> None:
    db, storage = _Db(), _Storage()
    _wire(_citizen(), db, storage)
    answer = _submit(client, consent=False)
    assert answer.status_code == 400
    assert "PhilSys Check" in answer.json()["message"]
    assert storage.uploaded == [] and db.queries == []


def test_a_bad_qr_photo_stops_the_other_two_as_well(client: TestClient) -> None:
    db, storage = _Db(), _Storage()
    _wire(_citizen(), db, storage)
    answer = client.post(
        "/verification/national-id/manual",
        files={
            "id_image": _JPEG, "selfie_image": _JPEG,
            "qr_image": ("qr.gif", b"gif bytes", "image/gif"),
        },
        data={"philsys_consent": "true"},
    )
    assert answer.status_code == 400
    assert storage.uploaded == [] and db.queries == []


def test_an_upload_that_fails_halfway_leaves_nothing_behind(client: TestClient) -> None:
    user, db, storage = _citizen(), _Db(), _Storage(failing="national_id_qr")
    _wire(user, db, storage)
    assert _submit(client).status_code == 502
    assert {(bucket, path) for bucket, path, _ in storage.uploaded} <= set(storage.removed)
    assert len(storage.uploaded) == 2 and db.queries == []


def test_a_new_submission_clears_the_last_review(client: TestClient) -> None:
    db = _Db()
    _wire(_citizen(), db, _Storage())
    assert _submit(client).status_code == 200
    upsert = next(q for q in db.queries if q.startswith("insert into"))
    assert "- 'philsys_result'" in upsert and "review_notes = null" in upsert


# --------------------------------------------------------------------------- #
# Reviewing
# --------------------------------------------------------------------------- #
def test_the_reviewer_gets_the_qr_photo_and_a_file_to_upload(client: TestClient) -> None:
    db, storage = _Db(), _Storage()
    _wire(_hub_admin(), db, storage)
    item = client.get(f"/admin/verifications/{uuid4()}").json()
    assert item["qr_image_url"] == "https://storage.test/u/national_id_qr?token=signed"
    assert item["qr_download_url"] == f"{item['qr_image_url']}&download=philsys-qr.jpg"


def test_a_submission_without_a_qr_photo_has_no_download(client: TestClient) -> None:
    class NoQr(_Db):
        async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
            return {**(await super().fetchrow(query, *args) or {}), "qr_path": None}

    _wire(_hub_admin(), NoQr(), _Storage())
    item = client.get(f"/admin/verifications/{uuid4()}").json()
    assert item["qr_image_url"] is None and item["qr_download_url"] is None


@pytest.mark.parametrize("user", [_other_admin(), _citizen()], ids=["other_admin", "citizen"])
def test_only_the_hub_reviews(client: TestClient, user: AuthenticatedUser) -> None:
    db, storage = _Db(), _Storage()
    _wire(user, db, storage)
    case = uuid4()
    assert client.get("/admin/verifications").status_code == 403
    assert client.get(f"/admin/verifications/{case}").status_code == 403
    assert client.post(f"/admin/verifications/{case}/approve", json=_VERIFIED).status_code == 403
    assert client.post(f"/admin/verifications/{case}/reject", json={}).status_code == 403
    assert db.queries == [] and storage.removed == []


@pytest.mark.parametrize("body", [None, {}, {"philsys_result": "deactivated"}])
def test_approving_needs_philsys_checks_verified(client: TestClient, body: Any) -> None:
    db, storage = _Db(), _Storage()
    _wire(_hub_admin(), db, storage)
    answer = client.post(f"/admin/verifications/{uuid4()}/approve", json=body)
    assert answer.status_code == 422
    assert db.queries == [] and storage.removed == []


@pytest.mark.parametrize(
    ("status", "body", "gone"),
    [
        (200, {"message": "Successfully deleted"}, True),
        (404, {"message": "Not found"}, True),
        # What Storage really answers for a missing object.
        (400, {"statusCode": "404", "error": "not_found", "code": "NoSuchKey"}, True),
        (400, {"statusCode": "403", "error": "Unauthorized"}, False),
        (500, {"message": "Internal"}, False),
    ],
)
@pytest.mark.asyncio
async def test_a_photo_already_gone_is_not_an_error(
    status: int, body: dict[str, str], gone: bool
) -> None:
    """A reviewer retrying a decision finds the photos deleted; that must not stop them."""
    transport = httpx.MockTransport(lambda _request: httpx.Response(status, json=body))
    async with httpx.AsyncClient(transport=transport) as http:
        storage = SupabaseStorageClient(http)
        if gone:
            await storage.remove(bucket="national-ids", path="u/selfie")
        else:
            with pytest.raises(ExternalServiceError):
                await storage.remove(bucket="national-ids", path="u/selfie")


def test_the_review_schemas_take_only_what_philsys_check_says() -> None:
    assert VerificationApproveRequest(philsys_result="verified")
    assert VerificationReviewRequest(philsys_result="unreadable", notes="Retake it")
    with pytest.raises(ValidationError):
        VerificationReviewRequest.model_validate({"philsys_result": "verified"})


# --------------------------------------------------------------------------- #
# Telling the resident
# --------------------------------------------------------------------------- #
class _Push:
    sent: list[dict[str, Any]] = []
    invalid: list[str] = []

    async def send_to_tokens(self, **kwargs: Any) -> Any:
        _Push.sent.append(kwargs)
        return type("Result", (), {"invalid_tokens": _Push.invalid})()


@pytest.fixture
def phone(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[_Push]]:
    _Push.sent, _Push.invalid = [], []
    monkeypatch.setattr(national_id, "PushService", _Push)
    yield _Push


class _Tokens(_Db):
    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        self._note(query, args)
        return [{"fcm_token": "token-1"}]


@pytest.mark.asyncio
async def test_a_resident_asked_to_try_again_reads_why(phone: type[_Push]) -> None:
    db, user = _Tokens(), uuid4()
    reason = "Take the QR photo again, close up."
    assert await national_id.notify_review_decided(db, user, approved=False, notes=reason) == 1
    assert phone.sent[0]["body"] == reason
    assert phone.sent[0]["data"] == {"type": "national_id_reviewed"}
    assert any(q.startswith("insert into public.notifications") for q in db.queries)


@pytest.mark.asyncio
async def test_an_approved_resident_hears_their_photos_are_gone(phone: type[_Push]) -> None:
    await national_id.notify_review_decided(_Tokens(), uuid4(), approved=True)
    assert phone.sent[0]["title"] == "National ID verified"
    assert "deleted" in phone.sent[0]["body"]


@pytest.mark.asyncio
async def test_a_dead_device_token_is_retired(phone: type[_Push]) -> None:
    phone.invalid = ["token-1"]
    db = _Tokens()
    await national_id.notify_review_decided(db, uuid4(), approved=True)
    assert any(q.startswith("update public.device_tokens") for q in db.queries)
