"""What is not kept for good (v1.12.74).

Nothing old was ever deleted, and the database of the free plan holds 500 MB. Once a
day (app/workers/housekeeping.py) the server deletes:

- alerts in people's lists, 30 days after they came. The newest "New Update!" stays,
  for it is what marks a person as told (app/workers/app_updates.py);
- where crews were, 7 days after their fire ended. When they went and arrived is in
  the dispatches;
- phones signed out or without RepLiT, 30 days after.

Reports, fires, dispatches, post-incident reports, CIARs, strikes and the audit log
are records and are not touched here.
"""

from __future__ import annotations

from app.core.logging import get_logger
from app.db.session import Database

log = get_logger(__name__)

# No more at once, so nobody waits for it.
_AT_ONCE = 5000

_OLD: dict[str, str] = {
    "alerts": """
        delete from public.notifications where id in (
            select n.id from public.notifications n
             where n.created_at < now() - interval '30 days'
               and (n.type <> 'app_update'
                    or exists (select 1 from public.notifications newer
                                where newer.user_id = n.user_id
                                  and newer.type = 'app_update'
                                  and newer.created_at > n.created_at))
             limit $1)
    """,
    "news for everyone": """
        delete from public.citizen_news where id in (
            select id from public.citizen_news
             where created_at < now() - interval '30 days' limit $1)
    """,
    "positions": """
        delete from public.responder_locations where id in (
            select l.id from public.responder_locations l
              join public.areas a on a.id = l.area_id
             where coalesce(a.resolved_at, a.rejected_at, a.declined_at, a.merged_at, a.closed_at)
                   < now() - interval '7 days'
             limit $1)
    """,
    "phones": """
        delete from public.device_tokens where id in (
            select id from public.device_tokens
             where not is_active and topic is null
               and updated_at < now() - interval '30 days' limit $1)
    """,
}


async def delete_old(db: Database) -> dict[str, int]:
    """How many of each were deleted. What fails is tried again the next day."""
    deleted: dict[str, int] = {}
    for what, query in _OLD.items():
        try:
            while gone := int((await db.execute(query, _AT_ONCE)).split()[-1]):
                deleted[what] = deleted.get(what, 0) + gone
                if gone < _AT_ONCE:
                    break
        except Exception:
            log.error("old_entries_not_deleted", what=what, exc_info=True)
    if deleted:
        log.info("old_entries_deleted", **{k.replace(" ", "_"): n for k, n in deleted.items()})
    return deleted
