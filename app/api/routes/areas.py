"""Area (incident cluster) read endpoints (Phase 7)."""

from __future__ import annotations

from uuid import UUID

from asyncpg import Record
from fastapi import APIRouter, Request

from app.api.deps import CurrentUser, DatabaseDep, StaffUser
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.core.logging import get_logger
from app.db.session import Database
from app.realtime.events import broadcast_roll_call
from app.schemas.area import (
    AreaAgenciesResponse,
    AreaDetail,
    AreaOverlapItem,
    AreaSummary,
    RequestAgenciesRequest,
)
from app.schemas.auth import AuthenticatedUser
from app.schemas.common import MessageResponse
from app.schemas.roll_call import (
    FIRE_OUT_RADIUS_M,
    FIRE_OUT_WINDOW_MINUTES,
    FireOutVoteRequest,
    FireOutVoteState,
)
from app.schemas.tracking import TrackingSnapshot
from app.services import alarm_status, fire_broadcast, merging
from app.services.alert_reach import stations_reached
from app.services.geo import haversine_m
from app.services.incident import active_area_sql, status_for_citizen_app
from app.services.incident_notify import alert_agencies_asked_later
from app.services.map_feed import AREA_SUMMARY_COLS
from app.services.practice import is_same_kind, same_world_sql
from app.services.tracking import build_tracking_snapshot, can_track

log = get_logger(__name__)

router = APIRouter(prefix="/areas", tags=["areas"])

_VALID_AGENCIES = {"fire_volunteer", "bfp", "barangay", "medical", "police"}


@router.get("", response_model=list[AreaSummary], summary="List incident areas")
async def list_areas(
    user: CurrentUser, db: DatabaseDep, active_only: bool = True
) -> list[AreaSummary]:
    """List areas (active by default: not resolved/rejected/merged), of the
    caller's kind: practice accounts see practice fires (v1.12.54)."""
    world = same_world_sql(user.is_practice, "")
    where = f"where {active_area_sql()} and {world}" if active_only else f"where {world}"
    rows = await db.fetch(
        f"""
        select {AREA_SUMMARY_COLS}
        from public.areas
        {where}
        order by reported_at desc
        limit 200
        """
    )
    return [AreaSummary.model_validate(dict(r)) for r in rows]


@router.get(
    "/{area_id}/tracking",
    response_model=TrackingSnapshot,
    summary="Track It Live: status and responder positions",
)
async def get_tracking(area_id: UUID, user: CurrentUser, db: DatabaseDep) -> TrackingSnapshot:
    """The picture Track It Live draws, for the citizen who reported this incident.

    The same snapshot the ``track:<area_id>`` socket channel pushes. The app reads
    it once on open, then follows the socket, and falls back to polling this when
    the socket is down. Staff who can see the incident may read it too.
    """
    if not await can_track(db, user, area_id):
        raise ForbiddenError("You can follow live tracking only for an incident you reported.")
    # A fire of the other kind, practice or real (v1.12.54), is not there.
    if not await is_same_kind(db, area_id, user):
        raise NotFoundError("Incident not found.")
    snapshot = await build_tracking_snapshot(db, area_id)
    if snapshot is None:
        raise NotFoundError("Incident not found.")
    return snapshot


