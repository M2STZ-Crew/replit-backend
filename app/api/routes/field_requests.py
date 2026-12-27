"""On-scene requests, requests between organisations, and water readings
(v1.12.56, v1.12.57; PRD v13 §4.6.3, §4.7).

A unit on scene, or a Coordinator of an organisation going to the fire, asks its
own organisation's Admins for water, equipment, or backup from another agency
(Figma RES-18, COO-20: "Goes to your Admin"). The Admin sees it on the console's
Requests page and answers Seen, Done or Declined; the asker hears the answer.

An Admin may ask another organisation's Admins for the same (ADM-41 to 44), on
its own or to pass an on-scene request on. They accept, decline or acknowledge
it, and both the Admin and the unit that needed it hear. Declining a request
never declines the incident. Backup is asked of the agency's organizations in
the fire's city and the ones around it (v1.12.69).

Asking for backup, either way, alerts the neighbouring cities' stations of that
agency, if the fire asked for it (app/services/alert_reach.py).

A water reading says whether a source worked when a unit drew from it (Figma
RES-11, "Used a hydrant?"; percentages before v1.12.60). The CIAR's water record
reads them, and a fire team's answer is a check of that hydrant or fire tank.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, status

from app.api.deps import AdminUser, DatabaseDep, StaffUser
from app.api.routes.incidents import _assert_visible, _load_status
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.core.logging import get_logger
from app.db.session import Database
from app.realtime.events import broadcast_field_request, broadcast_water_reading
from app.schemas.auth import AuthenticatedUser
from app.schemas.field_request import (
    FieldRequestAnswer,
    FieldRequestCreate,
    FieldRequestItem,
    FieldRequestStatus,
    NearestWater,
    OrganizationRequestCreate,
    WaterReadingCreate,
    WaterReadingItem,
)
from app.services import fire_broadcast
from app.services.access import FIRE_AGENCIES, AdminAccess, admin_access
from app.services.alert_reach import NEIGHBOURS, city_sql, near_enough
from app.services.audit import record_audit
from app.services.fire_type import ON_SCENE_STATUSES
from app.services.incident import (
    OFF_FEED_STATUSES,
    assert_admin_routed,
    is_coordinator,
    org_is_going,
)
from app.services.incident_notify import (
    alert_more_stations,
    notify_field_request,
    notify_field_request_answered,
    notify_field_request_passed_on,
)
from app.services.org_standing import not_frozen_sql
from app.services.practice import org_kind_sql, recipients_sql, same_world_sql
from app.services.water_names import hydrant_code_sql, hydrant_place_sql
from app.services.water_status import CHECKED_SOURCES, checks_water, save_check, status_sql

log = get_logger(__name__)

router = APIRouter(tags=["field-requests"])

_ITEM_SQL = """
    select f.id, f.area_id, a.designation as area_designation,
           to_jsonb(a) ->> 'place_line' as place_line, a.status::text as area_status,
           to_jsonb(a) ->> 'fire_type' as fire_type,
           to_jsonb(a) ->> 'fire_subtype' as fire_subtype, a.is_practice,
           f.kind, f.amount, f.equipment, f.backup_agency::text as backup_agency,
           f.urgency, f.status, f.requested_by, ru.full_name as requested_by_name,
           ru.role::text as requested_by_role,
           coalesce(
               (select min(d.arrived_at) from public.dispatch_logs d
                 where d.area_id = f.area_id and d.responder_id = f.requested_by),
               (select min(d.arrived_at) from public.dispatch_logs d
                 where d.area_id = f.area_id and d.organization_id = f.organization_id)
           ) as on_scene_since,
           f.organization_id, o.name as organization_name,
           o.agency_type::text as organization_agency,
           f.to_organization_id, t.name as to_organization_name,
           t.agency_type::text as to_organization_agency,
           f.passes_on, bu.full_name as on_behalf_of_name,
           (select jsonb_agg(jsonb_build_object(
                       'id', p.id, 'organization_id', p.to_organization_id,
                       'organization_name', po.name, 'status', p.status,
                       'answer_note', p.answer_note, 'answered_at', p.answered_at,
                       'created_at', p.created_at) order by p.created_at)
              from public.field_requests p
              join public.organizations po on po.id = p.to_organization_id
             where p.passes_on = f.id) as passed_on,
           f.answered_by, au.full_name as answered_by_name, f.answered_at,
           f.answer_note, f.created_at
      from public.field_requests f
      join public.areas a on a.id = f.area_id
      left join public.users ru on ru.id = f.requested_by
      left join public.users au on au.id = f.answered_by
      left join public.organizations o on o.id = f.organization_id
      left join public.organizations t on t.id = f.to_organization_id
      left join public.field_requests b on b.id = f.passes_on
      left join public.users bu on bu.id = b.requested_by
