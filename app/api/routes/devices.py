"""Device-token (FCM) management endpoints (Phase 5).

One phone per account, as for signing in (v1.12.75): the one it was opened on before, in
a drawer or in a stranger's hands, went on ringing for it. A test endpoint exercises the
push path and auto-deactivates tokens FCM reports as unregistered.
"""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DatabaseDep, PushServiceDep
from app.core.exceptions import AppError, BadRequestError
from app.core.logging import get_logger
from app.integrations.fcm import (
    SoundCategory,
    fcm_failure_reason,
    fcm_status,
    sound_for_agency,
    token_versions,
)
from app.schemas.common import MessageResponse
from app.schemas.device import DeviceTokenCreate, DeviceTokenResponse
from app.services.citizen_copy import TEST_ALERT, languages_of
from app.services.push_tokens import retire_tokens

log = get_logger(__name__)

router = APIRouter(prefix="/devices", tags=["devices"])


@router.post(
    "",
    response_model=DeviceTokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register or refresh a device token",
)
async def register_device(
    payload: DeviceTokenCreate, user: CurrentUser, db: DatabaseDep
) -> DeviceTokenResponse:
    """Upsert the caller's FCM token (re-registering reassigns it to this user)."""
    async with db.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            """
            insert into public.device_tokens
                (user_id, fcm_token, platform, device_id, device_name, app_version, alerts_on,
                 is_active, last_used_at)
            values ($1, $2, $3::public.device_platform, $4, $5, $6, $7, true, now())
            on conflict (fcm_token) do update
               set user_id = $1, platform = $3::public.device_platform, device_id = $4,
                   device_name = $5, app_version = $6, alerts_on = $7, is_active = true,
                   last_used_at = now()
            returning id, fcm_token, platform, device_name, is_active, created_at
            """,
            user.id,
            payload.fcm_token,
            payload.platform,
            payload.device_id,
            payload.device_name,
            payload.app_version,
            payload.alerts_on,
        )
        await conn.execute(
            "update public.device_tokens set is_active = false "
            "where user_id = $1 and fcm_token <> $2 and is_active",
            user.id,
            payload.fcm_token,
        )
    assert row is not None
    log.info("device_registered", user_id=str(user.id), platform=payload.platform)
    return DeviceTokenResponse.model_validate(dict(row))


@router.get("", response_model=list[DeviceTokenResponse], summary="List my device tokens")
async def list_devices(user: CurrentUser, db: DatabaseDep) -> list[DeviceTokenResponse]:
    """List the caller's active device tokens."""
    rows = await db.fetch(
        """
        select id, fcm_token, platform, device_name, is_active, created_at
        from public.device_tokens
        where user_id = $1 and is_active
        order by last_used_at desc nulls last
        """,
        user.id,
    )
    return [DeviceTokenResponse.model_validate(dict(r)) for r in rows]


@router.delete(
    "/{token}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Unregister a device token",
)
async def unregister_device(token: str, user: CurrentUser, db: DatabaseDep) -> Response:
    """Take this phone off alerts. Only the phone itself knows its token, and it may be
    the account's that was signed in on it before (v1.12.75)."""
    await db.execute("delete from public.device_tokens where fcm_token = $1", token)
    log.info("device_unregistered", user_id=str(user.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/test", response_model=MessageResponse, summary="Send a test push to my devices")
async def send_test_push(
    user: CurrentUser, db: DatabaseDep, push: PushServiceDep
) -> MessageResponse:
    """Send a test notification to the caller's active tokens; deactivate dead ones."""
    # Say why nothing can be sent before counting devices: a server that cannot
    # reach FCM used to answer "sent to 0 device(s); 0 failed", which reads as
    # success and sends people looking for the fault on their phone.
    if not push.is_available:
        state = fcm_status()
        raise AppError(
            (
                "Push notifications are not set up on this server yet — its "
                "Firebase credentials are missing."
                if state == "unconfigured"
                else "Push notifications could not start on this server — its "
                "Firebase credentials did not load."
                + (f" {fcm_failure_reason()}" if fcm_failure_reason() else "")
            )
            + " Your phone is fine; an administrator needs to fix the server.",
            status_code=503,
            error_code=f"push_{state}",
        )
    rows = await db.fetch(
        "select fcm_token, app_version from public.device_tokens "
        "where user_id = $1 and is_active",
        user.id,
    )
    tokens = [r["fcm_token"] for r in rows]
    if not tokens:
        raise BadRequestError("No active device tokens registered.")
    # The person's own sound (v1.12.33: "No phone tone anywhere"): staff
    # their agency's recording, everyone else the citizen one.
    sound: SoundCategory = (
        sound_for_agency(user.agency_type)
        if user.role in ("sub_admin", "response_team")
        else "citizen"
    )
    title, body = TEST_ALERT[(await languages_of(db, [user.id])).get(user.id, "en")]
    result = await push.send_to_tokens(
        tokens=tokens,
        title=title,
        body=body,
        data={"type": "test"},
        sound=sound,
        # A second test replaces the first in the shade rather than stacking.
        tag="test-alert",
        versions=token_versions(rows),
    )
    await retire_tokens(db, result.invalid_tokens)
    log.info(
        "test_push_sent",
        user_id=str(user.id),
        success=result.success_count,
        failed=result.failure_count,
    )
    if result.success_count == 0:
        raise AppError(
            "The test alert could not reach this phone. Sign out and back in, then "
            "try again.",
            status_code=502,
            error_code="push_undelivered",
        )
    return MessageResponse(
        message=f"Sent to {result.success_count} device(s); {result.failure_count} failed."
    )