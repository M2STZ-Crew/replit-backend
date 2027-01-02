"""Admin accounts, which the central hub looks after (v1.12.75).

An organization sets up its first Admin itself, from the link it is emailed
when it is accepted (affiliate_admin.py). Here the central hub and the system
Admin make another one, or the first where that link ran out, send a password
link, and turn one off and on: an Admin who leaves, or whose password was
stolen, used to cost the whole organization its access, and the hub's own
could not be turned off at all.

Nobody turns off the account they are signed in with, so the hub always keeps
one. The rules are app/services/staff_admin.py's, as for Coordinators and
Responders.
"""

from __future__ import annotations

from typing import cast
from uuid import UUID

from fastapi import APIRouter, Request, status

from app.api.deps import AdminManager, AuthClientDep, DatabaseDep, EmailClientDep
from app.api.routes.password_reset import reset_page_url
from app.schemas.team import (
    AdminAccount,
    AdminAccountCreate,
    AdminAccountCreated,
    AdminAccountUpdate,
    AdminResponderLink,
    AdminResponderLinkSent,
    AdminResponderUpdate,
    ResponderEmailPreview,
)
from app.services import staff_admin
from app.services.responder_lifecycle import ADMIN

router = APIRouter(prefix="/admin/admins", tags=["admin"])


@router.get("", response_model=list[AdminAccount], summary="Every Admin (central hub)")
async def list_admins(admin: AdminManager, db: DatabaseDep) -> list[AdminAccount]:
    """Who can sign in first, then by name."""
    return cast(list[AdminAccount], await staff_admin.everyone(db, admin, ADMIN))


@router.get(
    "/email-preview",
    response_model=ResponderEmailPreview,
    summary="The address an organization's next Admin would get (central hub)",
)
async def preview_admin_email(
    admin: AdminManager, db: DatabaseDep, organization_id: UUID
) -> ResponderEmailPreview:
    return ResponderEmailPreview(
        email=await staff_admin.preview_admin_address(db, admin, organization_id)
    )


@router.post(
    "",
    response_model=AdminAccountCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create an Admin for an organization (central hub)",
)
async def create_admin(
    payload: AdminAccountCreate,
    request: Request,
    admin: AdminManager,
    db: DatabaseDep,
    auth: AuthClientDep,
    email_client: EmailClientDep,
) -> AdminAccountCreated:
    """The link to set a password goes to their own email."""
    made, sent, detail = await staff_admin.create(
        db, auth, email_client, request, admin, payload, ADMIN
    )
    return AdminAccountCreated(
        admin=cast(AdminAccount, made), invite_email_sent=sent, detail=detail
    )


@router.patch("/{user_id}", response_model=AdminAccount, summary="Edit an Admin (central hub)")
async def update_admin(
    user_id: UUID,
    payload: AdminAccountUpdate,
    request: Request,
    admin: AdminManager,
    db: DatabaseDep,
) -> AdminAccount:
    """Only what is sent changes; an empty mobile clears it."""
    changes = AdminResponderUpdate(**payload.model_dump(exclude_unset=True))
    return cast(
        AdminAccount, await staff_admin.update(db, request, admin, user_id, changes, ADMIN)
    )


@router.post(
    "/{user_id}/password-link",
    response_model=AdminResponderLinkSent,
    summary="Email an Admin a link to set a password (central hub)",
)
async def send_password_link(
    user_id: UUID,
    payload: AdminResponderLink,
    request: Request,
    admin: AdminManager,
    db: DatabaseDep,
    auth: AuthClientDep,
    email_client: EmailClientDep,
) -> AdminResponderLinkSent:
    """Their current password works until they set another from the link."""
    to = await staff_admin.send_link(
        db,
        auth,
        email_client,
        request,
        admin,
        user_id,
        payload,
        ADMIN,
        redirect_to=reset_page_url(),
    )
    return AdminResponderLinkSent(sent_to=to)


@router.post(
    "/{user_id}/deactivate",
    response_model=AdminAccount,
    summary="Turn off an Admin account (central hub)",
)
async def deactivate_admin(
    user_id: UUID, request: Request, admin: AdminManager, db: DatabaseDep, auth: AuthClientDep
) -> AdminAccount:
    """They are signed out at once. Nobody turns off their own."""
    return cast(
        AdminAccount, await staff_admin.deactivate(db, auth, request, admin, user_id, ADMIN)
    )


@router.post(
    "/{user_id}/reactivate",
    response_model=AdminAccount,
    summary="Turn an Admin account back on (central hub)",
)
async def reactivate_admin(
    user_id: UUID, request: Request, admin: AdminManager, db: DatabaseDep, auth: AuthClientDep
) -> AdminAccount:
    """Their old password works again."""
    return cast(
        AdminAccount, await staff_admin.reactivate(db, auth, request, admin, user_id, ADMIN)
    )
