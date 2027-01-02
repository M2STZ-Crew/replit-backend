"""Incident lifecycle endpoints (Phase 9-10, Sections 8-10).

The operational console over public.areas: a visibility-filtered feed, the
status-transition actions, the dispatch / response progression, and the live
responder GPS stream. Every state-changing action broadcasts to WebSocket
subscribers via app.realtime.events. Visibility is two-way between BFP and Fire
Volunteer; other agencies see only incidents whose member reports selected them;
admin sees everything.

Authority (v12 Section 2.6). "Coordinator" means admin, or a sub-admin of a
fire agency (fire_volunteer / bfp); a police, medical or barangay sub-admin is an
observer:
  - verify (/verify, and /accept, the same act) ... any responder, any sub-admin,
                            or Admin, on an incident their agency can see; the
                            first moves reported -> verified, later ones record
                            that agency's participation (DB-pinned by trigger)
  - respond (/self-dispatch) ... a responder or a coordinator commits to going;
                            the first moves verified -> en_route ("On the way")
  - reject ................ coordinator, until someone is on scene; releases
                            anyone already responding
  - resolve (fire out) .... coordinator
  - arrived ............... someone responding, a coordinator, or the GPS
  - location stream ....... whoever is responding (responder or coordinator)
Fire out (resolve) moves the incident into the Post-Incident Report step; filing
that report — app/api/routes/post_incident_reports.py — is what closes it.
The matching *_at timestamp is stamped by a database trigger on each status change.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, File, Form, Query, Request, UploadFile

from app.api.deps import AdminUser, DatabaseDep, StaffUser, StorageClientDep
from app.core.config import get_settings
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ExternalServiceError,
    ForbiddenError,
    NotFoundError,
)
from app.core.logging import get_logger
from app.db.session import Database
from app.realtime.events import broadcast_incident_event, broadcast_responder_location
from app.schemas.auth import AuthenticatedUser
from app.schemas.common import MessageResponse
from app.schemas.incident import (
    AvailableResponder,
    ClosedIncidents,
    DeclineCategory,
    DispatchItem,
    FireTypeRequest,
    IncidentDetail,
    IncidentRejectRequest,
    IncidentReportDetail,
    IncidentStats,
    IncidentSummary,
    ResponderLocationCreate,
    ResponderLocationItem,
    RunItem,
    RunsResponse,
    SelfDispatchRequest,
)
from app.schemas.notification import ROLL_CALL_ANSWERS
from app.schemas.roll_call import FIRE_OUT_WINDOW_MINUTES, HelpRequestItem, RollCall
from app.schemas.statistics import IncidentStatistics, StatisticsScope
from app.services import alarm_status, crews, fire_broadcast, report_strikes
from app.services.access import ACKNOWLEDGE, acting_agency, admin_access
from app.services.acknowledge import insert_acceptance
from app.services.alert_reach import seen_by
from app.services.audit import record_audit
from app.services.exif import validate_image
from app.services.fire_type import (
    FIRE_AGENCIES,
    ON_SCENE_STATUSES,
    assert_first_on_scene,
    assert_may_answer,
    validate_fire_type,
)
from app.services.incident import (
    OFF_FEED_STATUSES,
    active_area_sql,
    assert_admin_routed,
    assert_can_respond,
    assert_can_verify,
    assert_coordinator,
    assert_org_going,
    assert_transition,
    can_respond,
    is_coordinator,
    org_is_going,
    record_responder_location,
    visible_agencies,
    visible_area_sql,
)
from app.services.incident_notify import (
    notify_incident_reporters,
)
from app.services.incident_statistics import PERIODS, incident_statistics
from app.services.map_feed import publish_area_change
from app.services.pir_queue import (
    ciar_pending_sql,
    pir_progress,
    report_due_sql,
    waits_until,
)
from app.services.practice import recipients_sql, same_world_sql
from app.services.report_facts import report_facts_sql
from app.services.tracking import gps_arrival_distance, publish_tracking
from app.services.verifier import fetch_verifier
from app.workers.coordinator_pings import stop_pings
from app.workers.neighborhood import notify_neighbors_fire_out

log = get_logger(__name__)

router = APIRouter(prefix="/incidents", tags=["incidents"])

# Incident statuses during which someone may respond. Responding is the record
# of who is actually going (it drives their GPS and the Arrived button); the
# first one also moves the incident from verified to en_route (v12 Section 2.5).
_RESPONDER_ATTACHABLE = ("verified", "en_route", "arrived")

# Columns of IncidentSummary, selected from public.areas aliased ``a``. Shared by
# the feed and the detail so the two cannot drift. The three agency arrays are
# what the consoles key their per-agency sound and the Accept control on.
_SUMMARY_COLS = """
    a.id, a.designation, a.status::text as status, a.is_practice,
    a.centroid_lat, a.centroid_lng, a.report_count,
    a.confidence_score, a.confidence_band::text as confidence_band,
    a.alarm_level::text as alarm_level,
    (select count(*) from public.dispatch_logs d
     where d.area_id = a.id and d.status = 'active') as active_dispatch_count,
    a.reported_at, a.verified_at, a.dispatched_at, a.en_route_at,
    a.arrived_at, a.resolved_at, a.post_incident_report_at, a.closed_at,
    a.rejected_at, a.merged_at,
    -- Declined on scene (v1.12.56), null before migration 20261217090100.
    (to_jsonb(a) ->> 'declined_at')::timestamptz as declined_at,
    a.updated_at,
    coalesce((select array_agg(distinct ag order by ag)
              from public.area_reports ar
              join public.reports r on r.id = ar.report_id
              cross join lateral unnest(r.selected_agencies::text[]) as ag
              where ar.area_id = a.id), '{}') as requested_agencies,
    coalesce((select array_agg(distinct rt.agency::text)
              from public.area_routes rt
              where rt.area_id = a.id), '{}') as routed_agencies,
    -- v11 records every Accept in area_acceptances; area_routes holds the v10
    -- routed Accepts of older incidents. Reading only the routes left this empty
    -- for every v11 incident, so no console ever showed an agency as committed.
    coalesce((select array_agg(distinct acc.agency order by acc.agency)
              from (select rt.agency::text as agency from public.area_routes rt
                    where rt.area_id = a.id and rt.accepted_at is not null
                    union
                    select aa.agency::text from public.area_acceptances aa
                    where aa.area_id = a.id and aa.agency is not null) acc), '{}')
        as accepted_agencies,
    coalesce((select array_agg(distinct aa.organization_id)
              from public.area_acceptances aa
              where aa.area_id = a.id and aa.organization_id is not null), '{}')
        as accepted_organization_ids,
    -- Whose people are on the way or on scene (v1.12.70): who may press fire
    -- codes on it and ask BFP to raise its alarm (assert_org_going).
    coalesce((select array_agg(distinct d.organization_id)
              from public.dispatch_logs d
              where d.area_id = a.id and d.status = 'active'
                and d.organization_id is not null), '{}')
        as going_organization_ids,
    (select count(*) from public.area_routes rt where rt.area_id = a.id) as route_count,
    -- Read through to_jsonb so a deploy that lands before migration
    -- 20261112090000 still lists incidents: the fields read as null.
    to_jsonb(a) ->> 'fire_type' as fire_type,
    to_jsonb(a) ->> 'fire_subtype' as fire_subtype,
    (to_jsonb(a) ->> 'fire_type_set_at')::timestamptz as fire_type_set_at,
    -- The full place (v1.12.45), null before migration 20261120150000.
    to_jsonb(a) ->> 'place_line' as place_line,
    -- The alarm status (v1.12.49).
    a.alarm_level_set_by, a.alarm_level_set_at,
""" + f"""    {alarm_status.under_control_at_sql('a')} as under_control_at,
    {ciar_pending_sql('a')} as ciar_pending,
    {report_facts_sql('a')}