@router.get("/{area_id}", response_model=AreaDetail, summary="Get an area with its reports")
async def get_area(area_id: UUID, user: CurrentUser, db: DatabaseDep) -> AreaDetail:
    """Return one area with confidence components and its member reports."""
    area = await db.fetchrow(
        f"""
        select a.id, a.designation, a.status::text as status, a.centroid_lat,
               a.centroid_lng, a.report_count, a.confidence_score,
               a.confidence_band::text as confidence_band,
               a.alarm_level::text as alarm_level, a.reported_at, a.updated_at,
               a.n_score, a.s_score, a.v_score, a.parent_area_id, a.merged_into_area_id,
               a.version,
               -- What is burning, and which team said (v1.12.38: "make all of
               -- the user aware in the details of the incident"); never the
               -- person. Through to_jsonb, as the staff detail reads them.
               to_jsonb(a) ->> 'fire_type' as fire_type,
               to_jsonb(a) ->> 'fire_subtype' as fire_subtype,
               (to_jsonb(a) ->> 'fire_type_set_at')::timestamptz as fire_type_set_at,
               (select fo.name from public.users fu
                  join public.organizations fo on fo.id = fu.primary_org_id
                 where fu.id = (to_jsonb(a) ->> 'fire_type_set_by')::uuid)
                   as fire_type_org_name,
               -- The full place (v1.12.45), null before its migration.
               to_jsonb(a) ->> 'place_line' as place_line,
               a.declined_at,
               -- The alarm status for anyone (v1.12.49).
               {alarm_status.PUBLIC_DETAIL_COLS}
        from public.areas a
        where a.id = $1 and {same_world_sql(user.is_practice, "a")}
        """,
        area_id,
    )
    if area is None:
        raise NotFoundError("Area not found.")
    data = dict(area)
    # Where each report was sent from is the home of whoever sent it: for the teams.
    # Anybody signed in could read it, of past fires too (v1.12.75).
    if user.role != "general_user":
        reports = await db.fetch(
            """
            select r.id, r.device_lat, r.device_lng, r.has_exif, r.gps_discrepancy_flag,
                   r.user_verified_percent, r.created_at
            from public.area_reports ar
            join public.reports r on r.id = ar.report_id
            where ar.area_id = $1
            order by r.created_at asc
            """,
            area_id,
        )
        data["reports"] = [dict(r) for r in reports]
    # Whether anyone was there to hear it, while nobody has answered it.
    if area["status"] == "reported":
        data["stations_reached"] = (await stations_reached(db, [area_id])).get(area_id)
    # The report screen follows this: it must know every ending it is told.
    if user.role == "general_user":
        data["status"] = status_for_citizen_app(data["status"])
    return AreaDetail.model_validate(data)


async def _fire_out_row(db: Database, area_id: UUID, user: AuthenticatedUser) -> Record:
    """The fire's status and place, the caller's vote and the recent votes."""
    row = await db.fetchrow(
        f"""
        select a.status::text as status, a.centroid_lat, a.centroid_lng, a.arrived_at,
               (select v.voted_at from public.fire_out_votes v
                 where v.area_id = a.id and v.user_id = $2) as voted_at,
               (select count(*) from public.fire_out_votes v
                 where v.area_id = a.id
                   and v.voted_at > now() - make_interval(mins => $3::int)) as votes
        from public.areas a
        where a.id = $1 and {same_world_sql(user.is_practice, "a")}
        """,
        area_id,
        user.id,
        FIRE_OUT_WINDOW_MINUTES,
    )
    if row is None:
        raise NotFoundError("Area not found.")
    return row


def _fire_out_state(row: Record, user: AuthenticatedUser) -> FireOutVoteState:
    return FireOutVoteState(
        open=row["status"] == "arrived" and user.role == "general_user",
        voted_at=row["voted_at"],
        votes=row["votes"] or 0,
        arrived_at=row["arrived_at"],
    )


@router.get(
    "/{area_id}/fire-out-vote",
    response_model=FireOutVoteState,
    summary="Whether I may say the fire looks out",
)
async def my_fire_out_vote(
    area_id: UUID, user: CurrentUser, db: DatabaseDep
) -> FireOutVoteState:
    """Open while responders are on scene, for citizens (v1.12.55; Figma
    CIT-22). The app offers it when its own location is within 100 m."""
    return _fire_out_state(await _fire_out_row(db, area_id, user), user)


