"""Who is going to a fire, and what follows when they can't come (v1.12.74).

While somebody is going, no other station is asked, and whoever reported the fire
reads that help is on the way. So nobody is on the way to two fires, and a crew that
can't come leaves: with "I can't go" (POST /incidents/{id}/withdraw), by going to
another fire, or when its account or its organization is switched off.

Whoever had arrived has been there, and their organization still marks that fire out.
Once nobody is left who could, the fire is open again: its stations hear of it once
more, and the clock to the next cities runs on (app/workers/station_alerts.py).
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from uuid import UUID

import asyncpg
from fastapi import Request

from app.core.exceptions import ForbiddenError
from app.core.logging import get_logger
from app.db.session import Database
from app.schemas.auth import AuthenticatedUser
from app.services.audit import record_audit
from app.services.fire_broadcast import spawn
from app.services.incident_notify import ring_again
from app.services.org_standing import FROZEN

log = get_logger(__name__)

# A person's own crews ($2), or those of an organization ($3).
_THEIRS = """
d.status = 'active' and (d.responder_id = $2 or d.organization_id = $3
  or d.responder_id in (select m.id from public.users m where m.primary_org_id = $3))
"""

_LEAVE_SQL = f"""
update public.dispatch_logs d
   set status = (case when d.arrived_at is null then 'withdrawn' else 'completed' end)
                ::public.dispatch_status,
       withdrawn_at = case when d.arrived_at is null then now() end,
       completed_at = case when d.arrived_at is null then null else now() end
 where d.area_id = any($1::uuid[]) and {_THEIRS}
returning d.area_id
"""

# Of these fires, those that somebody was going to and that nobody is left to end.
_NOBODY_LEFT_SQL = """
select a.id
  from public.areas a
 where a.id = any($1::uuid[]) and a.status in ('en_route', 'arrived')
   and not exists (
       select 1
         from public.dispatch_logs d
         join public.users u on u.id = d.responder_id
         left join public.organizations o on o.id = d.organization_id
        where d.area_id = a.id
          and (d.status = 'active'
               or (d.status = 'completed'
                   and case when o.id is null then u.is_active
                            else coalesce(to_jsonb(o) ->> 'standing', 'active')
                                 <> all($2::text[]) end)))
"""


@dataclass(frozen=True)
class Left:
    """A fire that somebody has left."""

    area_id: UUID
    # Nobody else is going.
    open_again: bool


async def hold(conn: asyncpg.Connection, area_ids: Collection[UUID]) -> dict[UUID, str]:
    """These fires' stages, held until the transaction ends. Always in one order: two
    people who change places at two fires would else wait for each other."""
    rows = await conn.fetch(
        "select id, status::text as status from public.areas "
        "where id = any($1::uuid[]) order by id for no key update",
        list(area_ids),
    )
    return {r["id"]: r["status"] for r in rows}


async def on_duty(conn: asyncpg.Connection, user: AuthenticatedUser) -> list[UUID]:
    """The fires this person is going to, before they go to another: nobody else says
    so for them meanwhile. A 403 if their account or organization was switched off a
    moment ago."""
    active = await conn.fetchval(
        "select is_active from public.users where id = $1 for no key update", user.id
    )
    standing = "active"
    if user.primary_org_id is not None:
        standing = await conn.fetchval(
            "select coalesce(to_jsonb(o) ->> 'standing', 'active') "
            "from public.organizations o where o.id = $1 for share",
            user.primary_org_id,
        )
    if active is False or standing in FROZEN:
        raise ForbiddenError("Your account was switched off, so you can't respond.")
    rows = await conn.fetch(
        "select area_id from public.dispatch_logs where responder_id = $1 and status = 'active'",
        user.id,
    )
    return [r["area_id"] for r in rows]


async def leave(
    conn: asyncpg.Connection,
    request: Request | None,
    actor: AuthenticatedUser,
    *,
    why: str,
    person: UUID | None = None,
    organization: UUID | None = None,
    only: UUID | None = None,
    but: UUID | None = None,
) -> list[Left]:
    """Take a person, or everyone of an organization, off the fires they are going to
    (``only`` that one, or all ``but`` one), in the caller's transaction. :func:`tell`
    follows once it is committed."""
    rows = await conn.fetch(
        f"""
        select distinct d.area_id from public.dispatch_logs d
         where ($1::uuid is null or d.area_id = $1) and {_THEIRS}
           and d.area_id is distinct from $4
        """,
        only,
        person,
        organization,
        but,
    )
    if not rows:
        return []
    before = await hold(conn, [r["area_id"] for r in rows])
    gone = [r["area_id"] for r in await conn.fetch(_LEAVE_SQL, list(before), person, organization)]
    empty = {r["id"] for r in await conn.fetch(_NOBODY_LEFT_SQL, list(before), list(FROZEN))}
    for area_id in sorted(set(gone)):
        await record_audit(
            conn,
            request,
            actor,
            action="incident.withdraw",
            entity_type="area",
            entity_id=area_id,
            area_id=area_id,
            metadata={"why": why, "responders": gone.count(area_id)},
        )
        if area_id in empty:
            await _open_again(conn, request, actor, area_id, before[area_id])
    return [Left(area_id, area_id in empty) for area_id in sorted(set(gone))]


async def _open_again(
    conn: asyncpg.Connection,
    request: Request | None,
    actor: AuthenticatedUser,
    area_id: UUID,
    before: str,
) -> None:
    """Acknowledged, and nobody going. The next crew's times are its own."""
    await conn.execute(
        """
        update public.areas a
           set status = 'verified', en_route_at = null, arrived_at = null,
               verified_by = case when exists (
                                 select 1 from public.users u where u.id = a.verified_by
                                    and u.role in ('admin', 'sub_admin', 'response_team'))
                                  then a.verified_by else $2 end
         where a.id = $1
        """,
        area_id,
        actor.id,
    )
    await record_audit(
        conn,
        request,
        actor,
        action="incident.open_again",
        entity_type="area",
        entity_id=area_id,
        area_id=area_id,
        before_state={"status": before},
        after_state={"status": "verified"},
    )


def tell(db: Database, left: list[Left], *, but: UUID | None = None) -> None:
    """Show it on every screen, and ring for the fires that are open again, once the
    request has answered. ``but`` left by themself and needn't hear it."""
    if left:
        spawn(_tell(db, left, but))


async def _tell(db: Database, left: list[Left], but: UUID | None) -> None:
    # Here, not above: the routes import this module.
    from app.api.routes.incidents import finish_incident_change

    for fire in left:
        log.info("crew_left", area_id=str(fire.area_id), open_again=fire.open_again)
        try:
            await finish_incident_change(
                db, fire.area_id, "incident_open_again" if fire.open_again else "responder_left"
            )
        except Exception:
            log.error("crew_left_not_shown", area_id=str(fire.area_id), exc_info=True)
        if fire.open_again:
            await ring_again(db, fire.area_id, skip=but, reason="crew_left")