"""


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #
async def _load_status(
    db: Database, incident_id: UUID, user: AuthenticatedUser | None = None
) -> str:
    """Return the incident's current status, or raise 404 if it does not exist.

    With ``user``, a fire of the other kind (practice or real, v1.12.54) is
    not found either.
    """
    world = f" and {same_world_sql(user.is_practice, '')}" if user is not None else ""
    status_val = await db.fetchval(
        f"select status::text from public.areas where id = $1{world}", incident_id
    )
    if status_val is None:
        raise NotFoundError("Incident not found.")
    return str(status_val)


async def _assert_reports_seen(
    conn: asyncpg.Connection, incident_id: UUID, seen: int | None
) -> None:
    """409 if a report came in that whoever rejects has not seen (v1.12.74).

    The neighbour's report that proves the fire went away with the one being
    rejected: no phone rang for it, and its sender read "Rejected". An app that
    does not say how many reports it showed cannot have shown one of the last
    seconds.
    """
    row = await conn.fetchrow(
        """
        select count(*)::int as reports,
               coalesce(max(r.created_at) > now() - interval '20 seconds', false) as just_in
          from public.area_reports ar
          join public.reports r on r.id = ar.report_id
         where ar.area_id = $1
        """,
        incident_id,
    )
    if row is None:
        return
    reports = int(row["reports"])
    if reports > seen if seen is not None else reports > 1 and row["just_in"]:
        raise ConflictError(
            "A new report came in. Look at it before you reject.",
            error_code="new_report",
            details={"reports": reports},
        )


def _assert_status_seen(current: str, seen: str | None) -> None:
    """409 if the fire got further than the screen of whoever rejects it said (v1.12.75).

    Without the live line a page could still say "Reported" while a crew was on its
    way, and Reject called that crew off.
    """
    steps = ("reported", "verified", "en_route")
    if seen in steps and current in steps and steps.index(current) > steps.index(seen):
        raise ConflictError(
            "The incident's status changed. Look at it before you reject.",
            error_code="moved_on",
            details={"status": current},
        )


async def _lock_status(conn: asyncpg.Connection, incident_id: UUID) -> str:
    """Re-read the status under a row lock, inside the caller's transaction.

    Handlers still check with :func:`_load_status` first, so an ordinary refusal
    (404, 403, 409) costs no transaction. This read is the one the change and its
    audit row are based on: holding the lock means two coordinators acting at once
    cannot both pass the transition check, and the recorded "before" is exact.
    """
    status_val = await conn.fetchval(
        "select status::text from public.areas where id = $1 for update", incident_id
    )
    if status_val is None:
        raise NotFoundError("Incident not found.")
    return str(status_val)


async def _audit_transition(
    conn: asyncpg.Connection,
    request: Request | None,
    user: AuthenticatedUser,
    incident_id: UUID,
    *,
    action: str,
    before: str,
    after: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Write a lifecycle action's audit row in the transaction that made the change.

    Replaces the request middleware for these actions (see _RULES in
    app/services/audit.py). That middleware runs after the response and swallows
    its own errors, so a verify or reject could succeed with no record; here a
    failed write rolls the action back. The row also carries the status the
    incident moved from and to, which the middleware could not see (Section 4.1).
    """
    await record_audit(
        conn,
        request,
        user,
        action=action,
        entity_type="area",
        entity_id=incident_id,
        area_id=incident_id,
        before_state={"status": before},
        after_state={"status": after},
        metadata=metadata,
    )


async def _assert_visible(db: Database, incident_id: UUID, user: AuthenticatedUser) -> None:
    """Raise 403 unless the incident is visible to the caller's agency (admin: always)."""
    agencies = visible_agencies(user)
    if agencies is None:
        return
    if not agencies:
        raise ForbiddenError("This incident is not visible to your agency.")
    visible = await db.fetchval(
        f"select {visible_area_sql(2)} from public.areas a where a.id = $1",
        incident_id,
        agencies,
    )
    if not visible:
        raise ForbiddenError("This incident is not visible to your agency.")


def _assert_admin_may_acknowledge(user: AuthenticatedUser) -> None:
    """Raise 403 for an Admin whose organisation can no longer act (turned off)."""
    access = admin_access(user)
    if access is not None and not access.can(ACKNOWLEDGE):
        raise ForbiddenError(
            "Your organization is not active on RepLiT, so its Admin follows "
            "incidents but cannot acknowledge them."
        )


async def _active_dispatch_id(
    db: Database, incident_id: UUID, responder_id: UUID
) -> UUID | None:
    """Return the caller's active dispatch id for this incident, or None."""
    dispatch_id: UUID | None = await db.fetchval(
        """
        select id from public.dispatch_logs
        where area_id = $1 and responder_id = $2 and status = 'active'
        order by dispatched_at desc
        limit 1
        """,
        incident_id,
        responder_id,
    )
    return dispatch_id


async def _stamp_arrival(conn: Any, incident_id: UUID, responder_id: UUID) -> bool:
    """Record this unit's own arrival on its active dispatch (v1.12.56, the
    Runs tab). Once only; True if this call recorded it."""
    result = await conn.execute(
        """
        update public.dispatch_logs set arrived_at = now()
         where area_id = $1 and responder_id = $2 and status = 'active'
           and arrived_at is null
        """,
        incident_id,
        responder_id,
    )
    return str(result).endswith(" 1")


async def _assert_going(
    db: Database, incident_id: UUID, user: AuthenticatedUser, act: str
) -> None:
    """Who is going says what happens there: a responder themself, a coordinator once
    somebody of their organization is. Any other city's could (v1.12.74)."""
    if is_coordinator(user):
        await assert_org_going(db, incident_id, user, act)
        return
    if user.role == "response_team" and await _active_dispatch_id(db, incident_id, user.id):
        return
    raise ForbiddenError(
        "Only an assigned responder or a sub-admin may advance the response."
    )


async def _assert_alerted(
    db: Database, incident_id: UUID, user: AuthenticatedUser, act: str
) -> None:
    """A coordinator of a station that the fire has not alerted follows it, no more
    (v1.12.74). An Admin who coordinates acts for every city."""
    if user.role == "admin":
        return
    seen = (await seen_by(db, user, [incident_id])).get(incident_id)
    if seen is not None and seen.alerted is False:
        raise ForbiddenError(
            f"This fire hasn't alerted your station, so you can follow it but not {act}.",
            error_code="not_alerted",
        )


async def _assert_no_others_crew(
    conn: Any, incident_id: UUID, user: AuthenticatedUser, act: str
) -> None:
    """Once somebody goes, only an organization that is going may end it, as with
    fire out: anyone could call back another station's crew (v1.12.74)."""
    if await conn.fetchval(
        "select exists (select 1 from public.dispatch_logs "
        "where area_id = $1 and status = 'active')",
        incident_id,
    ):
        await assert_org_going(conn, incident_id, user, act)


async def build_incident_detail(
    db: Database, incident_id: UUID, reader: AuthenticatedUser | None = None
) -> IncidentDetail:
    """Build the full IncidentDetail for an incident (assumes existence already
    checked). With ``reader`` it says whether the fire alerted their station."""
    row = await db.fetchrow(
        f"""
        select {_SUMMARY_COLS},
               a.n_score, a.s_score, a.v_score, a.version, a.parent_area_id,
               a.verified_by, vu.full_name as verified_by_name,
               a.resolved_by, ru.full_name as resolved_by_name,
               a.closed_by, cu.full_name as closed_by_name,
               a.rejected_by, ju.full_name as rejected_by_name,
               a.rejection_reason,
               a.merged_by, mu.full_name as merged_by_name, a.merged_into_area_id,
               {alarm_status.STAFF_DETAIL_COLS},
               (select fu.full_name from public.users fu
                 where fu.id = (to_jsonb(a) ->> 'fire_type_set_by')::uuid)
                 as fire_type_set_by_name,
               (select fu.primary_org_id from public.users fu
                 where fu.id = (to_jsonb(a) ->> 'fire_type_set_by')::uuid)
                 as fire_type_org_id,
               (select fo.name from public.users fu
                  join public.organizations fo on fo.id = fu.primary_org_id
                 where fu.id = (to_jsonb(a) ->> 'fire_type_set_by')::uuid)
                 as fire_type_org_name,
               exists (select 1 from public.post_incident_reports p
                       where p.area_id = a.id) as has_post_incident_report
        from public.areas a
        left join public.users vu on vu.id = a.verified_by
        left join public.users ru on ru.id = a.resolved_by
        left join public.users cu on cu.id = a.closed_by
        left join public.users ju on ju.id = a.rejected_by
        left join public.users mu on mu.id = a.merged_by
        where a.id = $1
        """,
        incident_id,
    )
    if row is None:
        raise NotFoundError("Incident not found.")
    routes = await db.fetch(
        """
        select rt.id, rt.agency::text as agency, rt.organization_id,
               o.name as organization_name,
               rt.routed_by, rb.full_name as routed_by_name, rt.routed_at,
               rt.accepted_by, ab.full_name as accepted_by_name, rt.accepted_at
        from public.area_routes rt
        left join public.organizations o on o.id = rt.organization_id
        left join public.users rb on rb.id = rt.routed_by
        left join public.users ab on ab.id = rt.accepted_by
        where rt.area_id = $1
        order by rt.routed_at asc, rt.agency, o.name nulls first
        """,
        incident_id,
    )
    acceptances = await db.fetch(
        """
        select aa.agency::text as agency, aa.user_id, u.full_name as user_name,
               aa.organization_id, o.name as organization_name, aa.is_first,
               aa.accepted_at
        from public.area_acceptances aa
        left join public.users u on u.id = aa.user_id
        left join public.organizations o on o.id = aa.organization_id
        where aa.area_id = $1
        order by aa.accepted_at asc
        """,
        incident_id,
    )
    reports = await db.fetch(
        """
        select r.id, r.device_lat, r.device_lng, r.has_exif, r.gps_discrepancy_flag,
               r.user_verified_percent, r.selected_agencies::text[] as selected_agencies,
               r.created_at, r.device_gps_accuracy_m, r.place_by_hand, r.place_mocked,
               r.written_at
        from public.area_reports ar
        join public.reports r on r.id = ar.report_id
        where ar.area_id = $1
        order by r.created_at asc
        """,
        incident_id,
    )
    # The fire codes pressed on it (v1.12.46: "if they press the fire code,
    # there's nothing happening"), newest first.
    codes = await db.fetch(
        """
        select fc.code_number, fc.name, fc.description, e.pressed_at,
               u.full_name as pressed_by_name, o.name as pressed_by_org,
               u.role::text as pressed_by_role
          from public.fire_code_events e
          join public.fire_codes fc on fc.id = e.fire_code_id
          left join public.users u on u.id = e.pressed_by
          left join public.organizations o on o.id = u.primary_org_id
         where e.area_id = $1
         order by e.pressed_at desc
         limit 30
        """,
        incident_id,
    )
    # Declined on scene (v1.12.56): the decline report, for every organisation
    # that saw it (Figma RES-17, console A28).
    decline = None
    if row["status"] == "declined":
        decline = await db.fetchrow(
            """
            select dr.category, dr.narrative, dr.photo_path is not null as has_photo,
                   dr.created_at as declined_at, u.full_name as declined_by_name,
                   o.name as declined_by_org
              from public.decline_reports dr
              left join public.users u on u.id = dr.declined_by
              left join public.organizations o on o.id = dr.organization_id
             where dr.area_id = $1
            """,
            incident_id,
        )
    verifier = await fetch_verifier(db, incident_id)
    progress = await pir_progress(db, incident_id)
    data = dict(row)
    if decline is not None:
        data["decline"] = dict(decline)
    data["fire_codes"] = [dict(r) for r in codes]
    data["pir_teams_expected"] = len(progress.expected)
    data["pir_teams_filed"] = len(progress.filed)
    data["pir_waiting_on"] = list(progress.waiting_names)
    data["pir_waits_until"] = waits_until(data, progress)
    data["pir_waiting"] = [
        {"team_id": team, "name": name}
        for team, name in zip(progress.waiting_ids, progress.waiting_names, strict=False)
    ]
    data["routes"] = [dict(r) for r in routes]
    data["acceptances"] = [dict(r) for r in acceptances]
    data["reports"] = [dict(r) for r in reports]
    if verifier is not None:
        data["verified_by_organization"] = verifier.organization
        data["verified_by_agency"] = verifier.agency
    for seen in (await seen_by(db, reader, [incident_id])).values():
        data.update(vars(seen))
    return IncidentDetail.model_validate(data)


