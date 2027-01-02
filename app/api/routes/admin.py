"""Admin-only endpoints (Section 6 RBAC): user management, KYC manual review, and
incident routing (v10 Section 2.6.2).

RBAC is enforced by permission-scoped Admin dependencies (app/api/deps.py,
app/services/access.py) on top of the DB authority triggers/RLS (defense in
depth): creating an account of any role is the system Admin's, National ID
review the central hub's. A testing Admin finds and makes testing accounts only,
and no other Admin finds those (v1.12.66).
"""

from __future__ import annotations

import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from app.api.deps import (
    AnyAccountAdmin,
    AuthClientDep,
    DatabaseDep,
    IdReviewer,
    StorageClientDep,
)
from app.core.config import get_settings
from app.core.exceptions import ExternalServiceError
from app.core.logging import get_logger
from app.db.session import Database
from app.integrations.supabase_storage import SupabaseStorageClient
from app.schemas.admin import (
    AdminCreateUserRequest,
    PendingVerification,
    VerificationApproveRequest,
    VerificationReviewRequest,
    WaitingVerification,
    WaitingVerifications,
)
from app.schemas.auth import AuthenticatedUser
from app.schemas.verification import VerificationResultResponse
from app.services import id_review
from app.services.national_id import BUCKET, notify_review_decided
from app.services.practice import assert_same_kind_organization

log = get_logger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])

_QR_FILENAME = "philsys-qr.jpg"


@router.post(
    "/users",
    response_model=AuthenticatedUser,
    status_code=status.HTTP_201_CREATED,
    summary="Admin: create a user with a role",
)
async def create_user(
    payload: AdminCreateUserRequest,
    admin: AnyAccountAdmin,
    db: DatabaseDep,
    auth: AuthClientDep,
) -> AuthenticatedUser:
    """Create a confirmed auth user (admin-only) and assign its role/agency/org."""
    if payload.primary_org_id is not None:
        await assert_same_kind_organization(db, payload.primary_org_id, admin)
    metadata = {"full_name": payload.full_name} if payload.full_name else None
    created = await auth.admin_create_user(
        email=str(payload.email),
        password=payload.password,
        email_confirm=True,
        user_metadata=metadata,
    )
    new_id = created.get("id") or (created.get("user") or {}).get("id")
    if not isinstance(new_id, str):
        raise ExternalServiceError("User created but no id was returned by Supabase Auth.")

    row = await db.fetchrow(
        """
        update public.users
           set role = $2::public.user_role,
               agency_type = $3::public.agency_type,
               full_name = coalesce($4, full_name),
               primary_org_id = $5,
               is_practice = $6
         where id = $1
         returning id, email, phone, role, agency_type, verified_percent, badge,
                   full_name, primary_org_id
        """,
        UUID(new_id),
        payload.role,
        payload.agency_type,
        payload.full_name,
        payload.primary_org_id,
        admin.is_practice,
    )
    if row is None:
        raise ExternalServiceError("User created but the profile row was not found.")

    log.info(
        "admin_created_user",
        admin_id=str(admin.id),
        new_user_id=new_id,
        role=payload.role,
        agency_type=payload.agency_type,
    )
    return AuthenticatedUser.model_validate(dict(row))


# The links open photos of an ID to whoever has them, so they don't last. The console
# asks again before they run out.
_LINKS_LAST_S = 15 * 60


async def _signed_url(storage: SupabaseStorageClient, path: str | None) -> str | None:
    if not path:
        return None
    return await storage.create_signed_url(bucket=BUCKET, path=path, expires_in=_LINKS_LAST_S)


