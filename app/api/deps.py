"""Shared FastAPI dependencies (resources + authentication + RBAC).

Provides Annotated dependency aliases used across the API: the database pool, the
shared HTTP client, the authenticated current user, and role-gated variants.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, cast
from uuid import UUID

import httpx
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core import limits
from app.core.config import get_settings
from app.core.exceptions import (
    EmailNotVerifiedError,
    ForbiddenError,
    PhoneNotVerifiedError,
    UnauthorizedError,
)
from app.core.security import decode_access_token
from app.db.session import Database, database
from app.integrations.brevo_email import BrevoEmailClient
from app.integrations.deepseek_ai import DeepSeekClient
from app.integrations.didit_kyc import DiditKYCClient
from app.integrations.fcm import PushService
from app.integrations.semaphore_sms import SemaphoreClient
from app.integrations.supabase_auth import SupabaseAuthClient
from app.integrations.supabase_storage import SupabaseStorageClient
from app.schemas.auth import AuthenticatedUser
from app.services import access as console_access
from app.services.access import acting_agency, admin_access
from app.services.one_device import assert_newest_session


# --------------------------------------------------------------------------- #
# Resource dependencies
# --------------------------------------------------------------------------- #
async def get_database() -> Database:
    """Return the shared Database (asyncpg pool wrapper)."""
    return database


def get_http_client(request: Request) -> httpx.AsyncClient:
    """Return the shared httpx.AsyncClient created during app startup."""
    return cast(httpx.AsyncClient, request.app.state.http_client)


def get_auth_client(request: Request) -> SupabaseAuthClient:
    """Return a Supabase Auth (GoTrue) client bound to the shared HTTP client."""
    return SupabaseAuthClient(
        cast(httpx.AsyncClient, request.app.state.http_client), limits.client_ip(request)
    )


def get_storage_client(request: Request) -> SupabaseStorageClient:
    """Return a Supabase Storage client bound to the shared HTTP client."""
    return SupabaseStorageClient(cast(httpx.AsyncClient, request.app.state.http_client))


def get_didit_client(request: Request) -> DiditKYCClient:
    """Return a Didit.me KYC client bound to the shared HTTP client."""
    return DiditKYCClient(cast(httpx.AsyncClient, request.app.state.http_client))

def get_push_service() -> PushService:
    """Return the FCM push service (uses the app initialized at startup)."""
    return PushService()

def get_email_client() -> BrevoEmailClient:
    """Return a Brevo email client (uses SMTP settings)."""
    return BrevoEmailClient()

def get_semaphore_client(request: Request) -> SemaphoreClient:
    """Return a Semaphore SMS client bound to the shared HTTP client."""
    return SemaphoreClient(cast(httpx.AsyncClient, request.app.state.http_client))

def get_deepseek_client(request: Request) -> DeepSeekClient:
    """Return a DeepSeek summarization client bound to the shared HTTP client."""
    return DeepSeekClient(cast(httpx.AsyncClient, request.app.state.http_client))

DatabaseDep = Annotated[Database, Depends(get_database)]
HttpClientDep = Annotated[httpx.AsyncClient, Depends(get_http_client)]
AuthClientDep = Annotated[SupabaseAuthClient, Depends(get_auth_client)]
StorageClientDep = Annotated[SupabaseStorageClient, Depends(get_storage_client)]
DiditClientDep = Annotated[DiditKYCClient, Depends(get_didit_client)]
PushServiceDep = Annotated[PushService, Depends(get_push_service)]
EmailClientDep = Annotated[BrevoEmailClient, Depends(get_email_client)]
SemaphoreDep = Annotated[SemaphoreClient, Depends(get_semaphore_client)]
DeepSeekClientDep = Annotated[DeepSeekClient, Depends(get_deepseek_client)]

# --------------------------------------------------------------------------- #
# Authentication
# --------------------------------------------------------------------------- #
bearer_scheme = HTTPBearer(auto_error=False, description="Supabase access token")


async def get_access_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> str:
    """Return the raw Bearer access token, or 401 if absent."""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("Missing or malformed Authorization header.")
    return credentials.credentials


AccessTokenDep = Annotated[str, Depends(get_access_token)]

# What someone of a suspended or revoked organisation is told (v1.12.28).
ORGANIZATION_FROZEN = {
    "suspended": (
        "Your organization's RepLiT access is suspended. Ask the central hub "
        "why, and when it will be restored."
    ),
    "revoked": (
        "Your organization has been removed from RepLiT. Ask the central hub "
        "if you think this is a mistake."
    ),
}

# What a deactivated account is told — at sign-in, on a request, on the socket.
DEACTIVATED_MESSAGE = (
    "This account was turned off. Ask whoever manages your organization's accounts to "
    "turn it on again."
)


# The account and its organisation's attributes, which decide an Admin's
# access (app/services/access.py). is_central_hub is read through to_jsonb so
# the API keeps working on a database that has not had migration
# 20261023180000 yet: there it reads as false, and no organisation is the hub.
_ACCOUNT_SQL = """
    select u.id, u.email, u.phone, u.role, u.agency_type, u.verified_percent, u.badge,
           u.full_name, u.primary_org_id, u.mobile, u.date_of_birth, u.gender,
           u.phone_verified, u.is_active, u.language, u.personal_email,
           -- Read through to_jsonb, like the organisation's newer columns: a
           -- database without the column yet (migration 20261116090000) reads null.
           (to_jsonb(u) ->> 'deletion_requested_at')::timestamptz as deletion_requested_at,
           (u.personal_email_verified_at is not null) as personal_email_verified,
           exists (
               select 1 from public.user_verifications v
                where v.user_id = u.id
                  and v.type::text = 'email'
                  and v.status::text = 'verified'
           ) as email_verified,
           o.name as org_name, o.agency_type::text as org_agency_type,
           o.is_active as org_is_active,
           coalesce((to_jsonb(o) ->> 'is_central_hub')::boolean, false)
               as org_is_central_hub,
           coalesce(to_jsonb(o) ->> 'standing', 'active') as org_standing,
           -- Where it stands (migration 20261229090000); null before it.
           to_jsonb(o) ->> 'city' as org_city,
           -- Practice account (migration 20261214090000); false before it.
           coalesce((to_jsonb(u) ->> 'is_practice')::boolean, false) as is_practice
    from public.users u
    left join public.organizations o on o.id = u.primary_org_id
