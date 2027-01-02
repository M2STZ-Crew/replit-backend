"""The facts of an incident, and its AI narrative (Section 3.6).

Gathers what is on record about a fire that is out, writes it down for the
model, and says which incidents have their narrative and which are owed one.
Since v1.12.57 the narrative is Part VI of the CIAR: app/services/ciar.py asks
DeepSeek for it and stores both in public.ai_summaries, with token and cost
accounting. asyncpg has no JSON codec registered here, so jsonb is dumped and
loaded explicitly.

v11 changed what the facts are. The dispatch step is gone (Section 2.5), so "who
went" no longer comes from dispatch_logs — it comes from the team captain's
Post-Incident Reports: what the team saw and the water it used, the time of the
incident and the time the fire was out, the units, driver, crew and equipment,
and the captain's own words. Each responding team files its own report, and the
narrative is given all of them. The facts also carry who accepted the incident,
since under v11 the first Accept is what verified it and sent responders, and
the records of the fire itself (app/services/incident_records.py).

That is also why the narrative is written when the last report is filed rather
than at fire out: before then, the reports — the most useful part of the record —
do not exist yet.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from app.core.exceptions import NotFoundError
from app.db.session import Database
from app.services.ai_names import Codes
from app.services.fire_type import fire_type_text
from app.services.incident import responded_sql, took_part_sql, visible_area_sql
from app.services.incident_records import (
    ANSWER,
    KIND,
    gather_records,
    signs_text,
    smoke_text,
    units_text,
    water_text,
)
from app.services.pir_queue import NO_REPORT_SQL, OVERDUE_DAYS, waiting_count_sql
from app.services.practice import same_world_sql

# Agencies as coordinators and the BFP read them. Admin accepts carry no agency.
_AGENCY_NAME = {
    "fire_volunteer": "Fire Volunteers",
    "bfp": "BFP",
    "police": "Police",
    "medical": "Medical",
    "barangay": "Barangay",
}


def _iso(value: datetime | None) -> str | None:
    """ISO-format a timestamp, or None."""
    return value.isoformat() if value is not None else None


# The Philippines keeps UTC+8 all year, so a fixed offset is exact and needs no
# time-zone database on the host.
PH_TIME = timezone(timedelta(hours=8), "PHT")


def ph_time(value: str | datetime | None, *, missing: str = "-") -> str:
    """A timestamp as a reader in Pasay would write it: "30 Sep 2026, 4:40 PM".

    The facts are stored in UTC. Handed to the model (or printed in the PDF) as
    ISO strings they came back as "08:40 UTC" - eight hours off the time anyone
    at the fire would recognise.
    """
    if value is None or value == "":
        return missing
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return value
        value = parsed
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    local = value.astimezone(PH_TIME)
    hour = local.hour % 12 or 12
    return f"{local.day} {local:%b %Y}, {hour}:{local:%M} {'AM' if local.hour < 12 else 'PM'}"


def row_to_dict(row: Any) -> dict[str, Any]:
    """Normalize an ai_summaries row: parse jsonb, coerce numeric cost to float."""
    data = dict(row)
    report = data.get("structured_report")
    data["structured_report"] = json.loads(report) if isinstance(report, str) else report
    cost = data.get("cost_usd")
    data["cost_usd"] = float(cost) if cost is not None else None
    return data


def _jsonb(value: Any) -> Any:
    """asyncpg returns jsonb as text here; decode it, pass anything else through."""
    return json.loads(value) if isinstance(value, str) else value


@dataclass(frozen=True)
class IncidentFacts:
    """Structured incident facts plus a human-readable rendering for the model."""

    structured: dict[str, Any]
    facts_text: str
    # Who the codes in ``facts_text`` are (v1.12.75).
    codes: Codes = field(default_factory=Codes)


def why_no_report(missing: dict[str, Any], codes: Codes | None = None) -> str:
    """Why the CIAR has nothing from a team that went (app/services/pir_queue.py)."""
    if missing["cause"] == "overdue":
        return f"none came within {OVERDUE_DAYS} days after the fire was out"
    if missing["cause"] == "suspended":
        return "its organization is suspended"
    reason = codes.text(missing.get("reason")) if codes else missing.get("reason")
    return f"let off by the central hub, {reason or 'no reason given'}"


def _report_lines(
    report: dict[str, Any], index: int, total: int, codes: Codes
) -> list[str]:
    """One team's Post-Incident Report, as the model reads it."""
    team = report.get("organization") or "a team with no organization on record"
    agency = _AGENCY_NAME.get(report["filed_by_agency"] or "", "")
    filer = codes.name(report["filed_by"]) or "the team captain"
    lines = [
        f"Report {index} of {total} - {team}{' (' + agency + ')' if agency else ''}, "
        f"filed by {filer} on {ph_time(report.get('submitted_at'))}:"
    ]
    if report["false_alarm"]:
        why = codes.text(report["false_alarm_note"])
        lines.append(f"  FALSE ALARM - {why or 'no explanation given'}")
    lines.append(f"  Time of the incident: {ph_time(report['incident_at'])}")
    lines.append(f"  Time the fire was out: {ph_time(report['fire_out_at'])}")
    # The scene profile (v1.12.57): said only when the captain ticked something.
    if smoke := smoke_text(report):
        lines.append(f"  Smoke: {smoke}")
    if signs := signs_text(report):
        lines.append(f"  Sound and visual signs: {signs}")
    if water := water_text(report.get("water_used") or []):
        lines.append(f"  Water used: {water}")
    if backup := report.get("backup_arrived"):
        came = ", ".join(units_text(b["name"], b.get("units")) for b in backup)
        lines.append(f"  Backup that arrived: {came}")
    units = [f"{u['name']} ({u['type']})" if u.get("type") else u["name"] for u in report["units"]]
    lines.append(f"  Units: {', '.join(units) if units else 'none recorded'}")
    lines.append(f"  Driver: {codes.name(report['driver_name'])}")
    crew = [
        f"{codes.name(m['name'])} ({m['role']})" if m.get("role") else str(codes.name(m["name"]))
        for m in report["roster"]
    ]
    lines.append(f"  Crew: {', '.join(crew) if crew else 'none recorded'}")
    equipment = report["equipment_taken"]
    lines.append(f"  Equipment taken: {', '.join(equipment) if equipment else 'none recorded'}")
    if report.get("notes"):
        lines.append(f"  Captain's narrative: {codes.text(report['notes'])}")
    return lines