async def finish_incident_change(
    db: Database,
    incident_id: UUID,
    event_type: str,
    *,
    skip_reporter: UUID | None = None,
) -> IncidentDetail:
    """Rebuild the detail, broadcast to subscribers, push the reporter, and return it.

    Public because the Post-Incident Report and Admin routing modules change
    incidents too, and their subscribers deserve the same broadcast; so does a
    staff member's own report, which acknowledges it. ``skip_reporter`` made the
    change: if it is their own report, they are not told what they just did.
    """
    detail = await build_incident_detail(db, incident_id)
    await broadcast_incident_event(detail, event_type)
    await publish_tracking(db, incident_id)
    await publish_area_change(db, incident_id)
    try:
        await notify_incident_reporters(db, incident_id, event_type, skip=skip_reporter)
    except Exception:
        log.error("reporter_notify_failed", incident_id=str(incident_id), exc_info=True)
    # Verified (v1.12.38): every resident hears of it, after this answers.
    if event_type == "incident_verified":
        fire_broadcast.spawn(
            fire_broadcast.notify_residents_of_verified_fire(db, incident_id)
        )
    # Out (v1.12.65): whoever was alerted to it nearby hears that too.
    if event_type == "incident_resolved":
        fire_broadcast.spawn(notify_neighbors_fire_out(db, incident_id))
    return detail


