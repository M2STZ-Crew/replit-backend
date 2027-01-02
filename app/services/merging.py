"""Two fires that may be one: merged, or kept apart (v1.12.74).

Reports of one fire that are more than 50 m apart make two of it
(app/services/clustering.py). Two that are less than 100 m apart are shown for two
minutes to whoever may decide for both; after that they stay two.

The one that is further along stays, whichever it is, and everything around the
other goes over to it: its reports, who acknowledged it, the stations it alerted,
the neighbours it asked and who of them needs help. That is one transaction which
holds both fires: a report, a reject or a crew that leaves in the same moment comes
before it or after it.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg
from fastapi import Request

from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.core.logging import get_logger
from app.db.session import Database
from app.schemas.auth import AuthenticatedUser
from app.schemas.notification import ROLL_CALL_ANSWERS
from app.services import alert_reach
from app.services.access import DECIDE_OVERLAPS, admin_access
from app.services.audit import record_audit
from app.services.clustering import recompute_area
from app.services.incident import active_area_sql, requested_sql, visible_agencies
from app.services.incident_notify import notify_incident_reporters
from app.services.practice import same_world_sql

log = get_logger(__name__)

# How far along a live fire is, and the news of each stage to those who reported it.
_STAGES = ("reported", "verified", "en_route", "arrived")
_NEWS = {
    "verified": "incident_verified",
    "en_route": "incident_en_route",
    "arrived": "incident_arrived",
}
# Nobody is on the way to it yet.
_MAY_GO = ("reported", "verified")


def _ahead_sql(alias: str) -> str:
    """The order in which two fires stay: the one further along, then the one
    reported first."""
    stages = ", ".join(f"'{stage}'" for stage in reversed(_STAGES))
    return (
        f"array_position(array[{stages}], {alias}.status::text), "
        f"{alias}.reported_at, {alias}.id"
    )


@dataclass(frozen=True)
class _Fire:
    id: UUID
    status: str
    designation: str
    reported_at: datetime

    @property
    def stage(self) -> int:
        return _STAGES.index(self.status) if self.status in _STAGES else -1


# --------------------------------------------------------------------------- #
# Who decides
# --------------------------------------------------------------------------- #
async def _decides_on(
    db: Database, staff: AuthenticatedUser, area_ids: Collection[UUID]
) -> set[UUID]:
    """Of these fires, the ones this account may merge or keep apart: a
    Coordinator's and an Admin's own, which asked for their agency and alerted
    their station. All of them for the central hub's Admin; none for a Responder."""
    access = admin_access(staff)
    if access is not None:
        agencies = access.act_agencies if access.can(DECIDE_OVERLAPS) else ()
    else:
        agencies = visible_agencies(staff) if staff.role == "sub_admin" else ()
    if agencies is None:
        return set(area_ids)
    if not agencies or not area_ids:
        return set()
    asked = {
        r["id"]
        for r in await db.fetch(
            f"select a.id from public.areas a where a.id = any($1::uuid[]) "
            f"and {requested_sql('a.id', 2)}",
            list(area_ids),
            list(agencies),
        )
    }
    seen = await alert_reach.seen_by(db, staff, asked)
    return {i for i in asked if i not in seen or seen[i].alerted is not False}


async def pending(db: Database, staff: AuthenticatedUser) -> list[dict[str, Any]]:
    """The pairs that still wait for this account's decision. ``area_a`` is the
    fire that would stay, ``area_b`` the one that would join it."""
    rows = await db.fetch(
        f"""
        select o.id, stays.id as area_a_id, joins.id as area_b_id,
               stays.designation as area_a_designation,
               joins.designation as area_b_designation,
               o.distance_m, o.expires_at, o.created_at
          from public.area_overlaps o
          join lateral (
              select a.* from public.areas a
               where a.id in (o.area_a_id, o.area_b_id)
               order by {_ahead_sql("a")}
               limit 1
          ) stays on true
          join public.areas joins
            on joins.id in (o.area_a_id, o.area_b_id) and joins.id <> stays.id
         where o.decision is null
           and o.expires_at > now()
           and {same_world_sql(staff.is_practice, "stays")}
           and {active_area_sql("stays")}
           and joins.status::text = any($1::text[])
         order by o.created_at
        """,
        list(_MAY_GO),
    )
    mine = await _decides_on(db, staff, {r[k] for r in rows for k in ("area_a_id", "area_b_id")})
    return [dict(r) for r in rows if r["area_a_id"] in mine and r["area_b_id"] in mine]