def _record_lines(records: dict[str, Any], codes: Codes) -> list[str]:
    """What else the records say of the fire (v1.12.57), each only when there is
    something to say."""
    lines: list[str] = []
    if first := records.get("first_arrived"):
        on = f", on {first['unit']}" if first.get("unit") else ""
        team = f" ({first['organization']})" if first.get("organization") else ""
        who = codes.name(first["by"])
        lines.append(f"First on scene: {who}{team}{on}, {ph_time(first['at'])}")
    came = [a for a in records.get("answered") or [] if a["arrived"]]
    if came:
        named = ", ".join(units_text(a["name"], a["arrived"]) for a in came)
        lines.append(f"Organizations on scene: {named}")
    if water := water_text(records.get("water") or []):
        lines.append(f"Water sources used: {water}")
    if requests := records.get("requests"):
        lines.append("Requests from the scene:")
        for r in requests:
            asked = f"{KIND.get(r['kind'], 'Help')} {r['what']}".strip()
            to = f" of {r['to_organization']}" if r.get("to_organization") else ""
            by = f", by {r['organization']}" if r.get("organization") else ""
            answer = ANSWER.get(r["status"], r["status"])
            lines.append(f"  - {asked}{to}{by}, {r['urgency']} urgency: {answer}")
    roll = records.get("roll_call") or {}
    if any(roll.values()):
        lines.append(
            f"Citizens' roll call: {roll['safe']} safe, {roll['need_help']} asked for help, "
            f"{roll['not_in_area']} not in the area"
        )
    if votes := records.get("fire_out_votes"):
        lines.append(f"Citizens who said the fire looked out: {votes}")
    return lines


