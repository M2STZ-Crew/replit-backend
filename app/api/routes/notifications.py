"""Neighborhood notification response endpoint (Phase 8, Section 3.5).

Lets a user record their Report/Ignore reply to a 100 m crowdsourced alert, or
answer its roll call (PRD v14 §4.2, §4.11, §17; Figma CIT-10B-D). Recording any
response stops further alerts for that (area, user): the worker in
``app.workers.neighborhood`` excludes recipients whose ``response`` is set.

The roll call (I am safe, I need help, Not in the area) is for a citizen the
alert reached, while the Area is live, and only ever from them saying so. An
answer stands once given: a later Report or Ignore does not take it back, and
only another roll-call answer replaces it. "I need help" keeps where the phone
was in ``help_requests`` and tells the team going to the fire (v1.12.55): its
Coordinator and units see who asked, where, and their number.

"Report" stands in the incident report as a neighbour who saw the fire, so it
counts only from a citizen who was asked, or who is as near as those who are
(v1.12.75). Testing accounts and real fires never meet.
"""

from __future__ import annotations

import json
from uuid import UUID

from asyncpg import Record
from fastapi import APIRouter

from app.api.deps import CurrentUser, DatabaseDep
from app.core.config import get_settings
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.db.session import Database
from app.realtime.events import broadcast_roll_call
from app.schemas.auth import AuthenticatedUser
from app.schemas.common import MessageResponse
from app.schemas.notification import (
    ROLL_CALL_ANSWERS,
    AlertAnswer,
    NotificationItem,
    NotificationRespondRequest,
    UnreadCount,
)
from app.services import notification_inbox
from app.services.incident import OFF_FEED_STATUSES
from app.services.incident_notify import notify_help_requested
from app.services.merging import goes_on_as
from app.services.practice import same_world_sql
from app.workers.neighborhood import NEIGHBORHOOD_RADIUS_M

log = get_logger(__name__)

router = APIRouter(prefix="/notifications", tags=["notifications"])


async def _alert_state(db: Database, area_id: UUID, user: AuthenticatedUser) -> Record:
    """The Area's status, this user's row for its alert, and whether they are as near
    as those it asks; 404 for no such Area."""
    row = await db.fetchrow(
        f"""
        select a.status::text as status,
               coalesce(n.alerts_sent, 0) as alerts_sent,
               n.response::text as response,
               n.responded_at,
               exists (
                   select 1 from public.users u
                    where u.id = $2
                      and u.location_updated_at > now() - make_interval(mins => $3::int)
                      and extensions.ST_DWithin(u.location, a.centroid, $4::double precision)
               ) as near
        from public.areas a
        left join public.neighborhood_notifications n
               on n.area_id = a.id and n.user_id = $2
        where a.id = $1 and {same_world_sql(user.is_practice)}
        """,
        area_id,
        user.id,
        get_settings().neighborhood_location_max_age_minutes,
        NEIGHBORHOOD_RADIUS_M,
    )
    if row is None:
        raise NotFoundError("Area not found.")
    return row


def _may_answer_roll_call(state: Record) -> bool:
    """The alert reached them, the Area is live, and they have not answered."""
    return (
        state["alerts_sent"] > 0
        and state["status"] not in OFF_FEED_STATUSES
        and state["response"] not in ROLL_CALL_ANSWERS
    )


async def _record_help(
    db: Database, payload: NotificationRespondRequest, user_id: UUID
) -> None:
    """Keep where the citizen is: the phone's own fix when it sent one, else
    the last location it sent if that is recent (the alert's own rule), else
    unknown. Asking again moves the pin and the time."""
    lat, lng, accuracy = payload.lat, payload.lng, payload.accuracy_m
    if lat is None or lng is None:
        last = await db.fetchrow(
            """
            select extensions.ST_Y(u.location::extensions.geometry) as lat,
                   extensions.ST_X(u.location::extensions.geometry) as lng
            from public.users u
            where u.id = $1
              and u.location is not null
              and u.location_updated_at > now() - make_interval(mins => $2::int)
            """,
            user_id,
            get_settings().neighborhood_location_max_age_minutes,
        )
        lat, lng, accuracy = (
            (last["lat"], last["lng"], None) if last else (None, None, None)
        )
    await db.execute(
        """
        insert into public.help_requests
            (area_id, user_id, lat, lng, accuracy_m, raised_at)
        values ($1, $2, $3, $4, $5, now())
        on conflict (area_id, user_id) do update
           set lat = excluded.lat,
               lng = excluded.lng,
               accuracy_m = excluded.accuracy_m,
               raised_at = excluded.raised_at
        """,
        payload.area_id,
        user_id,
        lat,
        lng,
        accuracy,
    )


@router.get("", response_model=list[NotificationItem], summary="List my notifications")
async def list_notifications(
    user: CurrentUser, db: DatabaseDep, limit: int = 100
) -> list[NotificationItem]:
    """The caller's in-app notification inbox, newest first."""
    rows = await notification_inbox.entries(db, user.id, min(max(limit, 1), 200))
    items: list[NotificationItem] = []
    for r in rows:
        data = dict(r)
        raw = data.get("data")
        data["data"] = json.loads(raw) if isinstance(raw, str) else (raw or {})
        items.append(NotificationItem.model_validate(data))
    return items


