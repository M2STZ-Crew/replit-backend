"""Whoever reported a fire is told when nobody answers it (v1.12.74).

The app said "Responders notified" whether the alarm had reached anyone or not,
and its reporter waited for a truck that nobody had sent. Now they are told to
call 911, once a report:

- at once, if the alarm reached no phone and no open console of the fire service,
  in all of Metro Manila (:func:`tell_nobody_reached`);
- after :data:`WAIT_MINUTES`, if no station has acknowledged the fire by then
  (:func:`tell_waiting`, by the clock of app/workers/station_alerts.py).

It vibrates: no recording was made for it, and it plays none of another alert
(27 December 2026). It is an alert of its own type, which an app before v2.0.17
shows over any page; a stage of the report it would keep to itself while the
report's page is in front.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.core.logging import get_logger
from app.db.session import Database
from app.integrations.fcm import PushService, token_versions
from app.services.citizen_copy import NO_ANSWER, by_language, language_of
from app.services.notification_inbox import record_inbox
from app.services.push_tokens import retire_tokens

log = get_logger(__name__)

TYPE = "report_unanswered"

# By then the fire's own stations have had three minutes and their neighbours
# three more (alert_reach.reach_by_clock): all of Metro Manila is asked now.
WAIT_MINUTES = 6
# A server that slept says nothing about a report from long ago.
_STOPS_MINUTES = 60

# Each report once, whoever comes first: this is what claims it.
_CLAIM_SQL = """
update public.reports r
   set unanswered_told_at = now()
  from public.area_reports ar
  join public.areas a on a.id = ar.area_id
 where ar.report_id = r.id
   and a.status = 'reported'
   and r.unanswered_told_at is null
   and r.reporter_id is not null
   and {which}
returning r.reporter_id, a.id as area_id,
          (select u.language from public.users u where u.id = r.reporter_id) as language
"""

_WAITING = f"""
r.created_at between now() - interval '{_STOPS_MINUTES} minutes'
                 and now() - interval '{WAIT_MINUTES} minutes'
"""


async def tell_nobody_reached(db: Database, report_id: UUID) -> int:
    """No station could be reached for this report. Returns how many were told.
    Never raises."""
    try:
        rows = await db.fetch(_CLAIM_SQL.format(which="r.id = $1"), report_id)
        return await _tell(db, rows, "nobody_reached")
    except Exception:
        log.error("nobody_reached_untold", report_id=str(report_id), exc_info=True)
        return 0


async def tell_waiting(db: Database) -> int:
    """Every report that has waited too long. Returns how many people were told."""
    return await _tell(db, await db.fetch(_CLAIM_SQL.format(which=_WAITING)), "no_answer")


async def _tell(db: Database, rows: list[Any], event: str) -> int:
    push = PushService()
    for area_id in {r["area_id"] for r in rows}:
        data = {"area_id": str(area_id), "event": event}
        languages = {
            r["reporter_id"]: language_of(r["language"]) for r in rows if r["area_id"] == area_id
        }
        for language, ids in by_language(languages).items():
            title, body = NO_ANSWER[event][language]
            tokens = await db.fetch(
                "select fcm_token, app_version from public.device_tokens "
                "where user_id = any($1::uuid[]) and is_active",
                ids,
            )
            result = await push.send_to_tokens(
                tokens=[t["fcm_token"] for t in tokens],
                title=title,
                body=body,
                data={"type": TYPE, **data},
                silent=True,
                # The next news of the report takes its place in the shade.
                tag=f"report-{area_id}",
                versions=token_versions(tokens),
            )
            await retire_tokens(db, result.invalid_tokens)
            await record_inbox(db, ids, TYPE, title, body, data)
    if rows:
        log.warning("reporters_told_to_call_911", lifecycle_event=event, people=len(rows))
    return len(rows)