"""

_READING_SQL = """
    select w.id, w.area_id, w.source_type, w.source_id,
           coalesce(w.worked, w.level_pct > 0) as worked, w.note,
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

# What may follow each status: an on-scene request, which the sender's own
# Admins answer, and one from another organisation, which its Admins may also
# take back.
_NEXT = {
    "sent": {"acknowledged", "done", "declined"},
    "acknowledged": {"done", "declined"},
}
_NEXT_BETWEEN = {
    "sent": {"acknowledged", "accepted", "declined", "cancelled"},
    "acknowledged": {"accepted", "declined", "cancelled"},
}

# Another organisation is asked for help while a fire is being handled.
_LIVE_STATUSES = frozenset({"verified", "en_route", "arrived"})

# How far away a water source is still worth naming.
_NEAR_WATER_M = 2000


def _item_of(row: Any) -> dict[str, Any]:
    """A row of [_ITEM_SQL], with who it was passed on to read as a list."""
    data = dict(row)
    passed_on = data.get("passed_on")
    data["passed_on"] = json.loads(passed_on) if isinstance(passed_on, str) else passed_on or []
    return data


async def _best_effort(alert: Awaitable[Any], request_id: UUID) -> None:
    """An alert that fails is logged: the request itself is saved."""
    try:
        await alert
    except Exception:
        log.error("field_request_notify_failed", request_id=str(request_id), exc_info=True)


def _backup_agencies(agency: str | None) -> list[str]:
    """Whom a request for backup from ``agency`` means: both fire services for
    "Firefighter"."""
    return list(FIRE_AGENCIES) if agency in FIRE_AGENCIES else [str(agency)]


def _alert_backup(db: Database, area_id: UUID, agency: str | None) -> None:
    """The neighbouring cities' stations of that agency join in, after the answer."""
    fire_broadcast.spawn(
        alert_more_stations(
            db, area_id, NEIGHBOURS, "backup", agencies=_backup_agencies(agency)
        )
    )


async def _show(item: dict[str, Any], event: str) -> FieldRequestItem:
    """Send the request to the screens that show it, and return it as the API does."""
    result = FieldRequestItem.model_validate(item)
    await broadcast_field_request(result.model_dump(mode="json"), event)
    return result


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
            "Units and Coordinators at the fire record the water used.",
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
    return _item_of(row) if row is not None else None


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
    await _best_effort(notify_field_request(db, item), request_id)
    if payload.kind == "backup":
        _alert_backup(db, incident_id, payload.backup_agency)
    return await _show(item, "sent")


