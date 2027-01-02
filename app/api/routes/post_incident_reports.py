"""Post-Incident Report endpoints (v10 Section 2.5): file, read, list.

During a response, coordinators and responders capture only what is needed to
run it. The full record — when it happened and when the fire was out, the units,
driver, roster and equipment taken — is filed here once the fire is out, by the
responding team captain, for everyone who went. Every answer is a selection.

Fire out (POST /incidents/{id}/resolve) leaves the incident in
'post_incident_report'; filing is the only route to 'closed'. The form is
single-submit with no draft state: the report and the close commit together in
one transaction, and a database trigger refuses 'closed' without a report row.
Named "Post-Incident Report" throughout because ``audit_logs`` already means the
append-only action record.

One report per responding team. A fire is often fought by more than one team,
and each captain records their own units, crew and equipment. Since v1.12.27
(12 Nov 2026) only a fire team that joined the incident files, the incident
stays at "To file" until every one of them has (app/services/pir_queue.py). An
incident no fire team joined needs one report. /post-incident-reports/owed is
each captain's tray of the ones their team has still to file. The central hub's
Admin can let a team off, and after a week nobody waits for it (v1.12.74).

Since v1.12.57 the last report starts the CIAR, and the CIAR closes the
incident when it is attached (Figma COO-14 "Incident closes - when the CIAR is
attached"; app/services/ciar.py). A server with no AI key has no CIAR to wait
for, so there the last report closes it, as before. The report also carries the
scene profile: the smoke and signs the team saw, the water it used and the
backup that arrived, filled in from the readings and arrivals on record
(/post-incident-report/prefill).
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any
from uuid import UUID

import asyncpg
from fastapi import APIRouter, BackgroundTasks, Query, Request, status

from app.api.deps import AdminUser, DatabaseDep, StaffUser
from app.api.routes.incidents import _SUMMARY_COLS, finish_incident_change
from app.core.config import get_settings
from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.db.session import Database
from app.schemas.auth import AuthenticatedUser
from app.schemas.incident import IncidentDetail, IncidentSummary
from app.schemas.post_incident_report import (
    BackupOption,
    PostIncidentReportCreate,
    PostIncidentReportPrefill,
    PostIncidentReportResponse,
    ReportLetOff,
    WaterUsed,
)
from app.services.access import ALL_RECORDS, admin_access
from app.services.audit import record_audit
from app.services.ciar import is_locked, summarize_in_background
from app.services.incident import (
    COORDINATING_AGENCIES,
    assert_incident_visible,
    assert_responded,
    assert_team_captain,
    assert_transition,
    responded_params,
    responded_sql,
    took_part_sql,
    visible_agencies,
    visible_area_sql,
)
from app.services.incident_records import ANSWERED_SQL, water_used_sql
from app.services.pir_queue import (
    PirProgress,
    expected_teams_sql,
    nobody_joined_sql,
    pir_progress,
)
from app.services.practice import same_world_sql
from app.services.water_names import named_by_the_map

log = get_logger(__name__)

router = APIRouter(tags=["post_incident_reports"])

# A report filed before the times and units were recorded has them null: the
# incident's own timestamps and the single truck stand in, so every report reads
# back in one shape.
_REPORT_SELECT = """
    select p.id, p.area_id, a.designation as area_designation, a.resolved_at,
           a.report_ref as reference, a.place_line, a.status::text as area_status,
           a.fire_type, a.fire_subtype,
           coalesce(p.incident_at, a.reported_at) as incident_at,
           coalesce(p.fire_out_at, a.resolved_at) as fire_out_at,
           p.filed_by, p.filed_by_name, p.filed_by_role::text as filed_by_role,
           p.filed_by_agency::text as filed_by_agency,
           p.organization_id, o.name as organization_name,
           p.units, p.truck_equipment_id, p.truck_label, p.truck_type,
           p.driver_name, p.driver_user_id, p.roster, p.equipment_taken, p.notes,
           p.smoke_colours, p.scene_signs, p.water_used, p.backup_arrived,
           p.false_alarm, p.false_alarm_note, p.submitted_at
    from public.post_incident_reports p
    join public.areas a on a.id = p.area_id
    left join public.organizations o on o.id = p.organization_id
