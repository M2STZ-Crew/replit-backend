"""A person's list of alerts.

:func:`record_inbox` persists one ``public.notifications`` row per recipient,
called alongside the FCM pushes so users keep a history they can browse in-app.
jsonb is passed as a JSON string (no codec registered — see DB conventions). It
never raises (v1.12.74): the entry is written beside an alert, and one that could
not be written kept the alert itself from going out.

News for every citizen is one entry for all of them (app/services/citizen_news.py,
v1.12.74), and the list shows it among a citizen's own.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from asyncpg import Record

from app.core.logging import get_logger
from app.db.session import Database

log = get_logger(__name__)


async def record_inbox(
    db: Database,
    user_ids: Sequence[UUID],
    type_: str,
    title: str,
    body: str,
    data: dict[str, Any] | None = None,
) -> int:
    """Insert one inbox row per user. Best-effort; returns the number of rows."""
    ids = list(dict.fromkeys(user_ids))  # de-dupe, preserve order
    if not ids:
        return 0
    try:
        await db.execute(
            """
            insert into public.notifications (user_id, type, title, body, data)
            select uid, $2, $3, $4, $5::jsonb from unnest($1::uuid[]) as uid
            """,
            ids,
            type_,
            title,
            body,
            json.dumps(data or {}),
        )
    except Exception:
        log.error("inbox_not_recorded", inbox_type=type_, recipients=len(ids), exc_info=True)
        return 0
    log.info("inbox_recorded", inbox_type=type_, recipients=len(ids))
    return len(ids)


# The news for every citizen that is in the list of the person $1: of their world,
# and not from before they had an account.
_NEWS = """
  from public.users me
  join public.citizen_news n
    on n.is_practice = me.is_practice and n.created_at >= me.created_at
  left join public.citizen_news_marks m on m.news_id = n.id and m.user_id = me.id
 where me.id = $1
   and me.role::text = 'general_user'
   and m.mark is distinct from 'not_theirs'
"""
_NEWS_IS_READ = (
    "(m.mark is not null or n.created_at <= coalesce(me.news_read_until, '-infinity'))"
)


async def entries(db: Database, user_id: UUID, limit: int) -> list[Record]:
    """The newest entries of their list, newest first."""
    return await db.fetch(
        f"""
        select * from (
          (select id, type, title, body, data, is_read, created_at
             from public.notifications
            where user_id = $1
            order by created_at desc
            limit $2)
          union all
          (select n.id, n.type,
                  case when me.language = 'tl' then n.title_tl else n.title_en end,
                  case when me.language = 'tl' then n.body_tl else n.body_en end,
                  n.data, {_NEWS_IS_READ}, n.created_at
           {_NEWS}
            order by n.created_at desc
            limit $2)
        ) everything
        order by created_at desc
        limit $2
        """,
        user_id,
        limit,
    )


async def unread(db: Database, user_id: UUID) -> int:
    """How many entries of their list they have not read."""
    return int(
        await db.fetchval(
            f"""
            select (select count(*) from public.notifications
                     where user_id = $1 and is_read = false)
                 + (select count(*) {_NEWS} and not {_NEWS_IS_READ})
            """,
            user_id,
        )
        or 0
    )


async def mark_read(db: Database, user_id: UUID, entry_id: UUID) -> None:
    """One entry, their own or everybody's."""
    await db.execute(
        """
        with own as (
          update public.notifications set is_read = true where id = $2 and user_id = $1
        )
        insert into public.citizen_news_marks (news_id, user_id, mark)
        select n.id, $1, 'read' from public.citizen_news n where n.id = $2
        on conflict do nothing
        """,
        user_id,
        entry_id,
    )


async def mark_all_read(db: Database, user_id: UUID) -> None:
    """Everything that is in their list now."""
    await db.execute(
        """
        with own as (
          update public.notifications set is_read = true
           where user_id = $1 and is_read = false
        )
        update public.users set news_read_until = now()
         where id = $1 and role::text = 'general_user'
        """,
        user_id,
    )