@router.get(
    "/incidents/{incident_id}/requests",
    response_model=list[FieldRequestItem],
    summary="On-scene requests for an incident (your organization's)",
)
async def list_incident_requests(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> list[FieldRequestItem]:
    """Newest first: what units asked their own Admins. An organisation's staff
    see its own; the system account and the central hub every organisation's.

    What an Admin asked another organisation is not listed: it is in
    ``passed_on`` of the on-scene request it came from.
    """
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    access = admin_access(user)
    if access is not None and access.governs_all:
        rows = await db.fetch(
            f"{_ITEM_SQL} where f.area_id = $1 and f.to_organization_id is null "
            "order by f.created_at desc",
            incident_id,
        )
    elif user.primary_org_id is not None:
        rows = await db.fetch(
            f"{_ITEM_SQL} where f.area_id = $1 and f.to_organization_id is null "
            "and f.organization_id = $2 order by f.created_at desc",
            incident_id,
            user.primary_org_id,
        )
    else:
        rows = await db.fetch(
            f"{_ITEM_SQL} where f.area_id = $1 and f.to_organization_id is null "
            "and f.requested_by = $2 order by f.created_at desc",
            incident_id,
            user.id,
        )
    return [FieldRequestItem.model_validate(_item_of(r)) for r in rows]


@router.get(
    "/field-requests",
    response_model=list[FieldRequestItem],
    summary="Admin: requests to and from your organization",
)
async def list_field_requests(
    user: AdminUser,
    db: DatabaseDep,
    status_filter: Annotated[
        list[FieldRequestStatus] | None, Query(alias="status")
    ] = None,
    area_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[FieldRequestItem]:
    """The console's Requests: open ones (sent, seen) unless ``status`` says
    otherwise, newest first, of the Admin's kind of fire (practice or real).

    An organisation's Admin reads what its people asked on scene, what other
    organisations ask it, and what it asked them; the system account and the
    central hub read every organisation's. ``area_id`` keeps to one incident.
    """
    access = admin_access(user)
    params: list[Any] = [list(status_filter) if status_filter else ["sent", "acknowledged"]]
    conditions = ["f.status = any($1::text[])", same_world_sql(user.is_practice, "a")]
    if access is None or not access.governs_all:
        params.append(user.primary_org_id)
        mine = len(params)
        conditions.append(f"(f.organization_id = ${mine} or f.to_organization_id = ${mine})")
    if area_id is not None:
        params.append(area_id)
        conditions.append(f"f.area_id = ${len(params)}")
    params.append(limit)
    rows = await db.fetch(
        f"{_ITEM_SQL} where {' and '.join(conditions)} "
        f"order by f.created_at desc limit ${len(params)}",
        *params,
    )
    return [FieldRequestItem.model_validate(_item_of(r)) for r in rows]


def _can_answer_sql(practice: bool) -> str:
    """SQL predicate: the organisation ``o`` works, and has an Admin of the same
    kind (practice or real) who would read a request."""
    return (
        "o.is_active and exists (select 1 from public.users u "
        "where u.role = 'admin' and u.primary_org_id = o.id and u.is_active "
        f"and {not_frozen_sql('u')} and {recipients_sql(practice, 'u')})"
    )


async def _organizations_to_ask(
    db: Database, payload: OrganizationRequestCreate, access: AdminAccess, practice: bool
) -> list[dict[str, Any]]:
    """Who a request goes to: the one picked, or for backup the other
    organisations of the agency — both fire services for "Firefighter" — in the
    fire's city and around it (v1.12.69), or the nearest."""
    if payload.kind == "backup":
        rows = await db.fetch(
            f"""
            select o.id, o.name, {city_sql()} as city from public.organizations o
             where o.agency_type = any($1::public.agency_type[]) and o.id <> $2
               and {_can_answer_sql(practice)}
             order by o.name
            """,
            _backup_agencies(payload.backup_agency),
            access.organization_id,
        )
        if not rows:
            raise ConflictError(
                "No other organization of that agency has an Admin on RepLiT yet.",
                error_code="nobody_to_ask",
            )
        cities = await near_enough(db, payload.area_id, {r["city"] for r in rows if r["city"]})
        return [dict(r) for r in rows if r["city"] is None or r["city"] in cities]
    if payload.to_organization_id == access.organization_id:
        raise BadRequestError(
            "Choose another organization: this one is yours.", error_code="own_organization"
        )
    row = await db.fetchrow(
        f"select o.id, o.name, ({_can_answer_sql(practice)}) as answers "
        f"from public.organizations o where o.id = $1 and {org_kind_sql(practice)}",
        payload.to_organization_id,
    )
    if row is None:
        raise NotFoundError("Organization not found.")
    if not row["answers"]:
        raise ConflictError(
            f"{row['name']} has no Admin on RepLiT who could answer.",
            error_code="nobody_to_ask",
        )
    return [dict(row)]


async def _request_to_pass_on(
    db: Database, payload: OrganizationRequestCreate, access: AdminAccess
) -> dict[str, Any] | None:
    """The on-scene request being passed on: open, for this incident, and this
    Admin's to answer. None when the Admin asks on its own."""
    if payload.passes_on is None:
        return None
    item = await _fetch_item(db, payload.passes_on)
    if (
        item is None
        or item["area_id"] != payload.area_id
        or item["to_organization_id"] is not None
    ):
        raise NotFoundError("Request not found.")
    if not access.governs_all and item["organization_id"] != access.organization_id:
        raise ForbiddenError(
            "Only the Admins of the organization that was asked can pass this request on.",
            error_code="not_your_request",
        )
    if item["status"] not in _NEXT:
        raise ConflictError(
            "This request was already answered.", error_code="already_answered"
        )
    if item["kind"] != payload.kind:
        raise BadRequestError(
            "Pass a request on as what it is: water, equipment or backup.",
            error_code="another_kind",
        )
    return item


@router.post(
    "/field-requests",
    response_model=list[FieldRequestItem],
    status_code=status.HTTP_201_CREATED,
    summary="Admin: ask another organization for water, equipment or backup",
)
async def ask_organizations(
    payload: OrganizationRequestCreate,
    request: Request,
    user: AdminUser,
    db: DatabaseDep,
) -> list[FieldRequestItem]:
    """Ask one organisation for water or equipment, or every Admin of an agency
    for backup, on an incident routed to the caller's organisation.

    Returns one request per organisation asked. With ``passes_on`` it passes an
    on-scene request on: that one becomes seen, and its asker is told who was
    asked. An organisation that already has it is not asked again (409
    ``already_sent`` when that leaves nobody).
    """
    access = admin_access(user)
    if access is None or access.organization_id is None:
        raise ConflictError(
            "The system account belongs to no organization, so it has none to ask for.",
            error_code="no_organization",
        )
    if not access.permissions:
        raise ForbiddenError("Your organization is turned off, so it cannot ask others for help.")
    area_id = payload.area_id
    current = await _load_status(db, area_id, user)
    await assert_admin_routed(db, area_id, user, "ask others for help on it")
    if current in OFF_FEED_STATUSES:
        raise ConflictError("This incident is over.", error_code="incident_over")
    if current not in _LIVE_STATUSES:
        raise ConflictError(
            "Acknowledge the incident first, then ask for help on it.",
            error_code="not_acknowledged",
        )
    original = await _request_to_pass_on(db, payload, access)
    organizations = await _organizations_to_ask(db, payload, access, user.is_practice)

    created: list[UUID] = []
    async with db.acquire() as conn, conn.transaction():
        # A double tap waits here for the first, then finds what it sent.
        await conn.execute(
            "select pg_advisory_xact_lock(hashtextextended($1, 0))",
            f"field-request:{area_id}:{access.organization_id}",
        )
        have = {
            r["to_organization_id"]
            for r in await conn.fetch(
                """
                select to_organization_id from public.field_requests
                 where area_id = $1 and organization_id = $2 and kind = $3
                   and to_organization_id = any($4::uuid[])
                   and ((passes_on = $5 and status in ('sent', 'acknowledged', 'accepted'))
                        or (status = 'sent' and created_at > now() - interval '1 minute'))
                """,
                area_id,
                access.organization_id,
                payload.kind,
                [o["id"] for o in organizations],
                payload.passes_on,
            )
        }
        asked = [o for o in organizations if o["id"] not in have]
        if not asked:
            raise ConflictError(
                f"{organizations[0]['name']} already has this request."
                if len(organizations) == 1
                else "Every organization of that agency already has this request.",
                error_code="already_sent",
            )
        for organization in asked:
            request_id = await conn.fetchval(
                """
                insert into public.field_requests
                    (area_id, kind, amount, equipment, backup_agency, urgency,
                     requested_by, organization_id, to_organization_id, passes_on)
                values ($1, $2, $3, $4, $5::public.agency_type, $6, $7, $8, $9, $10)
                returning id
                """,
                area_id,
                payload.kind,
                payload.amount,
                payload.equipment,
                payload.backup_agency,
                payload.urgency,
                user.id,
                access.organization_id,
                organization["id"],
                payload.passes_on,
            )
            created.append(request_id)
            await record_audit(
                conn, request, user,
                action="field_request.create", entity_type="field_request",
                entity_id=request_id, area_id=area_id,
                metadata={
                    "kind": payload.kind,
                    "urgency": payload.urgency,
                    "amount": payload.amount,
                    "equipment": payload.equipment,
                    "backup_agency": payload.backup_agency,
                    "to_organization_id": organization["id"],
                    "to_organization": organization["name"],
                    "passes_on": payload.passes_on,
                },
            )
        if original is not None:
            # Passing it on is having seen it.
            await conn.execute(
                """
                update public.field_requests
                   set status = 'acknowledged', answered_by = $2, answered_at = now()
                 where id = $1 and status = 'sent'
                """,
                payload.passes_on,
                user.id,
            )

    log.info(
        "organizations_asked", area_id=str(area_id), kind=payload.kind, organizations=len(created)
    )
    items: list[FieldRequestItem] = []
    for request_id in created:
        item = await _fetch_item(db, request_id)
        if item is None:  # pragma: no cover - just inserted
            continue
        await _best_effort(notify_field_request(db, item), request_id)
        items.append(await _show(item, "sent"))
    if payload.kind == "backup":
        _alert_backup(db, area_id, payload.backup_agency)
    if payload.passes_on is not None:
        await _passed_on_changed(db, payload.passes_on, tell=[o["name"] for o in asked])
    return items


async def _passed_on_changed(db: Database, request_id: UUID, *, tell: list[str]) -> None:
    """The on-scene request's screens show who it was passed on to and what they
    answered. ``tell`` names the organisations just asked, for its asker."""
    item = await _fetch_item(db, request_id)
    if item is None:
        return
    if tell:
        await _best_effort(notify_field_request_passed_on(db, item, tell), request_id)
    await _show(item, "passed_on")


def _assert_may_answer(access: AdminAccess | None, item: dict[str, Any], answer: str) -> None:
    """Who answers: the Admins of the organisation that was asked. Taking a
    request back is the sender's. The system account and the central hub act
    for every organisation, but nobody answers what they themselves asked."""
    between = item["to_organization_id"] is not None
    sender = item["organization_id"]
    whose = sender if answer == "cancelled" else item["to_organization_id"] or sender
    if access is not None and access.permissions:
        if access.organization_id == whose:
            return
        asked_it = between and access.organization_id == sender
        if access.governs_all and not asked_it:
            return
    raise ForbiddenError(
        "Only the organization that sent this request can take it back."
        if answer == "cancelled"
        else "Only the Admins of the organization that was asked can answer this request.",
        error_code="not_your_request",
    )


@router.post(
    "/field-requests/{request_id}/answer",
    response_model=FieldRequestItem,
    summary="Admin: answer a request",
)
async def answer_field_request(
    request_id: UUID,
    payload: FieldRequestAnswer,
    request: Request,
    user: AdminUser,
    db: DatabaseDep,
) -> FieldRequestItem:
    """An on-scene request is seen (``acknowledged``), ``done`` or ``declined``;
    one from another organisation seen, ``accepted`` or ``declined``, or taken
    back (``cancelled``) by the one that sent it. Whoever is waiting hears it."""
    item = await _fetch_item(db, request_id)
    if item is None or bool(item["is_practice"]) != bool(user.is_practice):
        raise NotFoundError("Request not found.")
    between = item["to_organization_id"] is not None
    following = _NEXT_BETWEEN if between else _NEXT
    if payload.status not in following["sent"]:
        raise BadRequestError(
            "Accept, decline or acknowledge a request from another organization."
            if between
            else "Mark an on-scene request seen or done, or decline it.",
            error_code="wrong_answer",
        )
    _assert_may_answer(admin_access(user), item, payload.status)
    async with db.acquire() as conn, conn.transaction():
        current = await conn.fetchval(
            "select status from public.field_requests where id = $1 for update",
            request_id,
        )
        if payload.status not in following.get(str(current), set()):
            raise ConflictError(
                "This request was already answered.", error_code="already_answered"
            )
        await conn.execute(
            """
            update public.field_requests
               set status = $2, answered_by = $3, answered_at = now(), answer_note = $4
             where id = $1
            """,
            request_id,
            payload.status,
            user.id,
            payload.note,
        )
        await record_audit(
            conn, request, user,
            action="field_request.answer", entity_type="field_request",
            entity_id=request_id, area_id=item["area_id"],
            metadata={
                "before": current,
                "after": payload.status,
                "kind": item["kind"],
                "note": payload.note,
                "from_organization": item["organization_name"] if between else None,
                "to_organization": item["to_organization_name"],
            },
        )
    answered = await _fetch_item(db, request_id)
    if answered is None:  # pragma: no cover - just updated
        raise NotFoundError("Request not found.")
    log.info("field_request_answered", request_id=str(request_id), status=payload.status)
    await _best_effort(notify_field_request_answered(db, answered), request_id)
    result = await _show(answered, payload.status)
    if answered["passes_on"] is not None:
        await _passed_on_changed(db, answered["passes_on"], tell=[])
    return result


# The sources around an incident that no check found broken, with who last
# checked each.
_NEAREST_WATER_SQL = f"""
    with area as (select centroid from public.areas where id = $1),
    source as (
        select 'hydrant' as source_type, h.id,
               coalesce({hydrant_code_sql("h")}, {hydrant_place_sql("h")}, 'Fire hydrant')
                   as name,
               h.location, {status_sql("h")} as status,
               h.ground_truth_at as checked_at, h.ground_truth_by as checked_by
          from public.hydrants h, area
         where h.is_active
           and extensions.ST_DWithin(h.location, area.centroid, {_NEAR_WATER_M})
        union all
        select 'cistern', c.id,
               coalesce(nullif(btrim(c.name), ''), nullif(btrim(c.code), ''), 'Cistern'),
               c.location, {status_sql("c")}, c.ground_truth_at, c.ground_truth_by
          from public.underground_cisterns c, area
         where c.is_active
           and extensions.ST_DWithin(c.location, area.centroid, {_NEAR_WATER_M})
        union all
        select 'body_of_water', b.id, b.name, b.location, 'operational', null, null
          from public.bodies_of_water b, area
         where b.is_active and b.is_accessible
           and extensions.ST_DWithin(b.location, area.centroid, {_NEAR_WATER_M})
    )
    select s.source_type, s.id as source_id, s.name, s.status,
           round(extensions.ST_Distance(s.location, area.centroid))::int as distance_m,
           s.checked_at, co.name as checked_by_organization
      from source s
      cross join area
      left join public.users cu on cu.id = s.checked_by
      left join public.organizations co on co.id = cu.primary_org_id
     where s.status <> 'non_operational'
     order by distance_m
     limit 1
"""


@router.get(
    "/incidents/{incident_id}/nearest-water",
    response_model=NearestWater | None,
    summary="The nearest working water source to an incident",
)
async def nearest_water(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> NearestWater | None:
    """The closest hydrant, fire tank or body of water that no check found
    broken, within 2 km; null when there is none."""
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    row = await db.fetchrow(_NEAREST_WATER_SQL, incident_id)
    return NearestWater.model_validate(dict(row)) if row is not None else None


@router.post(
    "/incidents/{incident_id}/water-readings",
    response_model=WaterReadingItem,
    status_code=status.HTTP_201_CREATED,
    summary="Record whether a water source worked at an incident",
)
async def create_water_reading(
    incident_id: UUID,
    payload: WaterReadingCreate,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> WaterReadingItem:
    """A unit or Coordinator that went to the fire says whether a water source
    worked, from on scene until it closes. From a fire team that also checks the
    hydrant or fire tank: every map shows it Functional or Non-functional."""
    current = await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    await _assert_went(db, incident_id, user)
    if current not in ON_SCENE_STATUSES:
        raise ConflictError(
            "Water used is recorded once a unit is on scene.", error_code="not_on_scene"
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
                (area_id, source_type, source_id, worked, note, recorded_by,
                 organization_id)
            values ($1, $2, $3, $4, $5, $6, $7)
            returning id
            """,
            incident_id,
            payload.source_type,
            payload.source_id,
            payload.worked,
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
                "worked": payload.worked,
            },
        )
        # A practice fire changes nothing on the real map.
        if (
            payload.source_type in CHECKED_SOURCES
            and checks_water(user)
            and not user.is_practice
        ):
            await save_check(
                conn, request, user, payload.source_type, payload.source_id,
                "operational" if payload.worked else "non_operational",
                area_id=incident_id,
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
    summary="Water sources used at an incident",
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