"""


_ALREADY_FILED = "Your team has already filed its Post-Incident Report for this incident."
_NOT_JOINED = (
    "Only the teams that went to this fire file a Post-Incident Report for it, "
    "and yours did not."
)


def _to_response(row: Any) -> PostIncidentReportResponse:
    data = dict(row)
    for key in ("roster", "water_used", "backup_arrived"):
        if isinstance(data.get(key), str):
            data[key] = json.loads(data[key])
    for key in ("smoke_colours", "scene_signs", "water_used", "backup_arrived"):
        data[key] = list(data.get(key) or [])
    units = data.get("units")
    if isinstance(units, str):
        units = json.loads(units)
    data["units"] = units or [
        {
            "name": data["truck_label"],
            "type": data["truck_type"],
            "equipment_id": data.get("truck_equipment_id"),
        }
    ]
    data["equipment_taken"] = list(data.get("equipment_taken") or [])
    return PostIncidentReportResponse.model_validate(data)


# Whose report a row is: the organisation's, or - for a captain whose account
# has none - the captain's own. Mirrors the unique index
# post_incident_reports_one_per_team_idx.
_TEAM_SQL = "coalesce(p.organization_id, p.filed_by)"


def _team_of(user: AuthenticatedUser) -> UUID:
    """The team a captain files for: their organisation, else themselves."""
    return user.primary_org_id or user.id


def _assert_may_file(progress: PirProgress, team: UUID) -> None:
    if not progress.may_file(team):
        raise ForbiddenError(
            _NOT_JOINED,
            error_code="not_joined",
            details={"waiting_on": list(progress.waiting_names)},
        )


async def _load_reports(db: Database, incident_id: UUID) -> list[PostIncidentReportResponse]:
    """Every team's report on one incident, in the order they were filed."""
    rows = await db.fetch(
        f"{_REPORT_SELECT} where p.area_id = $1 order by p.submitted_at asc", incident_id
    )
    return [_to_response(r) for r in rows]


async def _load_team_report(
    db: Database, incident_id: UUID, team: UUID
) -> PostIncidentReportResponse | None:
    row = await db.fetchrow(
        f"{_REPORT_SELECT} where p.area_id = $1 and {_TEAM_SQL} = $2", incident_id, team
    )
    return _to_response(row) if row is not None else None


