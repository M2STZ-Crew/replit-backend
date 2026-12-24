"""What a fire's records hold for its CIAR (v1.12.57; Figma ADM-62, COO-14d).

Read together for Parts I to V: the residents' reports and answers, who went and
when each arrived, the water, the requests from the scene, and the audit entries
about the fire. Residents are counted, never named: every organisation on the
incident reads its CIAR.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from app.db.session import Database
from app.schemas.alarm import alarm_label
from app.services.fire_type import fire_type_text

# The audit entries about the fire itself, by the first word of their action. A
# strike is about a person, and a correction stands beside the CIAR, not in it.
_ABOUT_THE_FIRE = ("incident", "area", "alarm", "field_request", "water_reading")
CORRECTION = "incident.correction"
CIAR_LOCKED = "incident.ciar_locked"

# More entries than any fire has made; a bound on what one CIAR holds.
_MOST_ENTRIES = 500

_STAFF = "('admin', 'sub_admin', 'response_team')"


def water_used_sql(whose: str) -> str:
    """The water sources drawn from at the fire ``$1``, each with the first and
    the last level recorded there (one reading says only what was left).
    ``whose`` is an SQL predicate over ``public.water_readings w``: whose
    readings count."""
    return f"""
        with counted as (
            select w.source_type, w.source_id, w.level_pct, w.created_at,
                   u.full_name as recorded_by,
                   row_number() over (
                       partition by w.source_type, w.source_id order by w.created_at) as nth,
                   row_number() over (
                       partition by w.source_type, w.source_id order by w.created_at desc)
                       as from_last
              from public.water_readings w
              left join public.users u on u.id = w.recorded_by
             where w.area_id = $1 and {whose}
        )
        select l.source_type, l.source_id,
               coalesce(
                   nullif(concat_ws(' · ', nullif(btrim(h.code), ''),
                                    nullif(btrim(h.address), '')), ''),
                   nullif(concat_ws(' · ', nullif(btrim(c.code), ''),
                                    nullif(btrim(c.name), '')), ''),
                   nullif(btrim(b.name), ''),
                   case l.source_type when 'hydrant' then 'Hydrant'
                                      when 'cistern' then 'Cistern'
                                      else 'Body of water' end) as name,
               case when l.nth > 1 then f.level_pct end as before_pct,
               l.level_pct as after_pct, l.recorded_by, l.created_at as recorded_at
          from counted l
          join counted f
            on f.source_type = l.source_type and f.source_id = l.source_id and f.nth = 1
          left join public.hydrants h
                 on l.source_type = 'hydrant' and h.id = l.source_id
          left join public.underground_cisterns c
                 on l.source_type = 'cistern' and c.id = l.source_id
          left join public.bodies_of_water b
                 on l.source_type = 'body_of_water' and b.id = l.source_id
         where l.from_last = 1
         order by l.created_at
    """


# The organisations that answered the fire ``$1``, other than ``$2`` (null: every
# one), those on scene first: how many of their people went, and how many of them
# are known to have arrived.
ANSWERED_SQL = """
    select o.id as organization_id, o.name, o.agency_type::text as agency,
           count(distinct d.responder_id) as went,
           count(distinct d.responder_id) filter (where d.arrived_at is not null) as arrived
      from public.dispatch_logs d
      join public.organizations o on o.id = d.organization_id
     where d.area_id = $1 and d.status <> 'withdrawn'
       and d.organization_id is distinct from $2::uuid
     group by o.id, o.name, o.agency_type
     order by min(d.arrived_at) nulls last, min(d.dispatched_at), o.name
"""

_REPORTS_SQL = """
    select r.created_at, r.user_verified_percent as verified,
           nullif(btrim(r.photo_url), '') is not null as photo,
           nullif(btrim(r.video_url), '') is not null as video,
           r.selected_agencies::text[] as agencies
      from public.area_reports ar
      join public.reports r on r.id = ar.report_id
     where ar.area_id = $1
     order by r.created_at
"""

_ANSWERS_SQL = """
    select count(*) filter (where n.response::text = 'safe') as safe,
           count(*) filter (where n.response::text = 'need_help') as need_help,
           count(*) filter (where n.response::text = 'not_in_area') as not_in_area,
           (select count(*) from public.fire_out_votes v where v.area_id = $1) as fire_out_votes
      from public.neighborhood_notifications n
     where n.area_id = $1