@router.get(
    "/verifications",
    response_model=WaitingVerifications,
    summary="Admin: who waits for a manual review",
)
async def list_waiting_verifications(
    admin: IdReviewer,
    db: DatabaseDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WaitingVerifications:
    """A page of the list, the longest waiting first. Without the photos: each link is
    a question to Supabase, and they ran out while the reviewer worked (v1.12.75)."""
    total, rows = await id_review.waiting(
        db, practice=admin.is_practice, limit=limit, offset=offset
    )
    return WaitingVerifications(
        total=total, items=[WaitingVerification.model_validate(dict(r)) for r in rows]
    )


@router.get(
    "/verifications/{verification_id}",
    response_model=PendingVerification,
    summary="Admin: one verification to review, with links to its photos",
)
async def get_waiting_verification(
    verification_id: UUID, admin: IdReviewer, db: DatabaseDep, storage: StorageClientDep
) -> PendingVerification:
    """What one reviewer looks at. ``seen`` names it, for the decision."""
    row = await id_review.one(db, verification_id, practice=admin.is_practice)
    id_url, selfie_url, qr_url = await asyncio.gather(
        *(_signed_url(storage, row[path]) for path in ("id_path", "selfie_path", "qr_path"))
    )
    return PendingVerification(
        id=row["id"],
        user_id=row["user_id"],
        email=row["email"],
        full_name=row["full_name"],
        date_of_birth=row["date_of_birth"],
        type=row["type"],
        status=row["status"],
        provider=row["provider"],
        submitted_at=row["submitted_at"],
        seen=row["seen"],
        id_image_url=id_url,
        selfie_image_url=selfie_url,
        qr_image_url=qr_url,
        qr_download_url=f"{qr_url}&download={_QR_FILENAME}" if qr_url else None,
    )


async def _tell_resident(
    db: Database, user_id: UUID, *, approved: bool, notes: str | None = None
) -> None:
    """The citizen hears the decision on their phone; never fail the decision."""
    try:
        await notify_review_decided(db, user_id, approved=approved, notes=notes)
    except Exception:
        log.error("national_id_notify_failed", user_id=str(user_id), exc_info=True)


@router.post(
    "/verifications/{verification_id}/approve",
    response_model=VerificationResultResponse,
    summary="Admin: approve a verification (+50%)",
)
async def approve_verification(
    verification_id: UUID,
    payload: VerificationApproveRequest,
    admin: IdReviewer,
    db: DatabaseDep,
    storage: StorageClientDep,
) -> VerificationResultResponse:
    """Approve what the reviewer saw, awarding the National ID +50%."""
    person = await id_review.decide(
        db,
        storage,
        verification_id,
        practice=admin.is_practice,
        seen=payload.seen,
        reviewer=admin.id,
        percent=get_settings().id_verification_percent,
        notes=None,
        philsys_result=payload.philsys_result,
    )
    log.info("verification_approved", admin_id=str(admin.id), verification_id=str(verification_id))
    await _tell_resident(db, person["id"], approved=True)
    return VerificationResultResponse(
        verified=True,
        verified_percent=person["verified_percent"],
        badge=person["badge"],
        message="Verification approved (+50%).",
    )


@router.post(
    "/verifications/{verification_id}/reject",
    response_model=VerificationResultResponse,
    summary="Admin: reject a verification",
)
async def reject_verification(
    verification_id: UUID,
    payload: VerificationReviewRequest,
    admin: IdReviewer,
    db: DatabaseDep,
    storage: StorageClientDep,
) -> VerificationResultResponse:
    """Reject what the reviewer saw (awards nothing)."""
    person = await id_review.decide(
        db,
        storage,
        verification_id,
        practice=admin.is_practice,
        seen=payload.seen,
        reviewer=admin.id,
        percent=0,
        notes=payload.notes,
        philsys_result=payload.philsys_result,
    )
    log.info("verification_rejected", admin_id=str(admin.id), verification_id=str(verification_id))
    await _tell_resident(db, person["id"], approved=False, notes=payload.notes)
    return VerificationResultResponse(
        verified=False,
        verified_percent=person["verified_percent"],
        badge=person["badge"],
        message="Verification rejected.",
    )


# v11 removed Admin's manual routing (Section 2.6.2). The reporter's
# `selected_agencies` already carries the intent, so every agency a reporter
# asked for sees the Area on its own surface with its own Accept button, and
# Admin re-selecting the same list was busywork. Admin keeps an Accept of its
# own — `POST /incidents/{id}/accept` — as the safety net for an Area nobody
# else has picked up.