@router.post(
    "/incidents/{incident_id}/post-incident-report",
    response_model=PostIncidentReportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="File my team's Post-Incident Report; the last one starts the CIAR",
)
async def file_post_incident_report(
    incident_id: UUID,
    payload: PostIncidentReportCreate,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
    background: BackgroundTasks,
) -> PostIncidentReportResponse:
    """File once per team, fully filled.

    Only a fire team that joined the incident files (a 403 ``not_joined``
    otherwise), once (409). The incident stays post_incident_report until the
    last joined team has filed: one team's report does not clear it for the
    others. With no fire team joined, one report is enough.

    The CIAR is started only once every joined team has filed or was let off, so
    it covers all of them (12 Nov 2026), and it closes the incident when it is
    attached (v1.12.57). With no AI key there is none to wait for: the last report
    closes the incident itself. A report that comes after the CIAR was locked is
    on record beside it (v1.12.74).
    """
    assert_team_captain(user)
    await assert_incident_visible(db, incident_id, user)
    team = _team_of(user)

    unit_ids = [u.equipment_id for u in payload.units if u.equipment_id is not None]
    if unit_ids:
        known = await db.fetchval(
            "select count(*) from public.equipment where id = any($1::uuid[])", unit_ids
        )
        if known != len(set(unit_ids)):
            raise BadRequestError("One of those units is not in the equipment register.")

    # The times default to what the system recorded; the captain changes them
    # only when the record is off.
    times = await db.fetchrow(
        "select reported_at, resolved_at from public.areas where id = $1", incident_id
    )
    if times is None:
        raise NotFoundError("Incident not found.")
    incident_at = payload.incident_at or times["reported_at"]
    fire_out_at = payload.fire_out_at or times["resolved_at"]
    if incident_at is not None and fire_out_at is not None and fire_out_at < incident_at:
        raise BadRequestError("The fire cannot be out before the incident happened.")

    water_used = await named_by_the_map(db, incident_id, payload.water_used)
    roster = [member.model_dump(mode="json", exclude_none=True) for member in payload.roster]
    units = [unit.model_dump(mode="json") for unit in payload.units]
    async with db.acquire() as conn, conn.transaction():
        # Lock the area so two captains filing at once cannot both pass the check.
        current = await conn.fetchval(
            "select status::text from public.areas where id = $1 for update", incident_id
        )
        if current is None:
            raise NotFoundError("Incident not found.")
        current = str(current)
        # Filing is for after the fire: post_incident_report, or (an incident
        # closed before v1.12.27 by the first team) closed.
        if current != "closed":
            assert_transition(current, "closed")
        before = await pir_progress(conn, incident_id)
        _assert_may_file(before, team)
        if team in before.filed:
            raise ConflictError(_ALREADY_FILED)
        after = replace(
            before,
            expected=before.expected | ({team} & before.let_off),
            filed=before.filed | {team},
            let_off=before.let_off - {team},
        )
        # Until the last joined team has filed it stays "To file" for the
        # others. Then the CIAR closes it, or this report does when the server
        # writes none.
        closing = (
            current != "closed"
            and after.complete
            and not get_settings().deepseek_configured
        )
        try:
            report_id = await conn.fetchval(
                """
                insert into public.post_incident_reports
                    (area_id, filed_by, filed_by_name, filed_by_role, filed_by_agency,
                     organization_id, truck_equipment_id, truck_label, truck_type,
                     driver_name, driver_user_id, roster, equipment_taken, notes,
                     false_alarm, false_alarm_note, incident_at, fire_out_at, units,
                     smoke_colours, scene_signs, water_used, backup_arrived)
                values ($1, $2, $3, $4::public.user_role, $5::public.agency_type,
                        $6, $7, $8, $9, $10, $11, $12::jsonb, $13::text[], $14,
                        $15, $16, $17, $18, $19::jsonb,
                        $20::text[], $21::text[], $22::jsonb, $23::jsonb)
                returning id
                """,
                incident_id,
                user.id,
                user.full_name or user.email,
                user.role,
                user.agency_type,
                user.primary_org_id,
                # The single-truck columns are NOT NULL and older readers use
                # them: they hold the first unit's link and the units as a line.
                payload.units[0].equipment_id,
                payload.unit_names,
                payload.unit_types,
                payload.driver_name,
                payload.driver_user_id,
                json.dumps(roster),
                payload.equipment_taken,
                payload.notes,
                payload.false_alarm,
                payload.false_alarm_note,
                incident_at,
                fire_out_at,
                json.dumps(units),
                list(payload.smoke_colours),
                list(payload.scene_signs),
                json.dumps([w.model_dump(mode="json") for w in water_used]),
                json.dumps([b.model_dump(mode="json") for b in payload.backup_arrived]),
            )
        except asyncpg.UniqueViolationError as exc:
            raise ConflictError(_ALREADY_FILED) from exc
        if closing:
            await conn.execute(
                "update public.areas set status = 'closed', closed_by = $2 where id = $1",
                incident_id,
                user.id,
            )
        await record_audit(
            conn,
            request,
            user,
            action="incident.post_incident_report",
            entity_type="post_incident_report",
            entity_id=report_id,
            area_id=incident_id,
            before_state={"status": current},
            after_state={
                "status": "closed" if closing or current == "closed" else current,
                "closed_the_incident": closing,
                "teams_waiting": len(after.waiting),
                "units": payload.unit_names,
                "driver_name": payload.driver_name,
                "roster_count": len(roster),
                "equipment_count": len(payload.equipment_taken),
                "false_alarm": payload.false_alarm,
            },
        )

    log.info(
        "post_incident_report_filed",
        incident_id=str(incident_id),
        report_id=str(report_id),
        user_id=str(user.id),
    )
    # A report is news to staff alone, unless it closed the incident.
    await finish_incident_change(
        db, incident_id, "incident_closed" if closing else "post_incident_report_added"
    )
    # The CIAR, once no report is waited for. It closes the incident.
    if after.complete and not await is_locked(db, incident_id):
        background.add_task(summarize_in_background, incident_id)
    report = await _load_team_report(db, incident_id, team)
    assert report is not None
    return report