"""
CURRENT_USER_SQL = _ACCOUNT_SQL + "    where u.id = $1\n"
ACCOUNTS_SQL = _ACCOUNT_SQL + "    where u.id = any($1::uuid[])\n"


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: DatabaseDep,
    http_client: HttpClientDep,
) -> AuthenticatedUser:
    """Validate the Bearer token and load the authenticated user from the database."""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("Missing or malformed Authorization header.")

    claims = await decode_access_token(credentials.credentials, http_client)
    sub = claims.get("sub")
    if not isinstance(sub, str):
        raise UnauthorizedError("Token is missing the subject (sub) claim.")
    try:
        user_id = UUID(sub)
    except ValueError as exc:
        raise UnauthorizedError("Token subject is not a valid user id.") from exc

    row = await db.fetchrow(CURRENT_USER_SQL, user_id)
    if row is None:
        raise UnauthorizedError("Authenticated user has no profile record.")
    profile = dict(row)
    # A deactivated account (a coordinator turned it off) is refused on every
    # request, not only at the next sign-in: its token may still be valid.
    if profile.pop("is_active", True) is False:
        raise UnauthorizedError(DEACTIVATED_MESSAGE)
    # Asked to be deleted (v1.12.35): frozen until restored, or deleted after
    # 30 days. A token issued before the request may still be valid for up to
    # an hour; every request says so, and the app signs out and offers Restore.
    requested = profile.pop("deletion_requested_at", None)
    if requested is not None:
        from app.services.account_deletion import pending_error

        raise pending_error(requested)
    # A suspended or revoked organisation is frozen: nobody of it signs in
    # or acts (app/api/routes/affiliate_standing.py, v1.12.28).
    standing = profile.pop("org_standing", "active")
    if standing in ORGANIZATION_FROZEN:
        raise ForbiddenError(
            ORGANIZATION_FROZEN[standing], error_code=f"organization_{standing}"
        )
    # One phone per account: a session the account has since replaced with a
    # newer sign-in is refused (app/services/one_device.py).
    await assert_newest_session(db, user_id, claims.get("session_id"))
    user = AuthenticatedUser.model_validate({**profile, "session_id": claims.get("session_id")})
    request.state.actor_id = user.id
    request.state.actor_role = user.role
    request.state.actor_agency = acting_agency(user)
    return user


def phone_gate_applies(user: AuthenticatedUser) -> bool:
    """True when this account must verify a mobile number before using the app.

    Only citizens are gated. Staff accounts come from a reviewed affiliate
    application that an Admin approves, so they are vouched for another way —
    and no staff account has ever verified a phone, so gating them would lock
    out every coordinator and responder at once.

    Shared by the HTTP dependency and the WebSocket handshake, so the two cannot
    disagree about who is let in.
    """
    return (
        get_settings().require_citizen_phone_verification
        and user.role == "general_user"
        and not user.phone_verified
    )


def email_gate_applies(user: AuthenticatedUser) -> bool:
    """True when this citizen must confirm their email before using the app
    (v1.12.38: "Later" let an address nobody owns keep a working account).

    Citizens only, as with the phone: staff accounts are made by an Admin.
    Shared by the HTTP dependency and the WebSocket handshake.
    """
    return (
        get_settings().require_citizen_email_verification
        and user.role == "general_user"
        and not user.email_verified
    )


async def get_verified_user(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> AuthenticatedUser:
    """The current user, refused with 403 if they are a citizen yet to verify.

    This is what CurrentUser resolves to, so every route that takes CurrentUser
    is gated by default and a new citizen route cannot forget to be. The check
    reads users.phone_verified, which only a correct SMS code can set (via the
    recompute_user_verification trigger) — nothing a client sends, stores or
    edits in its token can change it.
    """
    if email_gate_applies(user):
        raise EmailNotVerifiedError(
            "Confirm your email before using your RepLiT account: open the link we "
            "emailed you, or ask for a new one.",
        )
    if phone_gate_applies(user):
        raise PhoneNotVerifiedError(
            "Verify your mobile number before using your RepLiT account. We will "
            "text you a code.",
        )
    return user


# Any authenticated account, verified or not. Only for the handful of routes an
# unverified citizen needs in order to become verified: reading their own
# profile, signing out, and requesting or checking the SMS code.
SessionUser = Annotated[AuthenticatedUser, Depends(get_current_user)]

# The default. Gated for citizens who have not yet verified their phone.
CurrentUser = Annotated[AuthenticatedUser, Depends(get_verified_user)]


# --------------------------------------------------------------------------- #
# Role-based access control
# --------------------------------------------------------------------------- #
def require_role(*roles: str) -> Callable[[AuthenticatedUser], Awaitable[AuthenticatedUser]]:
    """Build a dependency that requires the current user to hold one of ``roles``.

    Mirrors the database-layer RBAC (Section 6) at the FastAPI layer; raises 403 on
    mismatch.
    """
    allowed = set(roles)

    async def dependency(user: CurrentUser) -> AuthenticatedUser:
        if user.role not in allowed:
            raise ForbiddenError(
                "You do not have permission to perform this action.",
                details={"required_roles": sorted(allowed), "your_role": user.role},
            )
        return user

    return dependency


# Any Admin, of any organisation. Most routes that take it then narrow what the
# Admin may reach with app/services/access.py; those that need one specific
# capability use the aliases below instead.
AdminUser = Annotated[AuthenticatedUser, Depends(require_role("admin"))]


def require_admin_permission(
    permission: str, refusal: str
) -> Callable[[AuthenticatedUser], Awaitable[AuthenticatedUser]]:
    """Build a dependency for an Admin act only some Admins may do (ARBAC).

    ``refusal`` is what an Admin without it is told: who does this instead,
    so the console can show it as it is.
    """

    async def dependency(user: CurrentUser) -> AuthenticatedUser:
        access = admin_access(user)
        if access is None:
            raise ForbiddenError(
                "You do not have permission to perform this action.",
                details={"required_roles": ["admin"], "your_role": user.role},
            )
        if not access.can(permission):
            if user.is_practice and permission in console_access.CHANGES_THE_MAP:
                raise ForbiddenError(
                    "A testing account can look at the map, but not change it.",
                    error_code="practice_account",
                )
            raise ForbiddenError(
                refusal,
                details={"required_permission": permission, "variant": access.variant},
            )
        return user

    return dependency


AffiliateReviewer = Annotated[
    AuthenticatedUser,
    Depends(
        require_admin_permission(
            console_access.REVIEW_AFFILIATES,
            "Affiliate applications are reviewed by the central hub's Admins.",
        )
    ),
]
IdReviewer = Annotated[
    AuthenticatedUser,
    Depends(
        require_admin_permission(
            console_access.REVIEW_IDS,
            "National ID reviews are done by the central hub's Admins.",
        )
    ),
]
StrikeReviewer = Annotated[
    AuthenticatedUser,
    Depends(
        require_admin_permission(
            console_access.REVIEW_STRIKES,
            "Prank reports are reviewed by the central hub's Admins.",
        )
    ),
]
MapManager = Annotated[
    AuthenticatedUser,
    Depends(
        require_admin_permission(
            console_access.MANAGE_MAP,
            "Map layers are added and changed by Fire Volunteer, BFP and central hub Admins.",
        )
    ),
]
MapRequestReviewer = Annotated[
    AuthenticatedUser,
    Depends(
        require_admin_permission(
            console_access.MAP_REQUESTS,
            "Map changes are approved by Fire Volunteer, BFP and central hub Admins.",
        )
    ),
]
WaterDeleter = Annotated[
    AuthenticatedUser,
    Depends(
        require_admin_permission(
            console_access.DELETE_WATER,
            "Your organization's Admin account is not active, so it cannot delete "
            "water resources.",
        )
    ),
]
CoordinatorManager = Annotated[
    AuthenticatedUser,
    Depends(
        require_admin_permission(
            console_access.CREATE_COORDINATORS,
            "Your organization's Admin account is not active, so it cannot manage "
            "Coordinator accounts.",
        )
    ),
]
ResponderManager = Annotated[
    AuthenticatedUser,
    Depends(
        require_admin_permission(
            console_access.MANAGE_RESPONDERS,
            "Your organization's Admin account is not active, so it cannot manage "
            "Responder accounts.",
        )
    ),
]
AdminManager = Annotated[
    AuthenticatedUser,
    Depends(
        require_admin_permission(
            console_access.MANAGE_ADMINS,
            "Admin accounts are made and turned off by the central hub's Admins.",
        )
    ),
]
AnyAccountAdmin = Annotated[
    AuthenticatedUser,
    Depends(
        require_admin_permission(
            console_access.MANAGE_ANY_ACCOUNT,
            "Only the system administrator creates accounts of any role. An "
            "organization's Admin creates its own Coordinators under Accounts.",
        )
    ),
]

# Any sub-admin — a Fire Volunteer or BFP coordinator, or a police, medical or
# barangay one (the user calls them all coordinators). Responder accounts.
SubAdminUser = Annotated[AuthenticatedUser, Depends(require_role("sub_admin"))]
StaffUser = Annotated[
    AuthenticatedUser, Depends(require_role("admin", "sub_admin", "response_team"))
]