async def _assert_may_decide(
    db: Database, staff: AuthenticatedUser, overlap_id: UUID
) -> tuple[UUID, UUID]:
    """The two fires, or a 404 or 403, and a 400 once it is decided."""
    pair = await db.fetchrow(
        f"""
        select o.area_a_id, o.area_b_id, o.decision::text as decision,
               o.expires_at < now() as late
          from public.area_overlaps o
          join public.areas a on a.id = o.area_a_id
         where o.id = $1 and {same_world_sql(staff.is_practice, "a")}
        """,
        overlap_id,
    )
    if pair is None:
        raise NotFoundError("Overlap not found.")
    _assert_open(pair)
    both = {pair["area_a_id"], pair["area_b_id"]}
    if await _decides_on(db, staff, both) != both:
        raise ForbiddenError(
            "Only a Coordinator or an Admin whose station both incidents alerted can "
            "merge them or keep them apart."
        )
    return pair["area_a_id"], pair["area_b_id"]


def _assert_open(pair: Any) -> None:
    if pair["decision"] is not None:
        raise BadRequestError(
            "Somebody has already merged them."
            if pair["decision"] == "merge"
            else "Somebody has already kept them apart."
        )
    if pair["late"]:
        raise BadRequestError("The two minutes to decide have passed, so they stay separate.")


async def _hold(conn: asyncpg.Connection, overlap_id: UUID) -> None:
    """The pair, held until the decision is written: one decision, not two."""
    pair = await conn.fetchrow(
        "select decision::text as decision, expires_at < now() as late "
        "from public.area_overlaps where id = $1 for update",
        overlap_id,
    )
    if pair is None:
        raise NotFoundError("Overlap not found.")
    _assert_open(pair)


async def _write_down(
    conn: asyncpg.Connection, overlap_id: UUID, decision: str, staff: AuthenticatedUser
) -> None:
    await conn.execute(
        """
        update public.area_overlaps
           set decision = $2::public.overlap_decision, decided_by = $3, decided_at = now()
         where id = $1
        """,
        overlap_id,
        decision,
        staff.id,
    )


# --------------------------------------------------------------------------- #
# Kept apart
# --------------------------------------------------------------------------- #
async def keep_apart(
    db: Database, request: Request | None, staff: AuthenticatedUser, overlap_id: UUID
) -> None:
    """They are two. It is also what happens when nobody decides in time."""
    pair = await _assert_may_decide(db, staff, overlap_id)
    async with db.acquire() as conn, conn.transaction():
        await _hold(conn, overlap_id)
        await _write_down(conn, overlap_id, "keep_separate", staff)
        older, newer = [
            r["id"]
            for r in await conn.fetch(
                "select id from public.areas where id = any($1::uuid[]) "
                "order by reported_at, id",
                list(pair),
            )
        ]
        # On the newer fire, which is the one the decision was about. A
        # Coordinator's "My decisions" reads it back (GET /audit-logs).
        await record_audit(
            conn,
            request,
            staff,
            action="area.keep_separate",
            entity_type="area_overlap",
            entity_id=overlap_id,
            area_id=newer,
            metadata={"other_area_id": str(older)},
        )
    log.info("overlap_kept_separate", overlap_id=str(overlap_id), staff_id=str(staff.id))