@router.get(
    "/unread-count", response_model=UnreadCount, summary="My unread notification count"
)
async def unread_count(user: CurrentUser, db: DatabaseDep) -> UnreadCount:
    """Count of the caller's unread notifications (for the bell badge)."""
    return UnreadCount(count=await notification_inbox.unread(db, user.id))


@router.post("/read-all", response_model=MessageResponse, summary="Mark all read")
async def mark_all_read(user: CurrentUser, db: DatabaseDep) -> MessageResponse:
    """Mark all of the caller's notifications as read."""
    await notification_inbox.mark_all_read(db, user.id)
    return MessageResponse(message="All notifications marked read.")


@router.post(
    "/{notification_id}/read", response_model=MessageResponse, summary="Mark one read"
)
async def mark_read(
    notification_id: UUID, user: CurrentUser, db: DatabaseDep
) -> MessageResponse:
    """Mark a single notification in the caller's list as read."""
    await notification_inbox.mark_read(db, user.id, notification_id)
    return MessageResponse(message="Notification marked read.")


@router.get(
    "/respond/{area_id}",
    response_model=AlertAnswer,
    summary="My answer to a neighborhood alert",
)
async def my_alert_answer(
    area_id: UUID, user: CurrentUser, db: DatabaseDep
) -> AlertAnswer:
    """What the caller answered, and which roll-call answers they may still give."""
    state = await _alert_state(db, await goes_on_as(db, area_id), user)
    may_answer = _may_answer_roll_call(state)
    return AlertAnswer(
        response=state["response"],
        responded_at=state["responded_at"],
        can_say_safe=may_answer,
        choices=list(ROLL_CALL_ANSWERS) if may_answer else [],
    )


@router.post(
    "/respond",
    response_model=MessageResponse,
    summary="Respond to a neighborhood alert (Report/Ignore, or the roll call)",
)
async def respond_to_alert(
    payload: NotificationRespondRequest, user: CurrentUser, db: DatabaseDep
) -> MessageResponse:
    """Record the caller's response; stops further alerts for this area.

    Upserts ``neighborhood_notifications`` on the ``(area_id, user_id)`` unique key,
    so Ignore is accepted whether or not the user was ever alerted: it only keeps
    later pushes away. Report is, too, from someone as near as those who are (they
    saw it before a tick reached them). The roll call is not: it answers an alert,
    so the alert must have reached them and the fire must still be live.
    """
    if user.role != "general_user":
        raise ForbiddenError("Only citizens near a fire are asked about it.")
    # A fire merged since the alert goes on as another: "I need help" is for that one.
    payload.area_id = await goes_on_as(db, payload.area_id)
    state = await _alert_state(db, payload.area_id, user)
    roll_call = payload.response in ROLL_CALL_ANSWERS
    if roll_call:
        if state["status"] in OFF_FEED_STATUSES:
            raise ConflictError("This fire is over, so there is nothing to answer.")
        if state["alerts_sent"] <= 0:
            raise ForbiddenError("Only citizens alerted about this fire can answer it.")
    elif payload.response == "report" and state["alerts_sent"] <= 0 and not state["near"]:
        raise ForbiddenError("Only people near this fire can say that they see it too.")

    # response::text: comparing to the enum's literals would fail on a database
    # without the migrations that added them, and Report and Ignore must keep
    # working. A roll-call answer stands against a later Report or Ignore; only
    # another roll-call answer replaces it.
    await db.execute(
        """
        insert into public.neighborhood_notifications
            (area_id, user_id, response, responded_at)
        values ($1, $2, $3::public.neighborhood_response, now())
        on conflict (area_id, user_id) do update
           set response = case
                   when public.neighborhood_notifications.response::text = any($4::text[])
                        and not excluded.response::text = any($4::text[])
                   then public.neighborhood_notifications.response
                   else excluded.response end,
               responded_at = case
                   when public.neighborhood_notifications.response::text = any($4::text[])
                        and not excluded.response::text = any($4::text[])
                   then public.neighborhood_notifications.responded_at
                   else excluded.responded_at end
        """,
        payload.area_id,
        user.id,
        payload.response,
        list(ROLL_CALL_ANSWERS),
    )
    if payload.response == "need_help":
        await _record_help(db, payload, user.id)
        try:
            await notify_help_requested(db, payload.area_id)
        except Exception:
            # The answer is kept and the team's screens show it; a failed push
            # must not tell the resident their call for help was lost.
            log.error("help_request_push_failed", area_id=str(payload.area_id), exc_info=True)
    if roll_call:
        await broadcast_roll_call(payload.area_id)
    log.info(
        "neighborhood_response_recorded",
        user_id=str(user.id),
        area_id=str(payload.area_id),
        response=payload.response,
    )
    return MessageResponse(message=f"Response '{payload.response}' recorded.")