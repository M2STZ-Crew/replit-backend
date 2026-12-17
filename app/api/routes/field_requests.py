"""On-scene requests and water readings (v1.12.56; PRD v13 §4.7).

A unit on scene, or a Coordinator of an organisation going to the fire, asks its
own organisation's Admins for water, equipment, or backup from another agency
(Figma RES-18, COO-20: "Goes to your Admin"). The Admin sees it on the console's
Requests page and answers Seen or Done; the asker hears the answer.

A water reading is how much water a source had left after a unit drew from it,
in 5% steps (Figma RES-11, "Used a hydrant?"). The CIAR's water record reads them.
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, status

from app.api.deps import AdminUser, DatabaseDep, StaffUser
from app.api.routes.incidents import _assert_visible, _load_status
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.db.session import Database
from app.realtime.events import broadcast_field_request, broadcast_water_reading
from app.schemas.auth import AuthenticatedUser
from app.schemas.field_request import (
    FieldRequestAnswer,
    FieldRequestCreate,
    FieldRequestItem,
    FieldRequestStatus,
    WaterReadingCreate,
    WaterReadingItem,
)
from app.services.access import admin_access
from app.services.audit import record_audit
from app.services.fire_type import ON_SCENE_STATUSES
from app.services.incident import is_coordinator, org_is_going
from app.services.incident_notify import (
    notify_field_request,
    notify_field_request_answered,
)
from app.services.practice import same_world_sql

log = get_logger(__name__)

router = APIRouter(tags=["field-requests"])

_ITEM_SQL = """
    select f.id, f.area_id, a.designation as area_designation,
           to_jsonb(a) ->> 'place_line' as place_line, a.is_practice,
           f.kind, f.amount, f.equipment, f.backup_agency::text as backup_agency,
           f.urgency, f.status, f.requested_by, ru.full_name as requested_by_name,
           ru.role::text as requested_by_role,
           f.organization_id, o.name as organization_name,
           f.answered_by, au.full_name as answered_by_name, f.answered_at, f.created_at
      from public.field_requests f
      join public.areas a on a.id = f.area_id
      left join public.users ru on ru.id = f.requested_by
      left join public.users au on au.id = f.answered_by
      left join public.organizations o on o.id = f.organization_id
"""

_READING_SQL = """
    select w.id, w.area_id, w.source_type, w.source_id, w.level_pct, w.note,
           w.recorded_by, u.full_name as recorded_by_name,
           o.name as organization_name, w.created_at
      from public.water_readings w
      left join public.users u on u.id = w.recorded_by
      left join public.organizations o on o.id = w.organization_id