def _render_facts(s: dict[str, Any], codes: Codes | None = None) -> str:
    """Render the structured facts into a compact text block for the model. People are
    codes in it, which ``codes`` puts back into what the model writes."""
    codes = codes or Codes()
    ts = s["timestamps"]
    nb = s["neighborhood"]
    # The CIAR is what closes it, so at this point the fire is out and no more.
    status = "fire out" if s["status"] == "post_incident_report" else s["status"]
    lines = [
        f"Incident: {s['designation']} (status: {status})",
        f"Location (centroid): lat {s['centroid']['lat']}, lng {s['centroid']['lng']}",
        f"Confidence: {s['confidence']['score']} ({s['confidence']['band']}), "
        f"from {s['report_count']} citizen report(s)",
        f"Alarm level: {s['alarm_level'] or 'none'}",
        f"Fire type: {fire_type_text(s.get('fire_type'), s.get('fire_subtype')) or 'not recorded'}",
        "Timeline (all times are Philippine time):",
        f"  reported:     {ph_time(ts['reported_at'])}",
        f"  accepted:     {ph_time(ts['accepted_at'])}",
    ]
    # Only incidents that ran under v10 have one: v11 has no dispatch step.
    if ts.get("dispatched_at"):
        lines.append(f"  dispatched:   {ph_time(ts['dispatched_at'])}")
    lines += [
        f"  on route:     {ph_time(ts['en_route_at'])}",
        f"  on scene:     {ph_time(ts['arrived_at'])}",
    ]
    if ts.get("under_control_at"):
        lines.append(f"  under control: {ph_time(ts['under_control_at'])}")
    lines += [
        f"  fire out:     {ph_time(ts['fire_out_at'])}",
        f"  report filed: {ph_time(s.get('last_filed_at') or ts['closed_at'])}",
    ]

    if s["acceptances"]:
        lines.append("Accepted by:")
        for a in s["acceptances"]:
            who = _AGENCY_NAME.get(a["agency"] or "", "Admin")
            team = f" ({a['organization']})" if a["organization"] else ""
            # "Verified it" holds in both eras. Under v11 that same Accept also sent
            # responders, but under v10 dispatch was a separate step — so saying
            # "and sent responders" would be false for every incident from before
            # the migration. The timeline carries the rest.
            role = "first to accept; this verified it" if a["is_first"] else "also took part"
            lines.append(f"  - {who}{team}: {role}")
    else:
        lines.append("Accepted by: no acceptance recorded")

    lines.append(
        f"Neighbourhood corroboration: {nb['alerted']} alerted, "
        f"{nb['responded']} responded, {nb['confirmed']} confirmed a fire"
    )

    lines += _record_lines(s.get("records") or {}, codes)

    # Each responding team's captain files their own; the summary covers them all.
    reports = s["post_incident_reports"]
    missing = s.get("no_reports") or []
    if not reports:
        lines.append(f"Post-Incident Reports: none filed{'' if missing else ' yet'}")
    else:
        lines.append(f"Post-Incident Reports filed: {len(reports)} (one per responding team)")
        for index, report in enumerate(reports, start=1):
            lines += _report_lines(report, index, len(reports), codes)
    for m in missing:
        lines.append(f"No report from {m['team'] or 'any fire team'}: {why_no_report(m, codes)}")

    if s["fire_codes"]:
        lines.append("Fire codes activated:")
        for c in s["fire_codes"]:
            lines.append(f"  - {c['code']} {c['name']}")
    else:
        lines.append("Fire codes activated: none")
    return "\n".join(lines)