"""

# Who acknowledged first. Before v11 the decision was areas.verified_by alone.
_FIRST_ACKNOWLEDGED_SQL = """
    select coalesce(x.accepted_at, a.verified_at) as at, u.full_name as by,
           o.name as organization
      from public.areas a
      left join lateral (
          select aa.user_id, aa.organization_id, aa.accepted_at
            from public.area_acceptances aa
           where aa.area_id = a.id
           order by aa.is_first desc, aa.accepted_at
           limit 1
      ) x on true
      left join public.users u on u.id = coalesce(x.user_id, a.verified_by)
      left join public.organizations o
             on o.id = coalesce(x.organization_id, u.primary_org_id)
     where a.id = $1 and coalesce(x.accepted_at, a.verified_at) is not null
"""

_FIRST_ARRIVED_SQL = """
    select d.arrived_at as at, u.full_name as by, o.name as organization,
           nullif(btrim(d.vehicle_name), '') as unit, d.organization_id
      from public.dispatch_logs d
      join public.users u on u.id = d.responder_id
      left join public.organizations o on o.id = d.organization_id
     where d.area_id = $1 and d.arrived_at is not null and d.status <> 'withdrawn'
     order by d.arrived_at
     limit 1
"""

_REQUESTS_SQL = """
    select f.created_at, f.kind, f.amount, f.equipment,
           f.backup_agency::text as backup_agency, f.urgency, f.status,
           o.name as organization, t.name as to_organization
      from public.field_requests f
      left join public.organizations o on o.id = f.organization_id
      left join public.organizations t on t.id = f.to_organization_id
     where f.area_id = $1
     order by f.created_at
"""

_ENTRIES_SQL = f"""
    select l.created_at, l.action, l.actor_role::text as role,
           l.before_state, l.after_state, l.metadata,
           case when l.actor_role::text in {_STAFF} then u.full_name end as by,
           case when l.actor_role::text in {_STAFF} then o.name end as organization
      from public.audit_logs l
      left join public.users u on u.id = l.actor_user_id
      left join public.organizations o on o.id = u.primary_org_id
     where l.area_id = $1
       and split_part(l.action, '.', 1) = any($2::text[])
       and l.action <> all($3::text[])
     order by l.created_at, l.id
     limit {_MOST_ENTRIES}