# --------------------------------------------------------------------------- #
# Merged
# --------------------------------------------------------------------------- #
# Each takes the fire that stays ($1) and the one that joins it ($2).
_MOVE_REPORTS = """
with moved as (
    delete from public.area_reports where area_id = $2 returning report_id, added_at
)
insert into public.area_reports (area_id, report_id, added_at)
select $1, report_id, added_at from moved
on conflict (area_id, report_id) do nothing
"""

_ACKNOWLEDGED = """
insert into public.area_acceptances
       (area_id, user_id, agency, organization_id, is_first, accepted_at)
select $1, user_id, agency, organization_id, false, accepted_at
  from public.area_acceptances where area_id = $2
on conflict (area_id, user_id) do nothing
"""

# Whoever was not reminded of the one that stays goes on being reminded.
_REMINDERS = """
insert into public.coordinator_pings
       (area_id, user_id, started_at, step, stopped_at, stop_reason, reach)
select $1, user_id, started_at, step, stopped_at, stop_reason, reach
  from public.coordinator_pings where area_id = $2
on conflict (area_id, user_id) do nothing
"""

# One line for each neighbour asked about either: nobody is asked twice, and of two
# answers a word about themself counts, then the later one.
_NEIGHBOURS = """
insert into public.neighborhood_notifications
       (area_id, user_id, alerts_sent, last_sent_at, response, responded_at)
select $1, asked.user_id, asked.alerts_sent, asked.last_sent_at,
       answer.response, answer.responded_at
  from (select user_id, max(alerts_sent) as alerts_sent, max(last_sent_at) as last_sent_at
          from public.neighborhood_notifications
         where area_id in ($1, $2)
         group by user_id) asked
  left join lateral (
      select n.response, n.responded_at
        from public.neighborhood_notifications n
       where n.area_id in ($1, $2) and n.user_id = asked.user_id and n.response is not null
       order by n.response::text = any($3::text[]) desc, n.responded_at desc nulls last
       limit 1
  ) answer on true
on conflict (area_id, user_id) do update
   set alerts_sent = excluded.alerts_sent, last_sent_at = excluded.last_sent_at,
       response = excluded.response, responded_at = excluded.responded_at
"""

_HELP = """
insert into public.help_requests as kept
       (area_id, user_id, lat, lng, accuracy_m, raised_at)
select $1, user_id, lat, lng, accuracy_m, raised_at
  from public.help_requests where area_id = $2
on conflict (area_id, user_id) do update
   set lat = excluded.lat, lng = excluded.lng, accuracy_m = excluded.accuracy_m,
       raised_at = excluded.raised_at
 where excluded.raised_at > kept.raised_at
"""


async def merge(
    db: Database, request: Request | None, staff: AuthenticatedUser, overlap_id: UUID
) -> None:
    """They are one. 409 if either has ended (``area_ended``), or once crews are
    on their way to both (``crews_on_both``)."""
    pair = await _assert_may_decide(db, staff, overlap_id)
    async with db.acquire() as conn, conn.transaction():
        stays, joins = await _hold_fires(conn, pair)
        await _hold(conn, overlap_id)
        moved = await conn.fetch(
            "select distinct r.reporter_id from public.area_reports ar "
            "join public.reports r on r.id = ar.report_id "
            "where ar.area_id = $1 and r.reporter_id is not null",
            joins.id,
        )
        await conn.execute(_MOVE_REPORTS, stays.id, joins.id)
        await _take_along(conn, stays.id, joins.id)
        # 'merged' is an ending of its own (Section 4.1): as 'rejected' it would
        # count as a false report.
        await conn.execute(
            """
            update public.areas
               set status = 'merged', merged_at = now(), merged_by = $3,
                   merged_into_area_id = $2
             where id = $1
            """,
            joins.id,
            stays.id,
            staff.id,
        )
        # What had joined that one before is in this one now.
        await conn.execute(
            "update public.areas set merged_into_area_id = $2 where merged_into_area_id = $1",
            joins.id,
            stays.id,
        )
        await conn.execute(
            "update public.areas set reported_at = $2 where id = $1 and reported_at > $2",
            stays.id,
            joins.reported_at,
        )
        await recompute_area(conn, stays.id)
        await _write_down(conn, overlap_id, "merge", staff)
        # Filed with the fire that stays: the other has no reports left, by which
        # an agency's reading of the audit log finds a fire.
        await record_audit(
            conn,
            request,
            staff,
            action="area.merge",
            entity_type="area",
            entity_id=joins.id,
            area_id=stays.id,
            before_state={"status": joins.status},
            after_state={"status": "merged"},
            metadata={
                "overlap_id": str(overlap_id),
                "merged_area_id": str(joins.id),
                "merged_designation": joins.designation,
                "kept_designation": stays.designation,
                "kept_status": stays.status,
            },
        )
    log.info("overlap_merged", keep=str(stays.id), dropped=str(joins.id), staff_id=str(staff.id))
    await _tell(db, staff, stays, joins, {r["reporter_id"] for r in moved})