async def gather_incident_facts(db: Database, area_id: UUID) -> IncidentFacts:
    """Collect the structured facts for an incident; raise 404 if it does not exist."""
    area = await db.fetchrow(
        """
        select a.designation, to_jsonb(a) ->> 'area_code' as area_code,
               to_jsonb(a) ->> 'place_line' as place_line,
               a.report_ref, a.fire_type, a.fire_subtype,
               -- As it stood at the end: a later raise clears it.
               case when a.under_control_at
                         >= coalesce(a.alarm_level_set_at, '-infinity'::timestamptz)
                    then a.under_control_at end as under_control_at,
               a.status::text as status,
               a.centroid_lat, a.centroid_lng, a.report_count,
               a.confidence_score, a.confidence_band::text as confidence_band,
               a.alarm_level::text as alarm_level,
               a.reported_at, a.verified_at, a.dispatched_at, a.en_route_at,
               a.arrived_at, a.resolved_at, a.closed_at
        from public.areas a
        where a.id = $1
        """,
        area_id,
    )
    if area is None:
        raise NotFoundError("Incident not found.")

    nb = await db.fetchrow(
        """
        select count(*) filter (where alerts_sent > 0) as alerted,
               count(*) filter (where response is not null) as responded,
               count(*) filter (where response = 'report') as confirmed
        from public.neighborhood_notifications
        where area_id = $1
        """,
        area_id,
    )
    acceptances = await db.fetch(
        """
        select x.agency::text as agency, o.name as org_name, x.is_first, x.accepted_at
        from public.area_acceptances x
        left join public.organizations o on o.id = x.organization_id
        where x.area_id = $1
        order by x.is_first desc, x.accepted_at asc
        """,
        area_id,
    )
    if not acceptances:
        # An incident verified under v10 has no area_acceptances row: v10 recorded
        # the decision as areas.verified_by, and the v11 migration only carried
        # over observer acknowledgements. Without this fallback the timeline would
        # say "accepted" while the facts said nobody had — and the model, told to
        # use only the facts, would be handed a contradiction.
        acceptances = await db.fetch(
            """
            select u.agency_type::text as agency, o.name as org_name,
                   true as is_first, a.verified_at as accepted_at
            from public.areas a
            join public.users u on u.id = a.verified_by
            left join public.organizations o on o.id = u.primary_org_id
            where a.id = $1 and a.verified_by is not null
            """,
            area_id,
        )
    # Every team's report, in the order they were filed (one per organisation).
    reports = await db.fetch(
        """
        select p.filed_by_name, p.filed_by_agency::text as filed_by_agency,
               o.name as organization,
               coalesce(p.incident_at, a.reported_at) as incident_at,
               coalesce(p.fire_out_at, a.resolved_at) as fire_out_at,
               p.units, p.truck_label, p.truck_type, p.driver_name, p.roster,
               p.equipment_taken, p.notes, p.false_alarm, p.false_alarm_note,
               p.smoke_colours, p.scene_signs, p.water_used, p.backup_arrived,
               p.submitted_at
        from public.post_incident_reports p
        join public.areas a on a.id = p.area_id
        left join public.organizations o on o.id = p.organization_id
        where p.area_id = $1
        order by p.submitted_at asc
        """,
        area_id,
    )
    fire_codes = await db.fetch(
        """
        select fc.code_number, fc.name, e.pressed_at
        from public.fire_code_events e
        join public.fire_codes fc on fc.id = e.fire_code_id
        where e.area_id = $1
        order by e.pressed_at asc
        """,
        area_id,
    )

    records = await gather_records(db, area_id)
    no_reports = await db.fetch(NO_REPORT_SQL, area_id)

    structured: dict[str, Any] = {
        "designation": area["designation"],
        # The report's reference, "IR-2026-00142" (v1.12.57), from the first
        # report filed; null before it.
        "reference": area["report_ref"],
        "fire_type": area["fire_type"],
        "fire_subtype": area["fire_subtype"],
        "last_filed_at": _iso(reports[-1]["submitted_at"]) if reports else None,
        # The Area's number (v1.12.42): the PDF's reference until a report is
        # filed, never shown on screen. Null for a fire from before it.
        "area_code": area["area_code"],
        # The full place (v1.12.45): street, barangay, district, city.
        "place_line": area["place_line"],
        "status": area["status"],
        "centroid": {"lat": area["centroid_lat"], "lng": area["centroid_lng"]},
        "confidence": {"score": area["confidence_score"], "band": area["confidence_band"]},
        "report_count": area["report_count"],
        "alarm_level": area["alarm_level"],
        "timestamps": {
            "reported_at": _iso(area["reported_at"]),
            # v11: verified_at is stamped by the first Accept (Section 2.5.1).
            "accepted_at": _iso(area["verified_at"]),
            "dispatched_at": _iso(area["dispatched_at"]),
            "en_route_at": _iso(area["en_route_at"]),
            "arrived_at": _iso(area["arrived_at"]),
            "under_control_at": _iso(area["under_control_at"]),
            # The column kept its v10 name; the status it records is fire_out.
            "fire_out_at": _iso(area["resolved_at"]),
            "closed_at": _iso(area["closed_at"]),
        },
        "acceptances": [
            {
                "agency": a["agency"],
                "organization": a["org_name"],
                "is_first": a["is_first"],
                "accepted_at": _iso(a["accepted_at"]),
            }
            for a in acceptances
        ],
        "neighborhood": {
            "alerted": nb["alerted"] if nb else 0,
            "responded": nb["responded"] if nb else 0,
            "confirmed": nb["confirmed"] if nb else 0,
        },
        "post_incident_reports": [
            {
                "filed_by": report["filed_by_name"],
                "filed_by_agency": report["filed_by_agency"],
                "organization": report["organization"],
                "incident_at": _iso(report["incident_at"]),
                "fire_out_at": _iso(report["fire_out_at"]),
                # A report from before several units could be recorded has only
                # the one truck.
                "units": _jsonb(report["units"])
                or [{"name": report["truck_label"], "type": report["truck_type"]}],
                "truck_label": report["truck_label"],
                "truck_type": report["truck_type"],
                "driver_name": report["driver_name"],
                "roster": _jsonb(report["roster"]) or [],
                "equipment_taken": list(report["equipment_taken"] or []),
                "smoke_colours": list(report["smoke_colours"] or []),
                "scene_signs": list(report["scene_signs"] or []),
                "water_used": _jsonb(report["water_used"]) or [],
                "backup_arrived": _jsonb(report["backup_arrived"]) or [],
                "notes": report["notes"],
                "false_alarm": report["false_alarm"],
                "false_alarm_note": report["false_alarm_note"],
                "submitted_at": _iso(report["submitted_at"]),
            }
            for report in reports
        ],
        # Teams that went and that the CIAR no longer waits for (v1.12.74).
        "no_reports": [
            {"team": m["name"], "cause": m["cause"], "reason": m["reason"]} for m in no_reports
        ],
        "fire_codes": [
            {
                "code": c["code_number"],
                "name": c["name"],
                "pressed_at": _iso(c["pressed_at"]),
            }
            for c in fire_codes
        ],
        "records": records,
    }
    citizens = await db.fetch(_CITIZENS_SQL, area_id)
    codes = Codes(
        [c["full_name"] for c in citizens]
        + [r["filed_by_name"] for r in reports]
        + [r["driver_name"] for r in reports]
        + [m["name"] for r in structured["post_incident_reports"] for m in r["roster"]]
    )
    return IncidentFacts(structured, _render_facts(structured, codes), codes)