"""


def badge_of(verified_percent: int | None) -> str:
    """A reporter's badge when they reported, by the server's own tiers
    (users.verification_badge): yellow under 50%, light green under 90%, green
    under 100%, then the green check."""
    percent = verified_percent or 0
    if percent >= 100:
        return "green check"
    if percent >= 90:
        return "green"
    return "light green" if percent >= 50 else "yellow"


# --------------------------------------------------------------------------- #
# The scene profile, in words
# --------------------------------------------------------------------------- #
SMOKE = {
    "thick_black": "Thick black (petrochemicals suspected)",
    "grey_white": "Grey-white (wood, paper)",
    "other": "Other",
}
SIGN = {
    "lpg_explosion": "LPG or explosion profile",
    "electrical_arcing": "Electrical arcing",
    "other": "Other",
}


def smoke_text(report: dict[str, Any]) -> str:
    return ", ".join(SMOKE.get(s, s) for s in report.get("smoke_colours") or [])


def signs_text(report: dict[str, Any]) -> str:
    return ", ".join(SIGN.get(s, s) for s in report.get("scene_signs") or [])


def water_text(sources: list[dict[str, Any]]) -> str:
    """"H-074 · Taft Avenue, 80% → 20%; H-091 · EDSA, 10% left"."""
    said = []
    for source in sources:
        before, after = source.get("before_pct"), source.get("after_pct")
        if before is not None and after is not None:
            level = f", {before}% → {after}%"
        elif after is not None:
            level = f", {after}% left"
        else:
            level = f", {before}% before" if before is not None else ""
        said.append(f"{source['name']}{level}")
    return "; ".join(said)


def units_text(name: str, units: int | None) -> str:
    """"BFP Pasay (2 units)", or the name alone when nobody counted."""
    if not units:
        return name
    return f"{name} ({units} unit{'' if units == 1 else 's'})"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _state(value: Any) -> dict[str, Any]:
    """A jsonb column as a dict: asyncpg hands it over as text here."""
    parsed = json.loads(value) if isinstance(value, str) else value
    return parsed if isinstance(parsed, dict) else {}


# --------------------------------------------------------------------------- #
# The audit entries, in words
# --------------------------------------------------------------------------- #
_ACTION = {
    "incident.route": "Routed to agencies",
    "incident.accept": "Acknowledged",
    "incident.verify": "Acknowledged",
    "incident.accept.participate": "Also acknowledged",
    "incident.en_route": "First unit on the way",
    "incident.self_dispatch": "Joined the response",
    "incident.arrived": "Arrived on scene",
    "incident.fire_type": "Set the fire type",
    "incident.under_control": "Declared under control",
    "incident.under_control_withdrawn": "Withdrew under control",
    "incident.resolve": "Marked fire out",
    "incident.reject": "Rejected the report",
    "incident.decline": "Declined: no fire found",
    "incident.post_incident_report": "Sent the post-incident report",
    "incident.close": "Closed without a CIAR",
    "area.merge": "Merged a duplicate into this fire",
    "area.keep_separate": "Kept apart from a nearby fire",
    "alarm.request": "Asked BFP to raise the alarm",
    "alarm.raise": "Raised the alarm",
    "alarm.execute": "Raised the alarm, as asked",
    "alarm.reject": "Declined the alarm request",
    "alarm.cancel": "Cancelled the alarm request",
    "alarm.delete": "Deleted the alarm request",
    "field_request.create": "Asked for help on scene",
    "field_request.answer": "Answered a request",
    "water_reading.create": "Recorded a water level",
}
KIND = {"water": "Water", "equipment": "Equipment", "backup": "Backup"}
BACKUP_FROM = {
    "fire_volunteer": "firefighters",
    "bfp": "firefighters",
    "medical": "medical",
    "police": "police",
    "barangay": "Barangay Tanod",
}
ANSWER = {
    "sent": "not answered",
    "acknowledged": "acknowledged",
    "accepted": "accepted",
    "done": "done",
    "declined": "declined",
    "cancelled": "taken back",
}
_SOURCE = {"hydrant": "hydrant", "cistern": "cistern", "body_of_water": "body of water"}


def action_words(action: str) -> str:
    """What was done, in words; an action not listed keeps its own name."""
    known = _ACTION.get(action)
    if known:
        return known
    words = (action.partition(".")[2] or action).replace("_", " ").replace(".", " ")
    return words[:1].upper() + words[1:]


def request_words(
    *, kind: str | None, amount: str | None, equipment: str | None, backup_agency: str | None
) -> str:
    """What was asked for: "2,000 L", "2 ladders", "from medical"."""
    if kind == "water":
        return amount or ""
    if kind == "equipment":
        return equipment or ""
    if kind == "backup":
        return f"from {BACKUP_FROM.get(backup_agency or '', 'another agency')}"
    return ""


def _entry_detail(
    action: str, before: dict[str, Any], after: dict[str, Any], meta: dict[str, Any]
) -> str | None:
    """What an entry adds to its action: the level, the type, what was asked."""
    if action == "incident.fire_type":
        now = fire_type_text(after.get("fire_type"), after.get("fire_subtype"))
        was = fire_type_text(before.get("fire_type"), before.get("fire_subtype"))
        return f"{now} (was {was})" if now and was and was != now else now
    if action == "incident.arrived" and meta.get("detected") == "gps":
        distance = meta.get("distance_m")
        return "by GPS" if distance is None else f"by GPS, {round(float(distance))} m from the fire"
    if action == "incident.self_dispatch":
        return meta.get("vehicle_name")
    if action in ("alarm.request", "alarm.raise", "alarm.execute"):
        level = after.get("requested_alarm_level") or after.get("alarm_level")
        said = after.get("justification") or meta.get("notes")
        return ". ".join(p for p in (alarm_label(level) if level else None, said) if p) or None
    if action in ("alarm.reject", "alarm.cancel"):
        return meta.get("notes")
    if action == "field_request.create":
        what = request_words(
            kind=meta.get("kind"),
            amount=meta.get("amount"),
            equipment=meta.get("equipment"),
            backup_agency=meta.get("backup_agency"),
        )
        asked = f"{KIND.get(str(meta.get('kind')), 'Help')} {what}".strip()
        to = meta.get("to_organization")
        return f"{asked}, of {to}" if to else asked
    if action == "field_request.answer":
        kind = KIND.get(str(meta.get("kind")), "Help")
        answer = ANSWER.get(str(meta.get("after")), str(meta.get("after") or ""))
        return f"{kind}: {answer}" + (f" ({meta['note']})" if meta.get("note") else "")
    if action == "water_reading.create" and meta.get("level_pct") is not None:
        source = _SOURCE.get(str(meta.get("source_type")), "water source")
        return f"{meta['level_pct']}% left in a {source}"
    if action == "area.merge":
        return meta.get("merged_designation")
    return None


# --------------------------------------------------------------------------- #
# Reading them
# --------------------------------------------------------------------------- #
async def gather_records(db: Database, area_id: UUID) -> dict[str, Any]:
    """The records behind Parts I to V, ready for JSON. Nothing in them names a
    resident."""
    reports = await db.fetch(_REPORTS_SQL, area_id)
    answers = await db.fetchrow(_ANSWERS_SQL, area_id)
    first = await db.fetchrow(_FIRST_ACKNOWLEDGED_SQL, area_id)
    arrived = await db.fetchrow(_FIRST_ARRIVED_SQL, area_id)
    answered = await db.fetch(ANSWERED_SQL, area_id, None)
    water = await db.fetch(water_used_sql("true"), area_id)
    requests = await db.fetch(_REQUESTS_SQL, area_id)
    entries = await db.fetch(
        _ENTRIES_SQL, area_id, list(_ABOUT_THE_FIRE), [CORRECTION, CIAR_LOCKED]
    )

    asked_for: list[str] = []
    for report in reports:
        asked_for += [a for a in report["agencies"] or [] if a not in asked_for]
    return {
        "reports": [
            {
                "at": _iso(r["created_at"]),
                "badge": badge_of(r["verified"]),
                "photo": bool(r["photo"]),
                "video": bool(r["video"]),
            }
            for r in reports
        ],
        "agencies_requested": asked_for,
        "roll_call": {
            key: (answers[key] if answers else 0) or 0
            for key in ("safe", "need_help", "not_in_area")
        },
        "fire_out_votes": (answers["fire_out_votes"] if answers else 0) or 0,
        "first_acknowledged": (
            {"at": _iso(first["at"]), "by": first["by"], "organization": first["organization"]}
            if first
            else None
        ),
        "first_arrived": (
            {
                "at": _iso(arrived["at"]),
                "by": arrived["by"],
                "organization": arrived["organization"],
                "unit": arrived["unit"],
            }
            if arrived
            else None
        ),
        "answered": [
            {"name": a["name"], "agency": a["agency"], "went": a["went"], "arrived": a["arrived"]}
            for a in answered
        ],
        "water": [
            {
                "source_type": w["source_type"],
                "name": w["name"],
                "before_pct": w["before_pct"],
                "after_pct": w["after_pct"],
            }
            for w in water
        ],
        "requests": [
            {
                "at": _iso(f["created_at"]),
                "kind": f["kind"],
                "what": request_words(
                    kind=f["kind"],
                    amount=f["amount"],
                    equipment=f["equipment"],
                    backup_agency=f["backup_agency"],
                ),
                "urgency": f["urgency"],
                "status": f["status"],
                "organization": f["organization"],
                "to_organization": f["to_organization"],
            }
            for f in requests
        ],
        "entries": [
            {
                "at": _iso(e["created_at"]),
                "action": e["action"],
                "by": e["by"],
                "organization": e["organization"],
                "role": e["role"],
                "detail": _entry_detail(
                    e["action"],
                    _state(e["before_state"]),
                    _state(e["after_state"]),
                    _state(e["metadata"]),
                ),
            }
            for e in entries
        ],
    }