# --------------------------------------------------------------------------- #
# Reads
# --------------------------------------------------------------------------- #
@router.get("", response_model=list[IncidentSummary], summary="List incidents visible to me")
async def list_incidents(
    user: StaffUser,
    db: DatabaseDep,
    active_only: bool = True,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[IncidentSummary]:
    """List incidents filtered to the caller's agency visibility (BFP<->Fire-Vol
    two-way), wherever in Metro Manila: ``alerted`` says which are for their
    station (v1.12.69)."""
    conditions, params = _listed_to(user)
    if active_only:
        conditions.append(active_area_sql("a"))
    if status_filter is not None:
        params.append(status_filter)
        conditions.append(f"a.status = ${len(params)}::public.area_status")

    params.append(limit)
    limit_pos = len(params)
    params.append(offset)
    offset_pos = len(params)

    rows = await db.fetch(
        f"""
        select {_SUMMARY_COLS}
        from public.areas a
        where {' and '.join(conditions)}
        order by a.reported_at desc
        limit ${limit_pos} offset ${offset_pos}
        """,
        *params,
    )
    return await _as_seen_by(db, user, rows)


def _listed_to(user: AuthenticatedUser) -> tuple[list[str], list[Any]]:
    """SQL conditions for the incidents ``a`` that a list shows this account, and their
    arguments."""
    # Practice accounts see practice fires, everyone else real ones (v1.12.54).
    conditions = [same_world_sql(user.is_practice, "a")]
    agencies = visible_agencies(user)
    if agencies is None:
        return conditions, []
    if not agencies:
        return ["false"], []
    conditions.append(
        "exists (select 1 from public.area_reports ar "
        "join public.reports r on r.id = ar.report_id "
        "where ar.area_id = a.id and r.selected_agencies && $1::public.agency_type[])"
    )
    return conditions, [agencies]


async def _as_seen_by(
    db: Database, user: AuthenticatedUser, rows: list[asyncpg.Record]
) -> list[IncidentSummary]:
    """The rows of a list, and which of them are for this account's station."""
    seen = await seen_by(db, user, [r["id"] for r in rows])
    items: list[IncidentSummary] = []
    for r in rows:
        data = dict(r)
        if r["id"] in seen:
            data.update(vars(seen[r["id"]]))
        items.append(IncidentSummary.model_validate(data))
    return items


# What a list says of an incident's place: its name, its full place with the city, and
# its degrees.
_PLACE_SQL = (
    "concat_ws(' ', a.designation, to_jsonb(a) ->> 'place_line', "
    "format('%s° N, %s° E', round(a.centroid_lat::numeric, 4), "
    "round(a.centroid_lng::numeric, 4)))"
)


@router.get(
    "/closed", response_model=ClosedIncidents, summary="Search the closed incidents"
)
async def closed_incidents(
    user: StaffUser,
    db: DatabaseDep,
    q: Annotated[str, Query(max_length=200)] = "",
    band: Annotated[Literal["high", "medium", "low"] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> ClosedIncidents:
    """The closed incidents visible to the caller whose place says ``q``, a page at a
    time. The console listed the newest 200 and searched among those (v1.12.75)."""
    conditions, params = _listed_to(user)
    conditions.append("a.status = 'closed'")
    said = " ".join(q.split())
    if said:
        # As the console says it in Tagalog.
        if said.lower().startswith("malapit sa "):
            said = f"Near {said[11:]}"
        params.append(said)
        conditions.append(f"strpos(lower({_PLACE_SQL}), lower(${len(params)})) > 0")
    found = " and ".join(conditions)
    bands = {
        r["band"]: int(r["found"])
        for r in await db.fetch(
            "select a.confidence_band::text as band, count(*) as found "
            f"from public.areas a where {found} group by 1",
            *params,
        )
    }
    total = sum(bands.values()) if band is None else bands.get(band, 0)
    if band is not None:
        params.append(band)
        found += f" and a.confidence_band::text = ${len(params)}"
    rows = await db.fetch(
        f"""
        with page as (
            select a.id from public.areas a where {found}
             order by a.reported_at desc, a.id
             limit ${len(params) + 1} offset ${len(params) + 2}
        )
        select {_SUMMARY_COLS}
          from page join public.areas a on a.id = page.id
         order by a.reported_at desc, a.id
        """,
        *params,
        limit,
        offset,
    )
    return ClosedIncidents(total=total, bands=bands, items=await _as_seen_by(db, user, rows))


@router.get("/stats", response_model=IncidentStats, summary="Responder dashboard counters")
async def incident_stats(user: StaffUser, db: DatabaseDep) -> IncidentStats:
    """Live counters for the responder dashboard, scoped to the caller's visibility."""
    agencies = visible_agencies(user)
    world = same_world_sql(user.is_practice, "")
    if agencies is None:  # admin: everything of their kind (v1.12.54)
        active = await db.fetchval(
            f"select count(*) from public.areas where {active_area_sql()} and {world}"
        )
        pending = await db.fetchval(
            f"select count(*) from public.areas where status = 'reported' and {world}"
        )
        pending_reports = await db.fetchval(
            f"select count(*) from public.areas a where {report_due_sql('a')} "
            f"and {same_world_sql(user.is_practice, 'a')}"
        )
    elif not agencies:
        active = 0
        pending = 0
        pending_reports = 0
    else:
        visible = (
            "exists (select 1 from public.area_reports ar "
            "join public.reports r on r.id = ar.report_id "
            "where ar.area_id = a.id and r.selected_agencies && $1::public.agency_type[])"
            f" and {same_world_sql(user.is_practice, 'a')}"
        )
        active = await db.fetchval(
            f"select count(*) from public.areas a "
            f"where {active_area_sql('a')} and {visible}",
            agencies,
        )
        pending = await db.fetchval(
            f"select count(*) from public.areas a where a.status = 'reported' and {visible}",
            agencies,
        )
        pending_reports = await db.fetchval(
            f"select count(*) from public.areas a where {report_due_sql('a')} and {visible}",
            agencies,
        )

    my_agency = user.agency_type
    if my_agency:
        deployed = await db.fetchval(
            "select count(distinct d.responder_id) from public.dispatch_logs d "
            "join public.users u on u.id = d.responder_id "
            "where d.status = 'active' and u.agency_type = $1::public.agency_type "
            f"and {recipients_sql(user.is_practice, 'u')}",
            my_agency,
        )
        roster = await db.fetchval(
            "select count(*) from public.users "
            "where role = 'response_team' and agency_type = $1::public.agency_type",
            my_agency,
        )
    else:
        deployed = await db.fetchval(
            "select count(distinct responder_id) from public.dispatch_logs where status = 'active'"
        )
        roster = await db.fetchval(
            "select count(*) from public.users where role = 'response_team'"
        )

    deployed_n = int(deployed or 0)
    return IncidentStats(
        active_incidents=int(active or 0),
        pending_verify=int(pending or 0),
        units_deployed=deployed_n,
        units_standby=max(int(roster or 0) - deployed_n, 0),
        pending_reports=int(pending_reports or 0),
    )


@router.get(
    "/statistics",
    response_model=IncidentStatistics,
    summary="The Admin Dashboard's statistics",
)
async def get_incident_statistics(
    admin: AdminUser,
    db: DatabaseDep,
    days: Annotated[int, Query()] = 30,
    scope: Annotated[StatisticsScope | None, Query()] = None,
) -> IncidentStatistics:
    """7, 30 or 90 days of fires against the period before (v1.12.50).

    An organization's Admin reads its own unless it asks for ``all``; the
    central hub and the system Admin always all.
    """
    if days not in PERIODS:
        raise BadRequestError("Choose 7, 30 or 90 days.", details={"field": "days"})
    return await incident_statistics(db, admin, days, scope)


# A run's arrival: this unit's own (v1.12.56), or for a run before that, the
# incident's first arrival if the unit was still going then.
_RUNS_CTE = """
    with runs as (
        select d.id as dispatch_id, d.area_id, d.status::text as dispatch_status,
               d.dispatched_at, coalesce(d.withdrawn_at, d.completed_at) as ended_at,
               coalesce(
                   (to_jsonb(d) ->> 'arrived_at')::timestamptz,
                   case when a.arrived_at is not null
                         and coalesce(d.withdrawn_at, d.completed_at, 'infinity')
                             >= a.arrived_at
                        then greatest(a.arrived_at, d.dispatched_at) end
               ) as arrived_at,
               a.designation, a.status::text as status, a.is_practice,
               to_jsonb(a) ->> 'fire_type' as fire_type,
               to_jsonb(a) ->> 'fire_subtype' as fire_subtype,
               to_jsonb(a) ->> 'place_line' as place_line
          from public.dispatch_logs d
          join public.areas a on a.id = d.area_id
         where d.responder_id = $1
    )
"""

_MANILA = timedelta(hours=8)


def _month_start(now: datetime) -> datetime:
    """The start of this calendar month in Manila (UTC+8, no daylight saving)."""
    local = (now.astimezone(UTC) + _MANILA).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    return local - _MANILA


@router.get("/runs", response_model=RunsResponse, summary="My runs: the incidents I went to")
async def my_runs(
    user: StaffUser,
    db: DatabaseDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> RunsResponse:
    """The caller's own runs, newest first, with this month's counts (Figma RES-12).

    A run is one dispatch of theirs. Arrived: the unit got there. Stood down: it
    ended before the unit arrived. A run still going counts in This month only.
    """
    rows = await db.fetch(
        f"{_RUNS_CTE} select * from runs order by dispatched_at desc limit $2",
        user.id,
        limit,
    )
    counts = await db.fetchrow(
        f"""
        {_RUNS_CTE}
        select count(*) as this_month,
               count(*) filter (where arrived_at is not null) as arrived,
               count(*) filter (where arrived_at is null
                                  and dispatch_status <> 'active') as stood_down
          from runs
         where dispatched_at >= $2
        """,
        user.id,
        _month_start(datetime.now(UTC)),
    )
    return RunsResponse(
        this_month=int(counts["this_month"]) if counts else 0,
        arrived=int(counts["arrived"]) if counts else 0,
        stood_down=int(counts["stood_down"]) if counts else 0,
        runs=[RunItem.model_validate(dict(r)) for r in rows],
    )


@router.get(
    "/{incident_id}",
    response_model=IncidentDetail,
    summary="Get one incident with its reports",
)
async def get_incident(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> IncidentDetail:
    """Return one incident (lifecycle + confidence + member reports), visibility-checked."""
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    return await build_incident_detail(db, incident_id, user)


@router.get(
    "/{incident_id}/reports",
    response_model=list[IncidentReportDetail],
    summary="List an incident's member reports (reviewer view)",
)
async def list_incident_reports(
    incident_id: UUID, user: StaffUser, db: DatabaseDep, storage: StorageClientDep
) -> list[IncidentReportDetail]:
    """Member reports with the reporter's name and a signed photo URL (sub-admin review).

    Who reported, their photos and where they stood are for the agencies the
    incident asked for: an Admin whose organisation was not asked follows the
    incident without them (pass 6 A25).
    """
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    await assert_admin_routed(db, incident_id, user, "see who reported it")
    rows = await db.fetch(
        """
        select r.id, r.reporter_id, u.full_name as reporter_name, r.photo_url,
               r.device_lat, r.device_lng, r.has_exif, r.gps_discrepancy_flag,
               r.user_verified_percent, r.selected_agencies::text[] as selected_agencies,
               r.notes, r.created_at, r.device_gps_accuracy_m, r.place_by_hand,
               r.place_mocked, r.written_at, u.phone, u.phone_verified
        from public.area_reports ar
        join public.reports r on r.id = ar.report_id
        left join public.users u on u.id = r.reporter_id
        where ar.area_id = $1
        order by r.created_at asc
        """,
        incident_id,
    )
    # Prank strikes (v1.12.41): each report's own, and how many its reporter
    # has in effect. Looked up apart, so the list stands if the lookup fails.
    marks: dict[UUID, Any] = {}
    counts: dict[UUID, int] = {}
    try:
        for m in await db.fetch(
            "select report_id, id, step, status from public.report_strikes "
            "where report_id = any($1::uuid[])",
            [r["id"] for r in rows],
        ):
            marks[m["report_id"]] = m
        counts = await report_strikes.strike_counts(db, rows)
    except Exception:
        log.error("incident_report_strikes_failed", incident_id=str(incident_id), exc_info=True)
    items: list[IncidentReportDetail] = []
    for r in rows:
        signed: str | None = None
        if r["photo_url"]:
            try:
                signed = await storage.create_signed_url(
                    bucket="incident-photos", path=r["photo_url"]
                )
            except ExternalServiceError:
                signed = None
        data = dict(r)
        data.pop("phone", None)
        data.pop("phone_verified", None)
        data["photo_url"] = signed
        data["selected_agencies"] = list(r["selected_agencies"] or [])
        mark = marks.get(r["id"])
        if mark is not None:
            data.update(
                strike_id=mark["id"], strike_step=mark["step"], strike_status=mark["status"]
            )
        if r["reporter_id"] is not None:
            data["reporter_strikes"] = counts.get(r["reporter_id"], 0)
        items.append(IncidentReportDetail.model_validate(data))
    return items


# --------------------------------------------------------------------------- #
# Lifecycle decision transitions (v11 Section 2.5)
# --------------------------------------------------------------------------- #
# v11 replaced /verify with the collapsed Accept below: verifying and rolling
# were one decision in practice, and splitting them made responders wait for a
# coordinator to be free. See accept_incident.


async def _strike_first_report(
    conn: asyncpg.Connection,
    request: Request | None,
    user: AuthenticatedUser,
    incident_id: UUID,
    *,
    reason: str,
    serious: bool,
    source: str,
) -> report_strikes.Strike | None:
    """A prank: a strike on the first citizen's report of this incident.

    In a savepoint: the reject or decline stands even if the strike cannot be
    given (a report two Areas share, already marked; or a fault). ``source``
    says which act gave it, in the audit row.
    """
    first = await conn.fetchval(
        """
        select r.id from public.area_reports ar
        join public.reports r on r.id = ar.report_id
        join public.users u on u.id = r.reporter_id
        where ar.area_id = $1 and u.role = 'general_user'
        order by r.created_at
        limit 1
        """,
        incident_id,
    )
    if first is None:
        return None
    try:
        async with conn.transaction():
            strike = await report_strikes.give(
                conn,
                report_id=first,
                reason=reason,
                serious=serious,
                giver=user,
            )
            await record_audit(
                conn, request, user,
                action="report_strike.give", entity_type="report_strike",
                entity_id=strike.id, area_id=incident_id,
                metadata={
                    "step": strike.step,
                    "serious": strike.serious,
                    "awaiting_check": strike.status == "awaiting_confirmation",
                    "from": source,
                },
            )
    except ConflictError:
        return None
    except Exception:
        log.error(f"{source}_strike_failed", incident_id=str(incident_id), exc_info=True)
        return None
    return strike


@router.post(
    "/{incident_id}/reject",
    response_model=IncidentDetail,
    summary="Reject an incident as a false report (sub-admin)",
)
async def reject_incident(
    incident_id: UUID,
    payload: IncidentRejectRequest,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> IncidentDetail:
    """Reject an incident (invalid / false report). Coordinating sub-admins, or admin.

    Open from reported, verified and en_route (v12 Section 2.5.3): a verify can
    be a slip of the thumb, and undoing it must not depend on nobody having set
    off yet. Anyone responding is released in the same transaction. Once someone
    is on scene it is fire out instead, with the false-alarm flag on the report.

    Until somebody goes it is for the stations the fire alerted and the central
    hub's Admin, and after that for the organizations that are going.
    """
    assert_coordinator(user, "reject incidents")
    current = await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    assert_transition(current, "rejected")
    await _assert_alerted(db, incident_id, user, "reject it")
    async with db.acquire() as conn, conn.transaction():
        current = await _lock_status(conn, incident_id)
        assert_transition(current, "rejected")
        await _assert_no_others_crew(conn, incident_id, user, "reject it")
        await _assert_reports_seen(conn, incident_id, payload.reports_seen)
        _assert_status_seen(current, payload.status_seen)
        await conn.execute(
            """
            update public.areas
               set status = 'rejected', rejected_by = $2, rejection_reason = $3
             where id = $1
            """,
            incident_id,
            user.id,
            payload.reason,
        )
        # Anyone already on the way is released: their GPS stops being taken
        # (no active dispatch) and their app tells them to stand down.
        released = await conn.fetch(
            """
            update public.dispatch_logs
               set status = 'withdrawn', withdrawn_at = now()
             where area_id = $1 and status = 'active'
            returning id
            """,
            incident_id,
        )
        await _audit_transition(
            conn, request, user, incident_id,
            action="incident.reject", before=current, after="rejected",
            metadata={
                "reason": payload.reason,
                "responders_released": len(released),
                "prank": payload.prank,
            },
        )
        # "Prank or malicious" (v1.12.41): the first resident's report gets a
        # strike, and they read the reason. An honest mistake gets none, and
        # neither do the neighbours who answered "Do you see it too?".
        strike: report_strikes.Strike | None = None
        if payload.prank:
            strike = await _strike_first_report(
                conn, request, user, incident_id,
                reason=payload.reason, serious=payload.serious, source="reject",
            )
    log.info("incident_rejected", incident_id=str(incident_id), user_id=str(user.id))
    detail = await finish_incident_change(
        db, incident_id, "incident_rejected", skip_reporter=user.id
    )
    if strike is not None:
        await report_strikes.tell(db, strike, "given")
    return detail


@router.post(
    "/{incident_id}/decline",
    response_model=IncidentDetail,
    summary="Decline on scene: no fire found (a unit of a fire team going to it)",
)
async def decline_incident(
    incident_id: UUID,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
    storage: StorageClientDep,
    category: Annotated[
        DeclineCategory,
        Form(description="prank, already_extinguished, wrong_address or other"),
    ],
    narrative: Annotated[
        str, Form(min_length=1, max_length=1000, description="What the unit found instead")
    ],
    photo: Annotated[
        UploadFile | None, File(description="Optional photo, JPEG/PNG <=5MB")
    ] = None,
) -> IncidentDetail:
    """Close the incident as Declined: the unit found no fire (Figma RES-15 to 17).

    A unit of a fire team going to it (an active dispatch) decides at the scene,
    while it is on the way or on scene and before anyone has said what is
    burning (409 ``fire_confirmed`` after). One transaction: the status, the
    decline report, every unit's dispatch completed (their location sharing
    stops), and the audit row with the report's words. Every organisation that
    saw the incident reads it; the citizens who reported hear "No emergency
    found". A prank gives the first citizen's report a strike, as a
    Coordinator's reject does. No Post-Incident Report and no CIAR follow.
    """
    text = " ".join(narrative.split())
    if len(text) < 3:
        raise BadRequestError(
            "Say what you found, in a few words.", error_code="narrative_required"
        )
    current = await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    if user.agency_type not in FIRE_AGENCIES:
        raise ForbiddenError(
            "Only a fire team at the scene can close it as no fire.",
            error_code="fire_team_only",
        )
    if await _active_dispatch_id(db, incident_id, user.id) is None:
        raise ConflictError(
            "Tap I am going first: only a unit going to this fire can decline it.",
            error_code="not_going",
        )
    assert_transition(current, "declined")
    photo_bytes: bytes | None = None
    photo_type = "image/jpeg"
    if photo is not None and photo.filename:
        photo_bytes = await photo.read()
        if photo.content_type not in ("image/jpeg", "image/png"):
            raise BadRequestError("Photo must be JPEG or PNG.")
        if len(photo_bytes) > get_settings().report_max_photo_bytes:
            raise BadRequestError("Photo exceeds the 5 MB limit.")
        validate_image(photo_bytes)
        photo_type = photo.content_type
    photo_path: str | None = None
    if photo_bytes is not None:
        ext = ".png" if photo_type == "image/png" else ".jpg"
        photo_path = f"{user.id}/decline-{incident_id}{ext}"
        await storage.upload(
            bucket="incident-photos",
            path=photo_path,
            content=photo_bytes,
            content_type=photo_type,
        )
    strike: report_strikes.Strike | None = None
    async with db.acquire() as conn, conn.transaction():
        current = await _lock_status(conn, incident_id)
        assert_transition(current, "declined")
        burning = await conn.fetchval(
            "select to_jsonb(a) ->> 'fire_type' from public.areas a where a.id = $1",
            incident_id,
        )
        if burning is not None:
            raise ConflictError(
                "A unit on scene already said what is burning, so it cannot be "
                "closed as no fire. Talk to your Captain.",
                error_code="fire_confirmed",
            )
        await conn.execute(
            "update public.areas set status = 'declined' where id = $1", incident_id
        )
        await conn.execute(
            """
            insert into public.decline_reports
                (area_id, declined_by, organization_id, category, narrative, photo_path)
            values ($1, $2, $3, $4, $5, $6)
            """,
            incident_id,
            user.id,
            user.primary_org_id,
            category,
            text,
            photo_path,
        )
        # The unit that declines is at the scene.
        await _stamp_arrival(conn, incident_id, user.id)
        completed = await conn.fetch(
            """
            update public.dispatch_logs
               set status = 'completed', completed_at = now()
             where area_id = $1 and status = 'active'
            returning id
            """,
            incident_id,
        )
        await _audit_transition(
            conn, request, user, incident_id,
            action="incident.decline", before=current, after="declined",
            metadata={
                "category": category,
                "narrative": text,
                "photo": photo_path is not None,
                "responders_completed": len(completed),
            },
        )
        if category == "prank":
            strike = await _strike_first_report(
                conn, request, user, incident_id,
                reason=text, serious=False, source="decline",
            )
    log.info(
        "incident_declined",
        incident_id=str(incident_id),
        user_id=str(user.id),
        category=category,
    )
    detail = await finish_incident_change(
        db, incident_id, "incident_declined", skip_reporter=user.id
    )
    if strike is not None:
        await report_strikes.tell(db, strike, "given")
    return detail


@router.post(
    "/{incident_id}/resolve",
    response_model=IncidentDetail,
    summary="Mark the fire out (sub-admin)",
)
async def resolve_incident(
    incident_id: UUID,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> IncidentDetail:
    """Fire out: end the response and open the Post-Incident Report step.

    Completes any still-active responder attachments. Fire out ends the
    response, not the incident: it passes through 'fire_out' (stamping
    resolved_at, whose column name v11 left alone) straight into
    'post_incident_report', where it waits in the captain's tray until the report
    is filed (Section 2.5.3). Both transitions are validated here and applied as
    two updates in one transaction with the audit row, so each passes through the
    database's own sequencing constraints and nothing observes the incident
    half-moved or unrecorded.
    """
    assert_coordinator(user, "mark incidents fire out")
    current = await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    await assert_org_going(db, incident_id, user, "mark it fire out")
    assert_transition(current, "fire_out")
    assert_transition("fire_out", "post_incident_report")
    async with db.acquire() as conn, conn.transaction():
        current = await _lock_status(conn, incident_id)
        assert_transition(current, "fire_out")
        await conn.execute(
            "update public.areas set status = 'fire_out', resolved_by = $2 where id = $1",
            incident_id,
            user.id,
        )
        await conn.execute(
            "update public.areas set status = 'post_incident_report' where id = $1",
            incident_id,
        )
        completed = await conn.fetch(
            """
            update public.dispatch_logs
               set status = 'completed', completed_at = now()
             where area_id = $1 and status = 'active'
            returning id
            """,
            incident_id,
        )
        await _audit_transition(
            conn, request, user, incident_id,
            action="incident.resolve", before=current, after="post_incident_report",
            metadata={"passed_through": "fire_out", "responders_completed": len(completed)},
        )
    log.info("incident_resolved", incident_id=str(incident_id), user_id=str(user.id))
    return await finish_incident_change(
        db, incident_id, "incident_resolved", skip_reporter=user.id
    )


# --------------------------------------------------------------------------- #
# Seen (PRD v14 §4.13.2) — stops a coordinator's reminder pings
# --------------------------------------------------------------------------- #
@router.post(
    "/{incident_id}/seen",
    response_model=MessageResponse,
    summary="I have seen this incident: stop my reminder pings for it",
)
async def mark_incident_seen(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> MessageResponse:
    """Stop the caller's reminder pings for this incident.

    The app calls it when a coordinator taps the push or opens the incident.
    Anyone on staff may call it; for someone with no pings running it changes
    nothing, so it is safe to call on every open.
    """
    stopped = await stop_pings(db, incident_id, user.id, "opened")
    if stopped:
        log.info("coordinator_pings_stopped", area_id=str(incident_id), user_id=str(user.id))
    return MessageResponse(message="Reminders stopped." if stopped else "No reminders running.")


# --------------------------------------------------------------------------- #
# Verify (v12 Section 2.5.1) — /accept is the same act, kept for the consoles
# --------------------------------------------------------------------------- #
@router.post(
    "/{incident_id}/verify",
    response_model=IncidentDetail,
    summary="Verify an incident: the first verify marks it real; it sends nobody",
)
@router.post(
    "/{incident_id}/accept",
    response_model=IncidentDetail,
    summary="Accept (verify) an incident — the same act as /verify",
)
async def accept_incident(
    incident_id: UUID, request: Request, user: StaffUser, db: DatabaseDep
) -> IncidentDetail:
    """Verify an incident. The first verify moves it; later ones record participation.

    v12 separates verifying from responding. The **first** verify on an Area
    moves it ``reported -> verified`` and nothing more: it says the fire is
    real, and it is what makes the incident open to anyone who decides to go
    (``/self-dispatch``). Responders, captains and Admin may all verify; whoever
    gets there first wins, and the row lock plus the partial unique index on
    ``is_first`` settle a race between two of them in the database.

    A **later** press by a captain or Admin writes its own row and audit entry
    but leaves the status alone — the agency saying "we see it too". A
    responder who finds it already verified is told to respond instead: for
    them the next act is going, not acknowledging. Pressing twice as the same
    person is a no-op (unique on ``(area_id, user_id)``).
    """
    assert_can_verify(user)
    _assert_admin_may_acknowledge(user)
    current = await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    await assert_admin_routed(db, incident_id, user, "acknowledge it")
    agency = acting_agency(user)
    if current in OFF_FEED_STATUSES:
        raise ConflictError(
            "This incident is no longer live, so there is nothing to accept.",
            details={"current_status": current},
        )

    moved = False
    async with db.acquire() as conn, conn.transaction():
        current = await _lock_status(conn, incident_id)
        if current in OFF_FEED_STATUSES:
            raise ConflictError(
                "This incident is no longer live, so there is nothing to accept.",
                details={"current_status": current},
            )
        already = await conn.fetchval(
            "select exists (select 1 from public.area_acceptances "
            "where area_id = $1 and user_id = $2)",
            incident_id,
            user.id,
        )
        if not already:
            is_first = not await conn.fetchval(
                "select exists (select 1 from public.area_acceptances "
                "where area_id = $1 and is_first)",
                incident_id,
            )
            if not is_first and user.role == "response_team":
                raise ConflictError(
                    "This incident is already verified. If you are going, respond "
                    "to it.",
                    details={"current_status": current},
                )
            if is_first:
                # reported -> verified. Nobody is on the way yet: that is the
                # first responder's call (self_dispatch), not the verifier's.
                assert_transition(current, "verified")
                await conn.execute(
                    "update public.areas set status = 'verified', verified_by = $2 "
                    "where id = $1",
                    incident_id,
                    user.id,
                )
                moved = True
            # An organisation's Admin records its organisation's agency: the
            # row then counts for that agency and team like its Coordinators'.
            # The central hub's Fire Volunteer and medical members (19 Nov
            # 2026's "unexpected error") are kept, organisation or not.
            await insert_acceptance(conn, incident_id, user, agency, is_first=is_first)
            if moved:
                await _audit_transition(
                    conn, request, user, incident_id,
                    action="incident.verify", before=current, after="verified",
                    metadata={"agency": agency, "role": user.role},
                )
            else:
                await record_audit(
                    conn,
                    request,
                    user,
                    action="incident.accept.participate",
                    entity_type="area",
                    entity_id=incident_id,
                    area_id=incident_id,
                    metadata={
                        "agency": agency,
                        "first_accept": False,
                        "status_at_accept": current,
                    },
                )
    log.info(
        "incident_verified" if moved else "incident_accepted",
        incident_id=str(incident_id),
        user_id=str(user.id),
        agency=agency,
        moved_status=moved,
    )
    return await finish_incident_change(
        db,
        incident_id,
        "incident_verified" if moved else "incident_accepted",
        skip_reporter=user.id,
    )


# --------------------------------------------------------------------------- #
# Dispatch (Section 9 — manual + self-select)
# --------------------------------------------------------------------------- #
@router.get(
    "/{incident_id}/available-responders",
    response_model=list[AvailableResponder],
    summary="List response_team users a sub-admin can dispatch (crew picker)",
)
async def list_available_responders(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> list[AvailableResponder]:
    """Response_team users for the manual-dispatch picker (agency-scoped; admin sees all)."""
    assert_coordinator(user, "dispatch responders")
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)

    params: list[Any] = [incident_id]
    agency_filter = ""
    if user.role == "sub_admin" and user.agency_type is not None:
        params.append(user.agency_type)
        agency_filter = f"and u.agency_type = ${len(params)}::public.agency_type"

    rows = await db.fetch(
        f"""
        select u.id, u.full_name, u.agency_type::text as agency_type,
               u.primary_org_id as organization_id,
               exists(
                   select 1 from public.dispatch_logs d
                   where d.responder_id = u.id and d.status = 'active'
               ) as is_busy,
               exists(
                   select 1 from public.dispatch_logs d
                   where d.responder_id = u.id and d.status = 'active' and d.area_id = $1
               ) as on_this_incident
        from public.users u
        where u.role = 'response_team' {agency_filter}
        order by u.full_name nulls last
        """,
        *params,
    )
    return [AvailableResponder.model_validate(dict(r)) for r in rows]


def _assert_attachable(current: str) -> None:
    """Raise 409 unless someone may respond to an incident in ``current`` status."""
    if current in _RESPONDER_ATTACHABLE:
        return
    raise ConflictError(
        "Verify this incident before responding to it."
        if current == "reported"
        else f"This incident is '{current}', so nobody can respond to it now.",
        details={"current_status": current, "allowed_when": list(_RESPONDER_ATTACHABLE)},
    )


_ALREADY_RESPONDING = "You are already responding to this incident."


# v11 removed manual dispatch (Section 2.5). Choosing a truck and a crew while
# an incident was live was the largest source of paperwork during the response;
# that record now belongs to the Post-Incident Report, filed afterwards from
# memory of the scene. Responders self-select below instead.


@router.post(
    "/{incident_id}/self-dispatch",
    response_model=IncidentDetail,
    summary="Respond: commit to going to a verified incident",
)
async def self_dispatch(
    incident_id: UUID,
    payload: SelfDispatchRequest,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> IncidentDetail:
    """Respond: a responder or a coordinator commits to going (v12 Section 2.5.2).

    Any responder, and any Fire Volunteer or BFP coordinator, may respond to an
    incident their agency can see once it is verified — not only the captain it
    was meant for. Several may respond to one fire (several trucks); nobody may
    respond to the same fire twice. The **first** to respond moves the incident
    ``verified -> en_route``, which is when the reporter sees "On the way".

    Responding is also what makes the person's GPS fixes acceptable and the
    Arrived button theirs. The status is read under the row lock, and the
    active-response check is repeated there; the partial unique index on
    dispatch_logs (one active response per person per incident) settles any
    race the lock does not, as a 409 rather than an error.

    They go as their own organization, whatever the request names, and leave a
    fire they were going to before (v1.12.74, app/services/crews.py).
    """
    assert_can_respond(user)
    current = await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    _assert_attachable(current)

    if await _active_dispatch_id(db, incident_id, user.id):
        raise ConflictError(_ALREADY_RESPONDING)

    org_id = user.primary_org_id
    moved = False
    left: list[crews.Left] = []
    try:
        async with db.acquire() as conn, conn.transaction():
            going_to = await crews.on_duty(conn, user)
            current = (await crews.hold(conn, {incident_id, *going_to}))[incident_id]
            _assert_attachable(current)
            if incident_id in going_to:
                raise ConflictError(_ALREADY_RESPONDING)
            left = await crews.leave(
                conn, request, user, why="another_fire", person=user.id, but=incident_id
            )
            dispatch_id = await conn.fetchval(
                """
                insert into public.dispatch_logs
                    (area_id, responder_id, organization_id, dispatch_type,
                     dispatched_by, status, notes, vehicle_name)
                values ($1, $2, $3, 'self_select', null, 'active', $4, $5)
                returning id
                """,
                incident_id,
                user.id,
                org_id,
                payload.notes,
                (payload.vehicle_name or "").strip() or None,
            )
            if current == "verified":
                # The first to respond: now the reporter sees "On the way".
                assert_transition(current, "en_route")
                await conn.execute(
                    "update public.areas set status = 'en_route' where id = $1",
                    incident_id,
                )
                moved = True
                await _audit_transition(
                    conn, request, user, incident_id,
                    action="incident.en_route", before=current, after="en_route",
                    metadata={"first_responder": True, "dispatch_id": str(dispatch_id)},
                )
            await record_audit(
                conn,
                request,
                user,
                action="incident.self_dispatch",
                entity_type="area",
                entity_id=incident_id,
                area_id=incident_id,
                metadata={
                    "dispatch_id": str(dispatch_id),
                    "organization_id": str(org_id) if org_id else None,
                    "status_at_join": current,
                    "role": user.role,
                    "vehicle_name": (payload.vehicle_name or "").strip() or None,
                },
            )
    except asyncpg.UniqueViolationError as exc:
        raise ConflictError(_ALREADY_RESPONDING) from exc
    log.info(
        "responder_self_dispatched",
        incident_id=str(incident_id),
        responder_id=str(user.id),
        role=user.role,
        moved_status=moved,
    )
    crews.tell(db, left, but=user.id)
    # Another unit on its way is no new stage: the tracker shows it, and nobody's
    # phone goes off (v1.12.65; it played the nearby alert).
    return await finish_incident_change(
        db,
        incident_id,
        "incident_en_route" if moved else "responder_dispatched",
        skip_reporter=user.id,
    )


@router.get(
    "/{incident_id}/dispatches",
    response_model=list[DispatchItem],
    summary="List dispatches for an incident",
)
async def list_dispatches(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> list[DispatchItem]:
    """List every dispatch (active/withdrawn/completed) assigned to an incident."""
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    rows = await db.fetch(
        """
        select d.id, d.area_id, d.responder_id, u.full_name as responder_name,
               coalesce(d.organization_id, u.primary_org_id) as organization_id,
               o.name as organization_name,
               d.dispatch_type::text as dispatch_type, d.dispatched_by,
               d.status::text as status, d.dispatched_at, d.withdrawn_at, d.completed_at,
               (to_jsonb(d) ->> 'arrived_at')::timestamptz as arrived_at,
               d.vehicle_name, d.crew_role, d.notes
        from public.dispatch_logs d
        left join public.users u on u.id = d.responder_id
        left join public.organizations o
               on o.id = coalesce(d.organization_id, u.primary_org_id)
        where d.area_id = $1
        order by d.dispatched_at asc
        """,
        incident_id,
    )
    return [DispatchItem.model_validate(dict(r)) for r in rows]


@router.post(
    "/{incident_id}/withdraw",
    response_model=IncidentDetail,
    summary="I can't go after all",
)
async def withdraw_from_incident(
    incident_id: UUID, request: Request, user: StaffUser, db: DatabaseDep
) -> IncidentDetail:
    """Take back "I am going", until one's own arrival (v1.12.74).

    v11 had removed it with manual dispatch, for the report afterwards says who
    went. But while somebody seems to be on the way, nobody else is asked. If
    nobody else is going, the fire is open again and its stations hear of it
    once more (app/services/crews.py). 409 ``not_going``, or ``already_there``.
    """
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    async with db.acquire() as conn, conn.transaction():
        await _lock_status(conn, incident_id)
        mine = await conn.fetchrow(
            "select arrived_at from public.dispatch_logs "
            "where area_id = $1 and responder_id = $2 and status = 'active'",
            incident_id,
            user.id,
        )
        if mine is None:
            raise ConflictError("You are not going to this fire.", error_code="not_going")
        if mine["arrived_at"] is not None:
            raise ConflictError(
                "You are at the fire already. Its Coordinator marks it fire out.",
                error_code="already_there",
            )
        left = await crews.leave(
            conn, request, user, why="cannot_come", person=user.id, only=incident_id
        )
    crews.tell(db, left, but=user.id)
    return await build_incident_detail(db, incident_id, user)


# --------------------------------------------------------------------------- #
# Response progression (Section 9 — responder self-advance)
# --------------------------------------------------------------------------- #
# v11 has no /en-route: the first Accept carries the incident through verified
# into en_route in one transaction (Section 2.5.1), so responders are already
# rolling by the time they open the incident. Arrived is the next thing they
# press.


@router.post(
    "/{incident_id}/arrived",
    response_model=IncidentDetail,
    summary="Mark responders arrived on scene",
)
async def mark_arrived(
    incident_id: UUID, request: Request, user: StaffUser, db: DatabaseDep
) -> IncidentDetail:
    """Advance an en_route incident to arrived: whoever is going, or a coordinator
    of an organization that is.

    A unit that gets there after the first (v1.12.56): the incident is already
    on scene, so only this unit's own arrival is recorded, for its Runs, and
    the incident comes back unchanged. Without a dispatch of its own that is
    still the 409 it always was.
    """
    current = await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    await _assert_going(db, incident_id, user, "mark it arrived")
    if current == "arrived":
        async with db.acquire() as conn:
            if await _stamp_arrival(conn, incident_id, user.id):
                log.info("unit_arrived", incident_id=str(incident_id), user_id=str(user.id))
                return await build_incident_detail(db, incident_id, user)
    assert_transition(current, "arrived")
    async with db.acquire() as conn, conn.transaction():
        current = await _lock_status(conn, incident_id)
        assert_transition(current, "arrived")
        await conn.execute(
            "update public.areas set status = 'arrived' where id = $1", incident_id
        )
        await _stamp_arrival(conn, incident_id, user.id)
        await _audit_transition(
            conn, request, user, incident_id,
            action="incident.arrived", before=current, after="arrived",
        )
    log.info("incident_arrived", incident_id=str(incident_id), user_id=str(user.id))
    return await finish_incident_change(
        db, incident_id, "incident_arrived", skip_reporter=user.id
    )


@router.post(
    "/{incident_id}/fire-type",
    response_model=IncidentDetail,
    summary="Say what is burning (on scene)",
)
async def set_fire_type(
    incident_id: UUID,
    payload: FireTypeRequest,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> IncidentDetail:
    """Record what is burning, and its subtype where it has them (PRD v14 §4.5.3).

    "What's burning?" is asked once the unit is on scene, before the on-scene
    requests unlock (Figma C18 / R08b); a later answer corrects it, up to the
    Post-Incident Report. A fire team's Coordinator, or a Responder of it
    going to it, may set it — the first fire team to answer; after that only
    that team corrects it (v1.12.29: 403 ``fire_team_only``, 409
    ``fire_type_answered``). Before arrival it is a 409 ``not_on_scene``; a
    subtype that is not the type's own is a 400.
    """
    subtype = validate_fire_type(payload.fire_type, payload.fire_subtype)
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    await _assert_going(db, incident_id, user, "say what is burning")
    assert_may_answer(
        agency=user.agency_type,
        org_id=user.primary_org_id,
        answered_by_org=None,
        answered_by_name=None,
    )
    async with db.acquire() as conn, conn.transaction():
        current = await _lock_status(conn, incident_id)
        if current not in ON_SCENE_STATUSES:
            raise ConflictError(
                "Say what is burning once you are on scene.",
                error_code="not_on_scene",
                details={"status": current},
            )
        before = await conn.fetchrow(
            "select fire_type, fire_subtype from public.areas where id = $1", incident_id
        )
        answered = await conn.fetchrow(
            """
            select u.primary_org_id as org_id, o.name as org_name
              from public.areas a
              join public.users u on u.id = a.fire_type_set_by
              left join public.organizations o on o.id = u.primary_org_id
             where a.id = $1 and a.fire_type is not null
            """,
            incident_id,
        )
        if answered is not None:
            assert_may_answer(
                agency=user.agency_type,
                org_id=user.primary_org_id,
                answered_by_org=answered["org_id"],
                answered_by_name=answered["org_name"],
            )
        else:
            # Who arrived first: whoever moved the Area to On scene (v1.12.52).
            first = await conn.fetchrow(
                """
                select u.primary_org_id as org_id, u.agency_type::text as agency,
                       o.name as org_name, a.arrived_at, now() as now
                  from public.audit_logs l
                  join public.users u on u.id = l.actor_user_id
                  left join public.organizations o on o.id = u.primary_org_id
                  join public.areas a on a.id = l.area_id
                 where l.area_id = $1 and l.action = 'incident.arrived'
                 order by l.created_at
                 limit 1
                """,
                incident_id,
            )
            if first is not None:
                assert_first_on_scene(
                    org_id=user.primary_org_id,
                    first_org=first["org_id"],
                    first_org_name=first["org_name"],
                    first_agency=first["agency"],
                    arrived_at=first["arrived_at"],
                    now=first["now"],
                )
        await conn.execute(
            """
            update public.areas
               set fire_type = $2, fire_subtype = $3,
                   fire_type_set_by = $4, fire_type_set_at = now()
             where id = $1
            """,
            incident_id,
            payload.fire_type,
            subtype,
            user.id,
        )
        await record_audit(
            conn,
            request,
            user,
            action="incident.fire_type",
            entity_type="area",
            entity_id=incident_id,
            area_id=incident_id,
            before_state=dict(before) if before is not None else None,
            after_state={"fire_type": payload.fire_type, "fire_subtype": subtype},
        )
    log.info(
        "incident_fire_type",
        incident_id=str(incident_id),
        user_id=str(user.id),
        fire_type=payload.fire_type,
        fire_subtype=subtype,
    )
    return await finish_incident_change(db, incident_id, "incident_fire_type")


async def arrive_by_gps(
    db: Database, request: Request | None, user: AuthenticatedUser, incident_id: UUID
) -> bool:
    """Mark an en_route incident arrived when this responder's GPS puts them there.

    Runs after each recorded fix, from the HTTP route and the socket alike. The
    same transition as the Arrived button — same row lock, same audit action,
    same broadcast and reporter push — with the audit row saying it was the GPS
    and how close. Whichever of the two comes first wins; the other finds the
    status already moved and does nothing. Returns True if this call moved it.
    """
    distance = await gps_arrival_distance(db, incident_id, user.id)
    if distance is None:
        return False
    settings = get_settings()
    async with db.acquire() as conn, conn.transaction():
        current = await _lock_status(conn, incident_id)
        if current != "en_route":
            # Already on scene: this unit's own arrival, for its Runs (v1.12.56).
            if current == "arrived":
                await _stamp_arrival(conn, incident_id, user.id)
            return False
        await conn.execute(
            "update public.areas set status = 'arrived' where id = $1", incident_id
        )
        await _stamp_arrival(conn, incident_id, user.id)
        await _audit_transition(
            conn, request, user, incident_id,
            action="incident.arrived", before=current, after="arrived",
            metadata={
                "detected": "gps",
                "distance_m": round(distance, 1),
                "radius_m": settings.arrival_radius_meters,
                "fixes": settings.arrival_consecutive_fixes,
            },
        )
    log.info(
        "incident_arrived_by_gps",
        incident_id=str(incident_id),
        user_id=str(user.id),
        distance_m=round(distance, 1),
    )
    await finish_incident_change(db, incident_id, "incident_arrived", skip_reporter=user.id)
    return True


async def after_responder_fix(
    db: Database, request: Request | None, user: AuthenticatedUser, incident_id: UUID
) -> bool:
    """Everything a recorded fix sets off beyond the staff broadcast.

    Arrival first: if it fires, its status broadcast already carries a fresh
    tracking snapshot. Otherwise the fix alone refreshes Track It Live. Never
    raises — the fix is stored either way, and failing the request would only
    make the phone send it again.
    """
    try:
        if await arrive_by_gps(db, request, user, incident_id):
            return True
    except Exception:
        log.error("gps_arrival_failed", incident_id=str(incident_id), exc_info=True)
    await publish_tracking(db, incident_id)
    return False


# --------------------------------------------------------------------------- #
# Responder GPS stream (Section 8 — 5 s cadence; mirrors the WS 'location' frame)
# --------------------------------------------------------------------------- #
@router.post(
    "/{incident_id}/location",
    response_model=MessageResponse,
    summary="Post a responder GPS fix (5 s cadence)",
)
async def post_responder_location(
    incident_id: UUID,
    payload: ResponderLocationCreate,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> MessageResponse:
    """Append one GPS fix from the calling responder and broadcast it to subscribers.

    Whoever is responding streams: a responder, or a coordinator who went
    (v12). The active response is what authorises the fix.
    """
    if not can_respond(user):
        raise ForbiddenError("Only someone responding to the incident may stream location.")
    recorded = await record_responder_location(db, incident_id, user.id, payload)
    if not recorded:
        await _load_status(db, incident_id, user)  # 404 if the incident does not exist
        raise ForbiddenError("You have no active dispatch to this incident.")
    await broadcast_responder_location(
        incident_id,
        user.id,
        {
            "lat": payload.lat,
            "lng": payload.lng,
            "accuracy_m": payload.accuracy_m,
            "speed_mps": payload.speed_mps,
            "heading_deg": payload.heading_deg,
            "captured_at": payload.captured_at.isoformat(),
        },
    )
    log.info(
        "responder_location_posted",
        incident_id=str(incident_id),
        responder_id=str(user.id),
    )
    if await after_responder_fix(db, request, user, incident_id):
        return MessageResponse(message="Location recorded. You are on scene: marked Arrived.")
    return MessageResponse(message="Location recorded.")

@router.get(
    "/{incident_id}/responders/locations",
    response_model=list[ResponderLocationItem],
    summary="Latest known location per responder",
)
async def list_responder_locations(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> list[ResponderLocationItem]:
    """Return the most recent GPS fix for each responder on the incident (live map).

    An organisation's Admin sees its own units only (pass 6 A00, A30); the
    system Admin and the central hub see every unit.
    """
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    access = admin_access(user)
    own_org = (
        access.organization_id if access is not None and not access.governs_all else None
    )
    if access is not None and not access.governs_all and own_org is None:
        return []
    rows = await db.fetch(
        """
        select distinct on (l.responder_id)
               l.responder_id, l.lat, l.lng, l.accuracy_m, l.speed_mps, l.heading_deg,
               l.captured_at, l.created_at, l.dispatch_id
        from public.responder_locations l
        where l.area_id = $1
          and ($2::uuid is null or exists (
                select 1 from public.users u
                where u.id = l.responder_id and u.primary_org_id = $2))
        order by l.responder_id, l.created_at desc
        """,
        incident_id,
        own_org,
    )
    return [ResponderLocationItem.model_validate(dict(r)) for r in rows]


@router.get(
    "/{incident_id}/roll-call",
    response_model=RollCall,
    summary="The safety roll call and fire-out votes",
)
async def get_roll_call(incident_id: UUID, user: StaffUser, db: DatabaseDep) -> RollCall:
    """What citizens within 100 m said (v1.12.55; Figma C11c, C11d).

    Anyone who can see the incident reads the counts and the fire-out votes.
    Who asked for help, where and their number are for the team going to the
    fire: its Coordinator and units (answered "Coordinator and units on
    scene"). An Admin reads the count, never the person (v1.12.57; Figma
    ADM-26p). A citizen who asked and then said something else of themselves
    is no longer listed.
    """
    await _load_status(db, incident_id, user)
    await _assert_visible(db, incident_id, user)
    counts = await db.fetchrow(
        """
        select count(*) filter (where n.response::text = 'safe') as safe,
               count(*) filter (where n.response::text = 'need_help') as need_help,
               count(*) filter (where n.response::text = 'not_in_area') as not_in_area,
               max(n.responded_at) filter (
                   where n.response::text = any($2::text[])) as updated_at
        from public.neighborhood_notifications n
        where n.area_id = $1
        """,
        incident_id,
        list(ROLL_CALL_ANSWERS),
    )
    votes = await db.fetchrow(
        """
        select count(*) filter (
                   where v.voted_at > now() - make_interval(mins => $2::int)) as recent,
               max(v.voted_at) as last_at
        from public.fire_out_votes v
        where v.area_id = $1
        """,
        incident_id,
        FIRE_OUT_WINDOW_MINUTES,
    )
    going = user.role != "admin" and await org_is_going(db, incident_id, user)
    help_items: list[HelpRequestItem] = []
    if going:
        rows = await db.fetch(
            """
            select h.user_id,
                   coalesce(nullif(trim(u.full_name), ''), 'A citizen') as name,
                   coalesce(nullif(trim(u.phone), ''), nullif(trim(u.mobile), '')) as phone,
                   h.lat, h.lng, h.accuracy_m, h.raised_at
            from public.help_requests h
            join public.neighborhood_notifications n
              on n.area_id = h.area_id and n.user_id = h.user_id
            join public.users u on u.id = h.user_id
            where h.area_id = $1 and n.response::text = 'need_help'
            order by h.raised_at desc
            """,
            incident_id,
        )
        help_items = [HelpRequestItem.model_validate(dict(r)) for r in rows]
    return RollCall(
        safe=(counts or {}).get("safe") or 0,
        need_help=(counts or {}).get("need_help") or 0,
        not_in_area=(counts or {}).get("not_in_area") or 0,
        updated_at=(counts or {}).get("updated_at"),
        help_visible=going,
        help=help_items,
        fire_out_votes=(votes or {}).get("recent") or 0,
        fire_out_window_minutes=FIRE_OUT_WINDOW_MINUTES,
        fire_out_last_at=(votes or {}).get("last_at"),
    )