"""

# A water source by its kind: the map layer's table.
_SOURCE_TABLE = {
    "hydrant": "public.hydrants",
    "cistern": "public.underground_cisterns",
    "body_of_water": "public.bodies_of_water",
}

# What an Admin may answer from each status.
_NEXT = {"sent": {"acknowledged", "done"}, "acknowledged": {"done"}}


async def _assert_on_scene_team(
    db: Database, incident_id: UUID, user: AuthenticatedUser, act: str
) -> None:
    """The asker is at the fire: a unit with an active dispatch to it, or a
    fire agency's Coordinator whose organisation is going (409 ``not_going``).
    An Admin passes requests on and does not send them (403)."""
    if user.role == "admin":
        raise ForbiddenError(
            "An Admin answers on-scene requests; units and Coordinators send them.",
            error_code="admin_answers",
        )
    if user.role == "sub_admin" and not is_coordinator(user):
        raise ForbiddenError(
            "Your agency takes part for situational awareness only, so it cannot "
            f"{act}. Fire Volunteer or BFP coordinators handle this.",
            error_code="observer",
        )
    if not await org_is_going(db, incident_id, user):
        raise ConflictError(
            f"Tap I am going first: only a team going to this fire can {act}.",
            error_code="not_going",
        )


async def _assert_went(db: Database, incident_id: UUID, user: AuthenticatedUser) -> None:
    """The unit, or the Coordinator's organisation, went to this fire: a
    dispatch that was not stood down before the end (409 ``not_going``)."""
    if user.role == "admin":
        raise ForbiddenError(
            "Units and Coordinators at the fire record water levels.",
            error_code="admin_answers",
        )
    went = await db.fetchval(
        """
        select exists (
            select 1 from public.dispatch_logs d
             where d.area_id = $1 and d.status in ('active', 'completed')
               and (d.responder_id = $2
                    or ($3::uuid is not null and $4 and d.organization_id = $3))
        )
        """,
        incident_id,
        user.id,
        user.primary_org_id,
        is_coordinator(user),
    )
    if not went:
        raise ConflictError(
            "Only a team that went to this fire can record its water.",
            error_code="not_going",
        )


async def _fetch_item(db: Database, request_id: UUID) -> dict[str, Any] | None:
    row = await db.fetchrow(f"{_ITEM_SQL} where f.id = $1", request_id)
    return dict(row) if row is not None else None


@router.post(
    "/incidents/{incident_id}/requests",
    response_model=FieldRequestItem,
    status_code=status.HTTP_201_CREATED,
    summary="Ask your Admin for water, equipment or backup (on scene)",
)
async def create_field_request(
    incident_id: UUID,
    payload: FieldRequestCreate,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> FieldRequestItem:
    """Send an on-scene request to the asker's own organisation's Admins.

    Open while the incident is on scene and once a unit has said what is
    burning (Figma: "Requests ... unlock once it is set"). The same request
    again within a minute, still unanswered, is refused (409 ``already_sent``),
    so a double tap sends one.
    """
    current = await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    await _assert_on_scene_team(db, incident_id, user, "send on-scene requests")
    if user.primary_org_id is None:
        raise ConflictError(
            "Your account belongs to no organization, so there is no Admin to ask.",
            error_code="no_organization",
        )
    if current != "arrived":
        raise ConflictError(
            "Requests open once a unit is on scene.", error_code="not_on_scene"
        )
    burning = await db.fetchval(
        "select to_jsonb(a) ->> 'fire_type' from public.areas a where a.id = $1",
        incident_id,
    )
    if burning is None:
        raise ConflictError(
            "Say what is burning first: requests unlock once the fire type is set.",
            error_code="fire_type_needed",
        )
    repeat = await db.fetchval(
        """
        select exists (
            select 1 from public.field_requests
             where area_id = $1 and requested_by = $2 and kind = $3
               and status = 'sent' and created_at > now() - interval '1 minute'
        )
        """,
        incident_id,
        user.id,
        payload.kind,
    )
    if repeat:
        raise ConflictError(
            "You just sent this request. Your Admin has it.", error_code="already_sent"
        )
    async with db.acquire() as conn, conn.transaction():
        request_id = await conn.fetchval(
            """
            insert into public.field_requests
                (area_id, kind, amount, equipment, backup_agency, urgency,
                 requested_by, organization_id)
            values ($1, $2, $3, $4, $5::public.agency_type, $6, $7, $8)
            returning id
            """,
            incident_id,
            payload.kind,
            payload.amount,
            payload.equipment,
            payload.backup_agency,
            payload.urgency,
            user.id,
            user.primary_org_id,
        )
        await record_audit(
            conn, request, user,
            action="field_request.create", entity_type="field_request",
            entity_id=request_id, area_id=incident_id,
            metadata={
                "kind": payload.kind,
                "urgency": payload.urgency,
                "amount": payload.amount,
                "equipment": payload.equipment,
                "backup_agency": payload.backup_agency,
            },
        )
    item = await _fetch_item(db, request_id)
    if item is None:  # pragma: no cover - just inserted
        raise NotFoundError("Request not found.")
    log.info("field_request_sent", request_id=str(request_id), kind=payload.kind)
    try:
        await notify_field_request(db, item)
    except Exception:
        log.error("field_request_notify_failed", request_id=str(request_id), exc_info=True)
    result = FieldRequestItem.model_validate(item)
    await broadcast_field_request(result.model_dump(mode="json"), "sent")
    return result


@router.get(
    "/incidents/{incident_id}/requests",
    response_model=list[FieldRequestItem],
    summary="On-scene requests for an incident (your organization's)",
)
async def list_incident_requests(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> list[FieldRequestItem]:
    """Newest first. An organisation's staff see its own requests; the system
    account and the central hub see every organisation's."""
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    access = admin_access(user)
    if access is not None and access.governs_all:
        rows = await db.fetch(
            f"{_ITEM_SQL} where f.area_id = $1 order by f.created_at desc", incident_id
        )
    elif user.primary_org_id is not None:
        rows = await db.fetch(
            f"{_ITEM_SQL} where f.area_id = $1 and f.organization_id = $2 "
            "order by f.created_at desc",
            incident_id,
            user.primary_org_id,
        )
    else:
        rows = await db.fetch(
            f"{_ITEM_SQL} where f.area_id = $1 and f.requested_by = $2 "
            "order by f.created_at desc",
            incident_id,
            user.id,
        )
    return [FieldRequestItem.model_validate(dict(r)) for r in rows]


