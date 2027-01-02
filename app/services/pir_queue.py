"""Who owes a Post-Incident Report, and when the CIAR may be written (12 Nov 2026).

"Only organizations that joined an incident can file a PIR"; "one
organization's PIR clears it for other joined organizations" (it must not);
"CIAR must not initialize until every joined organization has filed its PIR
(queue)".

A team *joined* an incident when someone of it went (``dispatch_logs``, not
withdrawn), and it is a fire team: Fire Volunteers or BFP, whose captains file
(PRD v14 §4.5.4; police, medical and barangay take part without a truck or crew
to record). Until v1.12.74 one that only acknowledged owed a report too, about a
truck that never left. A team is its organisation, or a captain who has none.

Every joined team files its own report. The incident stays at "To file" (status
``post_incident_report``) until the last of them has; only then is the CIAR
written, and it closes the incident when it is attached (v1.12.57,
app/services/ciar.py). An incident no fire team joined (the system account
pressed fire out on it) is filed by any captain who can see it, and one report is
enough.

Nobody waits for good (v1.12.74): a team is let off (``report_releases``) by the
central hub's Admin, who says why, or a week after the fire was out; and one whose
organisation is suspended or revoked owes nothing while it is. The CIAR then says
"No report from ...". It may still file until the CIAR is locked, and after that
its report is on record beside it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.services.audit import record_audit
from app.services.incident import COORDINATING_AGENCIES
from app.services.org_standing import FROZEN

# After this many days the CIAR no longer waits for a report. Fires that were out
# before there was such a rule have as long from its first day: nobody knew.
OVERDUE_DAYS = 7
RULE_FROM = datetime(2027, 1, 2, tzinfo=UTC)

_FIRE = ", ".join(f"'{a}'" for a in COORDINATING_AGENCIES)
_FROZEN = ", ".join(f"'{standing}'" for standing in FROZEN)


def went_teams_sql(area: str) -> str:
    """SQL rows (``team``): the fire teams that joined the Area ``area`` (an SQL
    expression), one row each, never null."""
    team = (
        "coalesce(d.organization_id, "
        "case when u.role::text = 'sub_admin' then d.responder_id end)"
    )
    return f"""
        select distinct {team} as team
          from public.dispatch_logs d
          join public.users u on u.id = d.responder_id
         where d.area_id = {area}
           and d.status <> 'withdrawn'
           and u.agency_type::text in ({_FIRE})
           and {team} is not null
    """


def _let_off_sql(area: str, team: str) -> str:
    """SQL predicate: the CIAR of ``area`` doesn't wait for ``team``."""
    return f"""
        (exists (select 1 from public.report_releases let_off
                  where let_off.area_id = {area} and let_off.team_id = {team})
         or exists (select 1 from public.organizations frozen
                     where frozen.id = {team}
                       and to_jsonb(frozen) ->> 'standing' in ({_FROZEN})))
    """


def expected_teams_sql(area: str) -> str:
    """SQL rows (``team``): the joined teams whose report the CIAR waits for, or
    has."""
    return f"""
        select went.team from ({went_teams_sql(area)}) went
         where not {_let_off_sql(area, "went.team")}
    """


def _filed_sql(area: str, team: str) -> str:
    return (
        "exists (select 1 from public.post_incident_reports pr "
        f"where pr.area_id = {area} and coalesce(pr.organization_id, pr.filed_by) = {team})"
    )


def waiting_count_sql(area: str) -> str:
    """SQL scalar: how many reports the CIAR of ``area`` still waits for."""
    return f"""
        (select count(*) from ({expected_teams_sql(area)}) e
          where not {_filed_sql(area, "e.team")})
    """


def nobody_joined_sql(area: str) -> str:
    """SQL predicate: no fire team went, and nothing has been filed or let off.
    Any captain's report will do."""
    return f"""
        (not exists ({went_teams_sql(area)})
         and not exists (select 1 from public.post_incident_reports done
                          where done.area_id = {area})
         and not exists (select 1 from public.report_releases done
                          where done.area_id = {area}))
    """


def reports_complete_sql(area: str) -> str:
    """SQL predicate: nobody owes a report for ``area`` any more. At
    ``post_incident_report`` such an incident waits only for its CIAR."""
    return f"({waiting_count_sql(area)} = 0 and not {nobody_joined_sql(area)})"


def report_due_sql(alias: str) -> str:
    """SQL predicate: fire out, and a team still owes its report. Not an Area
    that only waits for its CIAR, for which nobody has anything to send."""
    return (
        f"({alias}.status = 'post_incident_report' "
        f"and not {reports_complete_sql(f'{alias}.id')})"
    )


def ciar_pending_sql(alias: str) -> str:
    """SQL boolean: every report is in and the Area waits only for its CIAR.
    The case keeps the reports from being counted for any other Area."""
    return (
        f"case when {alias}.status = 'post_incident_report' "
        f"then {reports_complete_sql(f'{alias}.id')} else false end"
    )


@dataclass(frozen=True)
class PirProgress:
    """Who was expected to file for an incident, and who has."""

    # The joined teams, but for those let off that have not filed.
    expected: frozenset[UUID]
    filed: frozenset[UUID]
    waiting_names: tuple[str, ...] = ()
    # Let off, and nothing filed.
    let_off: frozenset[UUID] = frozenset()
    # Those still to file, in the order of their names.
    waiting_ids: tuple[UUID, ...] = ()

    @property
    def waiting(self) -> frozenset[UUID]:
        return self.expected - self.filed

    @property
    def complete(self) -> bool:
        """Every joined team has filed or was let off: its CIAR may be written, and
        the incident closes with it."""
        return bool(self.filed or self.let_off) and not self.waiting

    def may_file(self, team: UUID) -> bool:
        """Whether ``team`` may file: it joined — or no fire team did."""
        joined = self.expected | self.let_off
        return not joined or team in joined