@router.post(
    "/{area_id}/fire-out-vote",
    response_model=FireOutVoteState,
    summary="Say the fire looks out",
)
async def vote_fire_out(
    area_id: UUID, payload: FireOutVoteRequest, user: CurrentUser, db: DatabaseDep
) -> FireOutVoteState:
    """A citizen within 100 m says the fire looks out, once responders are on
    scene (v1.12.55; Figma CIT-22). One vote each: voting again changes
    nothing. It is a signal on the team's screen; the Captain still decides."""
    if user.role != "general_user":
        raise ForbiddenError(
            "Citizens near the fire say this; the team marks fire out itself.",
            error_code="not_a_resident",
        )
    area_id = await merging.goes_on_as(db, area_id)
    row = await _fire_out_row(db, area_id, user)
    if row["status"] != "arrived":
        raise ConflictError(
            "You can say this once responders are on scene.", error_code="not_on_scene"
        )
    lat, lng = row["centroid_lat"], row["centroid_lng"]
    if (
        lat is None
        or lng is None
        or haversine_m(payload.lat, payload.lng, lat, lng) > FIRE_OUT_RADIUS_M
    ):
        raise ForbiddenError(
            f"Only citizens within {FIRE_OUT_RADIUS_M} m of the fire can say this.",
            error_code="too_far",
        )
    await db.execute(
        """
        insert into public.fire_out_votes (area_id, user_id, lat, lng, accuracy_m)
        values ($1, $2, $3, $4, $5)
        on conflict (area_id, user_id) do nothing
        """,
        area_id,
        user.id,
        payload.lat,
        payload.lng,
        payload.accuracy_m,
    )
    await broadcast_roll_call(area_id)
    log.info("fire_out_vote_recorded", area_id=str(area_id), user_id=str(user.id))
    return _fire_out_state(await _fire_out_row(db, area_id, user), user)


@router.post(
    "/{area_id}/request-agencies",
    response_model=AreaAgenciesResponse,
    summary="Add responder agencies to your incident",
)
async def request_area_agencies(
    area_id: UUID,
    payload: RequestAgenciesRequest,
    user: CurrentUser,
    db: DatabaseDep,
) -> AreaAgenciesResponse:
    """Append agencies to the caller's own report(s) in this area (no new
    report). Those the fire has not alerted yet hear of it now (v1.12.71)."""
    invalid = [a for a in payload.agencies if a not in _VALID_AGENCIES]
    if invalid:
        raise BadRequestError(f"Invalid agency selection: {', '.join(invalid)}.")
    area_id = await merging.goes_on_as(db, area_id)

    rows = await db.fetch(
        """
        select r.id, r.selected_agencies
        from public.reports r
        join public.area_reports ar on ar.report_id = r.id
        where ar.area_id = $1 and r.reporter_id = $2
        """,
        area_id,
        user.id,
    )
    if not rows:
        raise NotFoundError("You have no report in this incident.")

    merged_all: set[str] = set()
    for row in rows:
        current = list(row["selected_agencies"] or [])
        merged = sorted(set(current) | set(payload.agencies))
        await db.execute(
            "update public.reports set selected_agencies = $2::public.agency_type[] "
            "where id = $1",
            row["id"],
            merged,
        )
        merged_all.update(merged)

    log.info(
        "area_agencies_added", area_id=str(area_id), user_id=str(user.id),
        added=payload.agencies,
    )
    fire_broadcast.spawn(alert_agencies_asked_later(db, area_id, reported_by=user.id))
    return AreaAgenciesResponse(
        area_id=area_id,
        agencies=sorted(merged_all),
        message="Responder agencies added to your incident.",
    )


@router.get(
    "/overlaps/pending",
    response_model=list[AreaOverlapItem],
    summary="Pairs of fires that may be one, and wait for my decision",
)
async def list_pending_overlaps(staff: StaffUser, db: DatabaseDep) -> list[AreaOverlapItem]:
    """The undecided pairs of the last two minutes that this account may decide:
    both fires alerted its station (an Admin's: pass 6 A00, A27). ``area_a`` is
    the fire that would stay, ``area_b`` the one that would join it."""
    return [AreaOverlapItem.model_validate(o) for o in await merging.pending(db, staff)]


@router.post(
    "/overlaps/{overlap_id}/keep-separate",
    response_model=MessageResponse,
    summary="Keep two overlapping areas separate",
)
async def keep_areas_separate(
    overlap_id: UUID, request: Request, staff: StaffUser, db: DatabaseDep
) -> MessageResponse:
    """Record an explicit Keep-Separate decision (the 120 s default outcome)."""
    await merging.keep_apart(db, request, staff, overlap_id)
    return MessageResponse(message="Areas kept separate.")


@router.post(
    "/overlaps/{overlap_id}/merge",
    response_model=MessageResponse,
    summary="Merge two overlapping areas",
)
async def merge_areas(
    overlap_id: UUID, request: Request, staff: StaffUser, db: DatabaseDep
) -> MessageResponse:
    """One fire of the two: the one further along stays (app/services/merging.py)."""
    await merging.merge(db, request, staff, overlap_id)
    return MessageResponse(message="Areas merged.")
