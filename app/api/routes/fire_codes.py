"""Fire code endpoints (Phase 13, Section 7 #17-#18).

List the fire-code catalog, press a code (logged to fire_code_events and broadcast
to the incident channel), and read the per-incident press log. A code's target_role
(and optional target_agency) gates who may press it, and a responder only on a
fire they are on (app/services/fire_code_rules.py, v1.12.48). FC-2 from a fire
coordinator or Admin declares the fire under control (app/services/under_control.py,
v1.12.49); from a responder it tells command.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, status

from app.api.deps import CurrentUser, DatabaseDep, StaffUser
from app.api.routes.incidents import finish_incident_change
from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.realtime.manager import manager
from app.schemas.fire_code import (
    FireCodeEventResponse,
    FireCodePressRequest,
    FireCodeResponse,
)
from app.services import fire_broadcast, under_control
from app.services.access import PRESS_CODES, admin_access
from app.services.alarm_status import UNDER_CONTROL_CODE
from app.services.alert_reach import NEIGHBOURS
from app.services.fire_code_notify import MORE_UNITS, notify_fire_code
from app.services.fire_code_rules import FIRE_OUT_CODE, assert_responder_may_press
from app.services.incident import (
    assert_incident_visible,
    assert_org_going,
    is_coordinator,
    visible_agencies,
    visible_area_sql,
)
from app.services.incident_notify import alert_more_stations
from app.services.practice import same_world_sql

log = get_logger(__name__)

router = APIRouter(prefix="/fire-codes", tags=["fire-codes"])

_CODE_COLS = (
    "id, code_number, name, description, target_role::text as target_role, "
    "target_agency::text as target_agency, is_active, display_order"
)
_EVENT_SELECT = (
    "select e.id, e.fire_code_id, fc.code_number, fc.name, e.area_id, "
    "e.pressed_by, e.pressed_at, e.notes, "
    "u.full_name as pressed_by_name, o.name as pressed_by_org "
    "from public.fire_code_events e "
    "join public.fire_codes fc on fc.id = e.fire_code_id "
    "left join public.users u on u.id = e.pressed_by "
    "left join public.organizations o on o.id = u.primary_org_id"
)

_PRESS_SQL = """
        insert into public.fire_code_events (fire_code_id, area_id, pressed_by, notes)
        values ($1, $2, $3, $4)
        returning id, fire_code_id, area_id, pressed_by, pressed_at, notes
        """

# The press this one repeats, if it does. Pressed once more because the answer never
# came (the app waits 25 s for it), it is the same press and rings nobody twice
# (v1.12.75). FC-2 counts again once Under control was withdrawn or overtaken.
_SAME_PRESS_SQL = """
        select e.id, e.fire_code_id, e.area_id, e.pressed_by, e.pressed_at, e.notes
          from public.fire_code_events e
         where e.fire_code_id = $1 and e.area_id = $2 and e.pressed_by = $3
           and e.notes is not distinct from $4
           and e.pressed_at > now() - interval '60 seconds'
           and (not $5::boolean or exists (
             select 1 from public.areas a
              where a.id = e.area_id
                and a.under_control_at >= coalesce(a.alarm_level_set_at, '-infinity')))
         order by e.pressed_at desc
         limit 1
        """


@router.get("", response_model=list[FireCodeResponse], summary="List fire codes")
async def list_fire_codes(user: CurrentUser, db: DatabaseDep) -> list[FireCodeResponse]:
    """List active fire codes in display order."""
    rows = await db.fetch(
        f"select {_CODE_COLS} from public.fire_codes where is_active order by display_order"
    )
    return [FireCodeResponse.model_validate(dict(r)) for r in rows]


@router.get(
    "/events",
    response_model=list[FireCodeEventResponse],
    summary="List fire-code press events",
)
async def list_fire_code_events(
    user: StaffUser,
    db: DatabaseDep,
    area_id: Annotated[UUID | None, Query()] = None,
) -> list[FireCodeEventResponse]:
    """List fire-code press events, optionally for one incident: those of the fires
    the caller may open (v1.12.75), who pressed them being on each."""
    if area_id is not None:
        await assert_incident_visible(db, area_id, user)
        rows = await db.fetch(
            f"{_EVENT_SELECT} where e.area_id = $1 order by e.pressed_at desc", area_id
        )
    else:
        agencies = visible_agencies(user)
        rows = await db.fetch(
            f"{_EVENT_SELECT} join public.areas a on a.id = e.area_id "
            f"where {same_world_sql(user.is_practice)} "
            f"and ($1::public.agency_type[] is null or {visible_area_sql(1)}) "
            "order by e.pressed_at desc limit 200",
            agencies,
        )
    return [FireCodeEventResponse.model_validate(dict(r)) for r in rows]


@router.post(
    "/{code_id}/press",
    response_model=FireCodeEventResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Press a fire code",
)
async def press_fire_code(
    code_id: UUID,
    payload: FireCodePressRequest,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> FireCodeEventResponse:
    """Log a fire-code press; gated by the code's target_role/target_agency."""
    code = await db.fetchrow(
        """
        select code_number, name, target_role::text as target_role,
               target_agency::text as target_agency, is_active
        from public.fire_codes
        where id = $1
        """,
        code_id,
    )
    if code is None:
        raise NotFoundError("Fire code not found.")
    if not code["is_active"]:
        raise BadRequestError("This fire code is inactive.")

    # Coordinators — admin, or a fire-agency sub-admin — may broadcast any code
    # ("Broadcast a fire code to all responding units"). A response_team user may
    # press only their own target code, on a fire they are on, and outside the
    # fire service only to call for help (v1.12.48). An observer sub-admin
    # (police, medical, barangay) may press none: fire codes direct the fire
    # response, and these agencies take part for awareness only.
    # An Admin presses from the console's incident page (v1.12.46): Fire
    # Volunteer, BFP, the central hub and the system Admin.
    access = admin_access(user)
    responder = access is None and user.role == "response_team"
    if access is not None:
        allowed = access.can(PRESS_CODES)
    elif responder:
        allowed = code["target_role"] == user.role and (
            code["target_agency"] is None or user.agency_type == code["target_agency"]
        )
    else:
        allowed = is_coordinator(user)
    if not allowed:
        raise ForbiddenError("You are not permitted to press this fire code.")

    if payload.area_id is not None:
        # A fire of the other kind, practice or real (v1.12.54), is not there.
        area_exists = await db.fetchval(
            "select 1 from public.areas where id = $1 "
            f"and {same_world_sql(user.is_practice, '')}",
            payload.area_id,
        )
        if area_exists is None:
            raise NotFoundError("Incident (area) not found.")
    if payload.area_id is not None and not responder:
        # Only an organization going to the fire acts on it (v1.12.53). The
        # central hub presses codes without going (v1.12.70), all but FC-3.
        says_out = code["code_number"] == FIRE_OUT_CODE
        await assert_org_going(
            db,
            payload.area_id,
            user,
            "say it is out" if says_out else "press fire codes on it",
            hub_may=not says_out,
        )
    declares = False
    if responder:
        await assert_responder_may_press(db, user, payload.area_id, code["code_number"])
    elif payload.area_id is not None and code["code_number"] == UNDER_CONTROL_CODE:
        # A coordinator's or Admin's FC-2 declares it under control (v1.12.49).
        await under_control.assert_may_declare(db, payload.area_id, user)
        declares = True

    event = (code_id, payload.area_id, user.id, payload.notes)
    again = None
    async with db.acquire() as conn, conn.transaction():
        if payload.area_id is not None:
            await conn.execute(
                "select pg_advisory_xact_lock(hashtextextended($1, 0))",
                f"fire-code:{payload.area_id}:{code_id}:{user.id}",
            )
            again = await conn.fetchrow(_SAME_PRESS_SQL, *event, declares)
        row = again or await conn.fetchrow(_PRESS_SQL, *event)
        if declares and payload.area_id is not None and again is None:
            await under_control.declare(conn, request, user, payload.area_id)
    assert row is not None
    data = dict(row)
    data["code_number"] = code["code_number"]
    data["name"] = code["name"]
    data["pressed_by_name"] = user.full_name
    data["pressed_by_org"] = user.org_name
    if again is not None:
        log.info("fire_code_pressed_again", area_id=str(payload.area_id), by=str(user.id))
        return FireCodeEventResponse.model_validate(data)

    if payload.area_id is not None:
        await manager.broadcast(
            f"incident:{payload.area_id}",
            {
                "type": "fire_code_pressed",
                "area_id": str(payload.area_id),
                "code_number": code["code_number"],
                "name": code["name"],
                "pressed_by": str(user.id),
            },
        )
        # On the incident everywhere at once, and to the people the code is
        # for (v1.12.46). Best-effort: the press is saved either way.
        try:
            await finish_incident_change(db, payload.area_id, "fire_code_pressed")
        except Exception:
            log.error("fire_code_broadcast_failed", area_id=str(payload.area_id), exc_info=True)
        try:
            await notify_fire_code(
                db, payload.area_id, code["code_number"], code["name"], user.id
            )
        except Exception:
            log.error("fire_code_notify_failed", area_id=str(payload.area_id), exc_info=True)
        if code["code_number"] == MORE_UNITS:
            # The neighbouring cities' stations join in (v1.12.69).
            fire_broadcast.spawn(
                alert_more_stations(db, payload.area_id, NEIGHBOURS, "more_units")
            )
    log.info(
        "fire_code_pressed",
        code_id=str(code_id),
        area_id=str(payload.area_id) if payload.area_id else None,
        by=str(user.id),
    )
    return FireCodeEventResponse.model_validate(data)