@router.post(
    "/incidents/{incident_id}/post-incident-report/let-off",
    response_model=IncidentDetail,
    summary="Let a team off its Post-Incident Report (central hub)",
)
async def let_a_team_off(
    incident_id: UUID,
    payload: ReportLetOff,
    request: Request,
    user: AdminUser,
    db: DatabaseDep,
    background: BackgroundTasks,
) -> IncidentDetail:
    """The CIAR no longer waits for this team, and says so and why (v1.12.74). It is
    written at once if no other report is owed. 409 ``not_waiting`` for a team that
    doesn't owe one."""
    access = admin_access(user)
    if access is None or not access.governs_all:
        raise ForbiddenError(
            "Only the central hub can let a team off its Post-Incident Report.",
            error_code="central_hub_only",
        )
    await assert_incident_visible(db, incident_id, user)
    async with db.acquire() as conn, conn.transaction():
        status_now = await conn.fetchval(
            "select status::text from public.areas where id = $1 for update", incident_id
        )
        before = await pir_progress(conn, incident_id)
        owed = dict(zip(before.waiting_ids, before.waiting_names, strict=True))
        if status_now != "post_incident_report" or payload.team_id not in owed:
            raise ConflictError(
                "Nobody waits for this team's report any more.", error_code="not_waiting"
            )
        await conn.execute(
            "insert into public.report_releases (area_id, team_id, cause, reason, released_by) "
            "values ($1, $2, 'hub', $3, $4)",
            incident_id,
            payload.team_id,
            payload.reason,
            user.id,
        )
        await record_audit(
            conn,
            request,
            user,
            action="incident.report_let_off",
            entity_type="area",
            entity_id=incident_id,
            area_id=incident_id,
            metadata={"team": owed[payload.team_id], "cause": "hub", "reason": payload.reason},
        )
        after = await pir_progress(conn, incident_id)
    log.info("report_let_off", incident_id=str(incident_id), team_id=str(payload.team_id))
    if after.complete:
        background.add_task(summarize_in_background, incident_id)
    return await finish_incident_change(db, incident_id, "post_incident_report_added")


# This team's own readings, whoever of it wrote them down.
_WATER_USED_SQL = water_used_sql("(w.organization_id = $2 or w.recorded_by = $3)")