# Whom a captain may have named: who reported the fire, and who answered its alert.
_CITIZENS_SQL = """
    select u.full_name from public.users u
     where u.role = 'general_user' and u.full_name is not null and u.id in (
        select r.reporter_id from public.area_reports ar
          join public.reports r on r.id = ar.report_id where ar.area_id = $1
        union
        select n.user_id from public.neighborhood_notifications n
         where n.area_id = $1 and n.response is not null)
     limit 1000
"""


# --------------------------------------------------------------------------- #
# The coordinators' AI summaries list (v1.12.5)
# --------------------------------------------------------------------------- #
# When a summary was last started for an incident (monotonic seconds). A
# summary the list finds missing is written once and not again for ten minutes,
# so a coordinator pulling to refresh — or two of them at once — cannot start a
# second copy, and a DeepSeek outage is retried every ten minutes rather than on
# every load. Per process; a restart forgets it, which costs at most one extra
# summary.
SUMMARY_RETRY_AFTER = 600.0
_started: dict[UUID, float] = {}

# The most summaries one load of the list starts. A backlog is worked through
# over a few loads rather than all at once.
BACKFILL_PER_LOAD = 10


def claim_summary(area_id: UUID, *, now: float | None = None) -> bool:
    """True, and noted, when no summary was started for this incident lately."""
    now = time.monotonic() if now is None else now
    for stale in [k for k, t in _started.items() if now - t >= SUMMARY_RETRY_AFTER]:
        del _started[stale]
    if area_id in _started:
        return False
    _started[area_id] = now
    return True