async def _hold_fires(
    conn: asyncpg.Connection, pair: tuple[UUID, UUID]
) -> tuple[_Fire, _Fire]:
    """The two, held until this is done: the one that stays and the one that
    joins it. Not "for update", which would also hold up a row that only names
    one of them."""
    rows = await conn.fetch(
        "select id, status::text as status, designation, reported_at from public.areas "
        "where id = any($1::uuid[]) order by id for no key update",
        list(pair),
    )
    fires = [_Fire(r["id"], r["status"], r["designation"], r["reported_at"]) for r in rows]
    if len(fires) != 2 or any(f.stage < 0 for f in fires):
        raise ConflictError(
            "One of the two incidents has ended, so they stay separate.",
            error_code="area_ended",
        )
    stays, joins = sorted(fires, key=lambda f: (-f.stage, f.reported_at, f.id))
    if joins.status not in _MAY_GO:
        raise ConflictError(
            "Crews are on their way to both incidents, so they stay separate.",
            error_code="crews_on_both",
        )
    return stays, joins


async def _take_along(conn: asyncpg.Connection, stays: UUID, joins: UUID) -> None:
    """What went on around the one, on the other. Each in a savepoint: the merge
    stands without it, and at worst somebody is asked or alerted once more."""
    everything: tuple[tuple[str, str, tuple[Any, ...]], ...] = (
        ("alerts", alert_reach.CARRY_OVER_SQL, ()),
        ("acknowledged", _ACKNOWLEDGED, ()),
        ("reminders", _REMINDERS, ()),
        ("neighbours", _NEIGHBOURS, (list(ROLL_CALL_ANSWERS),)),
        ("help", _HELP, ()),
    )
    for what, query, args in everything:
        try:
            async with conn.transaction():
                await conn.execute(query, stays, joins, *args)
        except Exception:
            log.error("merge_left_behind", what=what, area_id=str(stays), exc_info=True)


async def _tell(
    db: Database, staff: AuthenticatedUser, stays: _Fire, joins: _Fire, reporters: set[UUID]
) -> None:
    """Every map, list and open page. Whoever reported the one that joined hears
    how far the other is, as its own reporters did."""
    # Here, not above: the routes import this module.
    from app.api.routes.incidents import finish_incident_change

    for area_id in (stays.id, joins.id):
        try:
            await finish_incident_change(db, area_id, "incident_merged")
        except Exception:
            log.error("merge_not_announced", area_id=str(area_id), exc_info=True)
    news = _NEWS.get(stays.status)
    if news is None or stays.stage <= joins.stage:
        return
    try:
        await notify_incident_reporters(db, stays.id, news, skip=staff.id, only=reporters)
    except Exception:
        log.error("merged_reporters_not_told", area_id=str(stays.id), exc_info=True)


async def goes_on_as(db: Database, area_id: UUID) -> UUID:
    """The fire itself, or the one it was merged into: a page opened before that
    still names the old one, and what is said there must not be lost."""
    into: UUID | None = await db.fetchval(
        "select merged_into_area_id from public.areas where id = $1", area_id
    )
    return into or area_id