@router.get(
    "/incidents/{incident_id}/post-incident-report/prefill",
    response_model=PostIncidentReportPrefill,
    summary="What is already on record for my team's Post-Incident Report",
)
async def prefill_post_incident_report(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> PostIncidentReportPrefill:
    """The water this team recorded and the organisations that came, for the
    captain to check and change before sending (Figma COO-13b "From hydrant
    updates - editable", "From the audit log - editable"). A captain whose team
    did not join hears it here (403 ``not_joined``), before filling it in."""
    assert_team_captain(user)
    await assert_incident_visible(db, incident_id, user)
    _assert_may_file(await pir_progress(db, incident_id), _team_of(user))
    water = await db.fetch(_WATER_USED_SQL, incident_id, user.primary_org_id, user.id)
    backup = await db.fetch(ANSWERED_SQL, incident_id, user.primary_org_id)
    return PostIncidentReportPrefill(
        water_used=[WaterUsed.model_validate(dict(w)) for w in water],
        backup=[
            BackupOption(
                organization_id=b["organization_id"],
                name=b["name"],
                agency=b["agency"],
                units=b["arrived"] or b["went"] or None,
                arrived=bool(b["arrived"]),
            )
            for b in backup
        ],
    )


@router.get(
    "/incidents/{incident_id}/post-incident-report",
    response_model=PostIncidentReportResponse,
    summary="Read an incident's Post-Incident Report",
)
async def get_post_incident_report(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> PostIncidentReportResponse:
    """One report for the incident: the caller's own team's if it has filed,
    otherwise the first that was. 404 while none is.

    Kept for clients that show a single report; /post-incident-reports (plural,
    below) returns every team's.
    """
    await assert_incident_visible(db, incident_id, user)
    await assert_responded(db, incident_id, user)
    report = await _load_team_report(db, incident_id, _team_of(user))
    if report is None:
        reports = await _load_reports(db, incident_id)
        report = reports[0] if reports else None
    if report is None:
        raise NotFoundError("No Post-Incident Report has been filed for this incident yet.")
    return report


@router.get(
    "/incidents/{incident_id}/post-incident-reports",
    response_model=list[PostIncidentReportResponse],
    summary="Every team's Post-Incident Report for one incident",
)
async def list_incident_post_incident_reports(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> list[PostIncidentReportResponse]:
    """All the reports filed on an incident, in filing order; empty while none is."""
    await assert_incident_visible(db, incident_id, user)
    await assert_responded(db, incident_id, user)
    return await _load_reports(db, incident_id)


@router.get(
    "/post-incident-reports/owed",
    response_model=list[IncidentSummary],
    summary="Incidents my team still owes a Post-Incident Report for (team captain)",
)
async def list_owed_post_incident_reports(
    user: StaffUser, db: DatabaseDep
) -> list[IncidentSummary]:
    """The captain's tray: fire out, and their team has not filed.

    At "To file" an incident is owed by every fire team that joined it
    (app/services/pir_queue.py) until each has filed — one team's report no
    longer takes it out of the others' trays. One that no fire team joined is
    owed by every captain who can see it, until the first files. An incident
    closed before v1.12.27 by another team's report stays owed by a team that
    responded to it and has not filed, unless its CIAR is locked (v1.12.74).
    Anyone who is not a team captain owes nothing.
    """
    if not (user.role == "sub_admin" and user.agency_type in COORDINATING_AGENCIES):
        return []
    agencies = visible_agencies(user)
    if not agencies:
        return []
    rows = await db.fetch(
        f"""
        select {_SUMMARY_COLS}
        from public.areas a
        where {visible_area_sql(1)}
          and {same_world_sql(user.is_practice, "a")}
          and (
            (
              a.status = 'post_incident_report'
              and (
                exists (select 1 from ({expected_teams_sql('a.id')}) e where e.team = $2)
                or {nobody_joined_sql('a.id')}
              )
            )
            or (
              a.status = 'closed'
              and exists (
                select 1 from public.dispatch_logs d
                where d.area_id = a.id and d.status <> 'withdrawn'
                  and (d.organization_id = $2 or d.responder_id = $3)
              )
              and not exists (select 1 from public.ai_summaries s where s.area_id = a.id)
              and not exists (select 1 from public.report_releases r
                               where r.area_id = a.id and r.team_id = $2)
            )
          )
          and not exists (
            select 1 from public.post_incident_reports p
            where p.area_id = a.id and {_TEAM_SQL} = $2
          )
        order by a.resolved_at asc nulls last
        limit 200
        """,
        agencies,
        _team_of(user),
        user.id,
    )
    return [IncidentSummary.model_validate(dict(r)) for r in rows]


@router.get(
    "/post-incident-reports",
    response_model=list[PostIncidentReportResponse],
    summary="List Post-Incident Reports visible to me",
)
async def list_post_incident_reports(
    user: StaffUser,
    db: DatabaseDep,
    area_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[PostIncidentReportResponse]:
    """Filed reports, newest first: those of incidents the caller responded to
    (a captain: their team did) and their agency can see. An organisation's
    Admin: incidents its organisation took part in. The system Admin: all."""
    agencies = visible_agencies(user)
    if agencies is not None and not agencies:
        return []
    conditions: list[str] = []
    params: list[Any] = []
    if agencies is not None:
        params.append(agencies)
        conditions.append(visible_area_sql(len(params)))
    access = admin_access(user)
    if access is None:
        start = len(params) + 1
        params.extend(responded_params(user))
        conditions.append(responded_sql("p.area_id", start, start + 1, start + 2))
    elif not access.can(ALL_RECORDS):
        if access.organization_id is None:
            return []
        params.append(access.organization_id)
        conditions.append(took_part_sql("p.area_id", len(params)))
    if area_id is not None:
        params.append(area_id)
        conditions.append(f"p.area_id = ${len(params)}")
    params.append(limit)
    limit_pos = len(params)
    params.append(offset)
    offset_pos = len(params)
    where_sql = f"where {' and '.join(conditions)}" if conditions else ""
    rows = await db.fetch(
        f"{_REPORT_SELECT} {where_sql} "
        f"order by p.submitted_at desc limit ${limit_pos} offset ${offset_pos}",
        *params,
    )
    return [_to_response(r) for r in rows]