@router.get(
    "/field-requests",
    response_model=list[FieldRequestItem],
    summary="Admin: on-scene requests to your organization",
)
async def list_field_requests(
    user: AdminUser,
    db: DatabaseDep,
    status_filter: Annotated[
        list[FieldRequestStatus] | None, Query(alias="status")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[FieldRequestItem]:
    """The console's Requests: open ones (sent, seen) unless ``status`` says
    otherwise, newest first, of the Admin's kind of fire (practice or real)."""
    access = admin_access(user)
    statuses = list(status_filter) if status_filter else ["sent", "acknowledged"]
    world = same_world_sql(user.is_practice, "a")
    if access is not None and access.governs_all:
        rows = await db.fetch(
            f"{_ITEM_SQL} where f.status = any($1::text[]) and {world} "
            "order by f.created_at desc limit $2",
            statuses,
            limit,
        )
    else:
        rows = await db.fetch(
            f"{_ITEM_SQL} where f.status = any($1::text[]) and {world} "
            "and f.organization_id = $2 order by f.created_at desc limit $3",
            statuses,
            user.primary_org_id,
            limit,
        )
    return [FieldRequestItem.model_validate(dict(r)) for r in rows]


@router.post(
    "/field-requests/{request_id}/answer",
    response_model=FieldRequestItem,
    summary="Admin: mark an on-scene request seen or done",
)
async def answer_field_request(
    request_id: UUID,
    payload: FieldRequestAnswer,
    request: Request,
    user: AdminUser,
    db: DatabaseDep,
) -> FieldRequestItem:
    """Seen (``acknowledged``) or ``done``; the asker hears it. Only the asker's
    organisation's Admins answer (and the system account and central hub)."""
    access = admin_access(user)
    item = await _fetch_item(db, request_id)
    if item is None or bool(item["is_practice"]) != bool(user.is_practice):
        raise NotFoundError("Request not found.")
    governs_all = access is not None and access.governs_all
    if not governs_all and (
        access is None
        or access.organization_id != item["organization_id"]
        or not access.permissions
    ):
        raise ForbiddenError(
            "Only the Admins of the organization that was asked can answer this request.",
            error_code="not_your_request",
        )
    async with db.acquire() as conn, conn.transaction():
        current = await conn.fetchval(
            "select status from public.field_requests where id = $1 for update",
            request_id,
        )
        if payload.status not in _NEXT.get(str(current), set()):
            raise ConflictError(
                "This request was already answered.", error_code="already_answered"
            )
        await conn.execute(
            """
            update public.field_requests
               set status = $2, answered_by = $3, answered_at = now()
             where id = $1
            """,
            request_id,
            payload.status,
            user.id,
        )
        await record_audit(
            conn, request, user,
            action="field_request.answer", entity_type="field_request",
            entity_id=request_id, area_id=item["area_id"],
            metadata={"before": current, "after": payload.status, "kind": item["kind"]},
        )
    answered = await _fetch_item(db, request_id)
    if answered is None:  # pragma: no cover - just updated
        raise NotFoundError("Request not found.")
    log.info("field_request_answered", request_id=str(request_id), status=payload.status)
    try:
        await notify_field_request_answered(db, answered)
    except Exception:
        log.error("field_request_answer_notify_failed", request_id=str(request_id), exc_info=True)
    result = FieldRequestItem.model_validate(answered)
    await broadcast_field_request(result.model_dump(mode="json"), payload.status)
    return result


@router.post(
    "/incidents/{incident_id}/water-readings",
    response_model=WaterReadingItem,
    status_code=status.HTTP_201_CREATED,
    summary="Record how much water a source had left after use",
)
async def create_water_reading(
    incident_id: UUID,
    payload: WaterReadingCreate,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> WaterReadingItem:
    """A unit or Coordinator that went to the fire records a water source's
    level after drawing from it, in 5% steps, from on scene until it closes."""
    current = await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    await _assert_went(db, incident_id, user)
    if current not in ON_SCENE_STATUSES:
        raise ConflictError(
            "Water levels are recorded once a unit is on scene.", error_code="not_on_scene"
        )
    table = _SOURCE_TABLE[payload.source_type]
    found = await db.fetchval(
        f"select exists (select 1 from {table} where id = $1)", payload.source_id
    )
    if not found:
        raise NotFoundError("That water source is not on the map.")
    note = " ".join(payload.note.split()) if payload.note else None
    async with db.acquire() as conn, conn.transaction():
        reading_id = await conn.fetchval(
            """
            insert into public.water_readings
                (area_id, source_type, source_id, level_pct, note, recorded_by,
                 organization_id)
            values ($1, $2, $3, $4, $5, $6, $7)
            returning id
            """,
            incident_id,
            payload.source_type,
            payload.source_id,
            payload.level_pct,
            note or None,
            user.id,
            user.primary_org_id,
        )
        await record_audit(
            conn, request, user,
            action="water_reading.create", entity_type="water_reading",
            entity_id=reading_id, area_id=incident_id,
            metadata={
                "source_type": payload.source_type,
                "source_id": str(payload.source_id),
                "level_pct": payload.level_pct,
            },
        )
    row = await db.fetchrow(f"{_READING_SQL} where w.id = $1", reading_id)
    if row is None:  # pragma: no cover - just inserted
        raise NotFoundError("Reading not found.")
    result = WaterReadingItem.model_validate(dict(row))
    await broadcast_water_reading(incident_id, result.model_dump(mode="json"))
    return result


@router.get(
    "/incidents/{incident_id}/water-readings",
    response_model=list[WaterReadingItem],
    summary="Water levels recorded at an incident",
)
async def list_water_readings(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> list[WaterReadingItem]:
    """Newest first: every organisation that sees the incident reads them."""
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    rows = await db.fetch(
        f"{_READING_SQL} where w.area_id = $1 order by w.created_at desc", incident_id
    )
    return [WaterReadingItem.model_validate(dict(r)) for r in rows]