def note_started(area_id: UUID) -> None:
    """A summary starts now, cooldown or not (the last report was just filed):
    nothing else starts a second copy of it."""
    _started[area_id] = time.monotonic()


def summary_state(row: dict[str, Any], *, configured: bool) -> str:
    """ready: the newest summary covers every team's report; writing: one is owed
    and will be written; unavailable: one is owed and the server has no AI key.

    A summary is owed when there is none, or when a team filed after it was
    written — the summary is rewritten for each report, and if that rewrite
    failed the old one no longer covers the incident. Not once it is closed: that
    one is locked, and a later report is on record beside it (v1.12.74).
    """
    generated, filed = row.get("generated_at"), row.get("last_filed_at")
    # The CIAR waits for every team that joined (12 Nov 2026, "CIAR must not
    # initialize until every joined organization has filed its PIR").
    if (row.get("pir_waiting") or 0) > 0:
        return "waiting"
    if generated is not None and (
        row.get("status") == "closed" or filed is None or generated >= filed
    ):
        return "ready"
    return "writing" if configured else "unavailable"


async def list_summarized_incidents(
    db: Database,
    agencies: list[str] | None,
    *,
    limit: int,
    responder: tuple[UUID, UUID, bool] | None = None,
    organization: UUID | None = None,
    practice: bool = False,
) -> list[dict[str, Any]]:
    """Every incident a team has filed a report for, with its newest summary; and
    those that were closed without a report (v1.12.74).

    ``agencies`` is visible_agencies(user): None for admin (all). ``responder``
    is responded_params(user): only incidents they (or, a captain, their team)
    responded to; None for admin. ``organization`` limits it to incidents that
    organisation took part in (an organisation's Admin). Newest first, by when the summary was
    written, or the last report filed if there is none. ``practice``: the
    caller's kind, practice or real (v1.12.54); only its fires are listed.
    """
    params: list[Any] = [limit]
    conditions: list[str] = [
        same_world_sql(practice, "a"),
        "(p.reports_filed > 0 or s.id is not null)",
    ]
    if agencies is not None:
        params.append(agencies)
        conditions.append(visible_area_sql(2, "a"))
    if responder is not None:
        start = len(params) + 1
        params.extend(responder)
        conditions.append(responded_sql("a.id", start, start + 1, start + 2))
    if organization is not None:
        params.append(organization)
        conditions.append(took_part_sql("a.id", len(params)))
    where = f"where {' and '.join(conditions)}" if conditions else ""
    rows = await db.fetch(
        f"""
        select a.id as area_id, a.designation, a.status::text as status,
               a.reported_at, a.closed_at,
               p.reports_filed, p.teams,
               coalesce(p.last_filed_at, s.generated_at) as last_filed_at,
               {waiting_count_sql('a.id')} as pir_waiting,
               s.id as summary_id, s.summary_text, s.model, s.generated_at
        from public.areas a
        join lateral (
            select count(*) as reports_filed,
                   array_remove(array_agg(o.name order by pr.submitted_at), null) as teams,
                   max(pr.submitted_at) as last_filed_at
            from public.post_incident_reports pr
            left join public.organizations o on o.id = pr.organization_id
            where pr.area_id = a.id
        ) p on true
        left join lateral (
            select x.id, x.summary_text, x.model, x.generated_at
            from public.ai_summaries x
            where x.area_id = a.id
            order by x.generated_at desc
            limit 1
        ) s on true
        {where}
        order by coalesce(s.generated_at, p.last_filed_at) desc
        limit $1
        """,
        *params,
    )
    return [dict(r) for r in rows]


async def list_incident_summaries(db: Database, area_id: UUID) -> list[dict[str, Any]]:
    """Return all stored summaries for an incident, newest first."""
    rows = await db.fetch(
        """
        select id, area_id, model, summary_text, structured_report,
               prompt_tokens, completion_tokens, cached_tokens, total_tokens,
               cost_usd, provider_request_id, generated_at
        from public.ai_summaries
        where area_id = $1
        order by generated_at desc
        """,
        area_id,
    )
    return [row_to_dict(r) for r in rows]