async def pir_progress(db: Any, area_id: UUID) -> PirProgress:
    """Read who joined, who filed, and the names of those still to file.
    ``db`` is the pool or a connection inside the caller's transaction."""
    row = await db.fetchrow(
        f"""
        with joined as (
               select j.team, {_filed_sql("$1", "j.team")} as filed,
                      {_let_off_sql("$1", "j.team")} as let_off
                 from (select went.team from ({went_teams_sql("$1")}) went
                       union select r.team_id from public.report_releases r
                              where r.area_id = $1) j),
             waiting as (
               select j.team, coalesce(o.name, u.full_name, 'A team') as name
                 from joined j
                 left join public.organizations o on o.id = j.team
                 left join public.users u on u.id = j.team
                where not j.filed and not j.let_off)
        select
          coalesce((select array_agg(team) from joined where filed or not let_off), '{{}}')
            as expected,
          coalesce((select array_agg(team) from joined where let_off and not filed), '{{}}')
            as let_off,
          coalesce((select array_agg(distinct coalesce(p.organization_id, p.filed_by))
                      from public.post_incident_reports p where p.area_id = $1), '{{}}')
            as filed,
          coalesce((select array_agg(team order by name, team) from waiting), '{{}}')
            as waiting_ids,
          coalesce((select array_agg(name order by name, team) from waiting), '{{}}')
            as waiting_names
        """,
        area_id,
    )
    if row is None:
        return PirProgress(frozenset(), frozenset())
    return PirProgress(
        expected=frozenset(row.get("expected") or ()),
        filed=frozenset(row.get("filed") or ()),
        waiting_names=tuple(row.get("waiting_names") or ()),
        let_off=frozenset(row.get("let_off") or ()),
        waiting_ids=tuple(row.get("waiting_ids") or ()),
    )


# --------------------------------------------------------------------------- #
# Letting a team off
# --------------------------------------------------------------------------- #
# The joined teams of a fire that filed nothing and are let off, with why.
NO_REPORT_SQL = f"""
select j.team, coalesce(o.name, u.full_name) as name,
       coalesce(r.cause, 'suspended') as cause, r.reason
  from (select went.team from ({went_teams_sql("$1")}) went
        union select l.team_id from public.report_releases l where l.area_id = $1) j
  left join public.report_releases r on r.area_id = $1 and r.team_id = j.team
  left join public.organizations o on o.id = j.team
  left join public.users u on u.id = j.team
 where {_let_off_sql("$1", "j.team")} and not {_filed_sql("$1", "j.team")}
 order by name nulls last
"""


async def write_down_suspended(conn: Any, area_id: UUID) -> None:
    """As a fire closes: whom its CIAR did not wait for because their organisation
    is suspended or revoked. It may be restored, and the record says why."""
    await conn.execute(
        f"""
        insert into public.report_releases (area_id, team_id, cause)
        select $1, missing.team, 'suspended' from ({NO_REPORT_SQL}) missing
        on conflict (area_id, team_id) do nothing
        """,
        area_id,
    )


def waits_until(area: Mapping[str, Any], progress: PirProgress) -> datetime | None:
    """When the fire stops waiting for reports (:func:`let_off_overdue`); None for one
    that waits for none, and for a testing fire, which waits for good."""
    since = area["post_incident_report_at"]
    if area["status"] != "post_incident_report" or area["is_practice"] or since is None:
        return None
    if progress.complete:
        return None
    return max(since, RULE_FROM) + timedelta(days=OVERDUE_DAYS)


async def let_off_overdue(db: Any) -> int:
    """Let off every team that has not filed a week after the fire was out; how
    many. A testing fire waits for as long as it likes: nobody needs its CIAR."""
    if datetime.now(UTC) < RULE_FROM + timedelta(days=OVERDUE_DAYS):
        return 0
    async with db.acquire() as conn, conn.transaction():
        rows = await conn.fetch(
            f"""
            with late as (
                select a.id as area_id, went.team
                  from public.areas a
                  left join lateral ({went_teams_sql("a.id")}) went on true
                 where a.status = 'post_incident_report' and not a.is_practice
                   and a.post_incident_report_at < now() - make_interval(days => $1)
            ), added as (
                insert into public.report_releases (area_id, team_id, cause)
                select late.area_id, coalesce(late.team, late.area_id), 'overdue'
                  from late
                 where case when late.team is null
                            then not exists (select 1 from public.post_incident_reports p
                                              where p.area_id = late.area_id)
                            else not {_filed_sql("late.area_id", "late.team")} end
                on conflict (area_id, team_id) do nothing
                returning area_id, team_id
            )
            select added.area_id, coalesce(o.name, u.full_name) as name
              from added
              left join public.organizations o on o.id = added.team_id
              left join public.users u on u.id = added.team_id
            """,
            OVERDUE_DAYS,
        )
        for r in rows:
            await record_audit(
                conn,
                None,
                None,
                action="incident.report_let_off",
                entity_type="area",
                entity_id=r["area_id"],
                area_id=r["area_id"],
                metadata={"team": r["name"], "cause": "overdue", "days": OVERDUE_DAYS},
            )
    return len(rows)
