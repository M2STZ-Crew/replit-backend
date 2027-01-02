"""When a fire's own stations do not answer, the next ones are alerted (v1.12.69).

27 Dec 2026, answered "When help is needed": the neighbouring cities if no fire
station has acknowledged a fire 3 minutes after its first alert, or no fire
crew is on the way after 8; all of Metro Manila if that is still so 3 minutes
after theirs. The rule is ``alert_reach.reach_by_clock``.

Only the fire service counts: police who saw it cannot put it out. A police,
medical or barangay team that has already answered is left alone, though: it is
not the one that is missing.

A raised alarm alerts the others at once (app/api/routes/alarm_requests.py), and
so does a call for more units (app/api/routes/fire_codes.py). The tick looks at
both as well: for one whose server stopped in between, and for an agency that
was asked for only after it (v1.12.71), whose neighbours are needed too.

v1.12.74: the same clock looks for live fires whose alarm did not go out, because
the server or the database stopped on the way, and rings it; and it tells whoever
reported a fire that no station has answered (app/services/unanswered.py).

The tick runs every 20 s. A free-tier host that sleeps skips ticks while asleep;
a new report wakes it, and it then stays awake long enough for this
(app/workers/coordinator_pings.py).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.logging import get_logger
from app.db.session import Database, database
from app.services.alert_reach import (
    CLOCK_STOPS_S,
    EVERYONE,
    MOST_TRIES,
    NEIGHBOURS,
    reach_by_alarm,
    reach_by_clock,
)
from app.services.fire_code_notify import MORE_UNITS
from app.services.incident import COORDINATING_AGENCIES, active_area_sql
from app.services.incident_notify import alert_more_stations, ask_further, ring_unsent
from app.services.org_standing import not_frozen_sql
from app.services.unanswered import tell_nobody_reached, tell_waiting

log = get_logger(__name__)

_TICK_SECONDS = 20
_scheduler: AsyncIOScheduler | None = None

# How long an alarm may be on its way before it is rung again. In that time the
# request that takes the report in has rung it, or tried twice.
_ON_ITS_WAY_S = 30

# The live fires whose alarm did not go out: nothing of it was written down, or a
# step that was never confirmed (alert_reach.confirm). With the first report's
# sender, to whom their own fire is no news.
_UNRUNG_SQL = f"""
select a.id as area_id, first.report_id, first.reporter_id
  from public.areas a
  left join lateral (
    select r.id as report_id, r.reporter_id
      from public.area_reports ar join public.reports r on r.id = ar.report_id
     where ar.area_id = a.id
     order by r.created_at
     limit 1
  ) first on true
 where {active_area_sql("a")}
   and case when exists (select 1 from public.area_alerts al where al.area_id = a.id)
            then exists (select 1 from public.area_alerts al
                          where al.area_id = a.id and al.sent_at is null
                            and al.tries < {MOST_TRIES}
                            and al.alerted_at > now() - interval '{CLOCK_STOPS_S} seconds'
                            and coalesce(al.tried_at, al.alerted_at)
                                <= now() - interval '{_ON_ITS_WAY_S} seconds')
            else a.reported_at between now() - interval '{CLOCK_STOPS_S} seconds'
                                   and now() - interval '{_ON_ITS_WAY_S} seconds'
       end
"""

# The live fires that have an agency they have not alerted everywhere: how far
# each was alerted, when the fire service was (every fire asks for it), who has
# answered, and whether anyone asked for more units.
_WAITING_SQL = f"""
select a.id as area_id, a.alarm_level::text as alarm_level,
       array_agg(al.agency::text order by al.agency, al.reach) as agencies,
       array_agg(al.reach order by al.agency, al.reach) as reaches,
       coalesce(extract(epoch from now() - min(al.alerted_at)
         filter (where al.agency::text = any($1::text[]))), 0) as age,
       extract(epoch from now() - min(al.alerted_at)
         filter (where al.agency::text = any($1::text[]) and al.reach = {NEIGHBOURS}))
         as since_neighbours,
       exists (select 1 from public.fire_code_events e
                 join public.fire_codes fc on fc.id = e.fire_code_id
                where e.area_id = a.id and fc.code_number = $2) as more_units,
       array(select distinct aa.agency::text from public.area_acceptances aa
              where aa.area_id = a.id and aa.agency is not null) as acknowledged,
       array(select distinct u.agency_type::text
               from public.dispatch_logs d join public.users u on u.id = d.responder_id
              where d.area_id = a.id and d.status <> 'withdrawn'
                and u.agency_type is not null and u.is_active
                and {not_frozen_sql()}) as going,
       extract(epoch from now() - (select max(d.withdrawn_at) from public.dispatch_logs d
                                    where d.area_id = a.id)) as since_left
  from public.areas a
  join public.area_alerts al on al.area_id = a.id
 where {active_area_sql("a")}
 group by a.id
having count(*) filter (where al.reach = {EVERYONE}) < count(distinct al.agency)
"""


def _due(row: Mapping[str, Any]) -> list[tuple[int, str, set[str]]]:
    """How far a fire is to be alerted by now, why, and which agencies that
    leaves out: first what its alarm or a call for more units asks of every
    agency, then what the clock does of those that have not answered."""
    reach, reason = reach_by_alarm(row["alarm_level"]), "alarm"
    if reach < NEIGHBOURS and row["more_units"]:
        reach, reason = NEIGHBOURS, "more_units"
    due: list[tuple[int, str, set[str]]] = [(reach, reason, set())]
    # It runs for an hour from the first alert, and again once a crew has left.
    started = [float(s) for s in (row["age"], row.get("since_left")) if s is not None]
    if min(started) <= CLOCK_STOPS_S:
        fire = set(COORDINATING_AGENCIES)
        acknowledged, going = set(row["acknowledged"]), set(row["going"])
        since = row["since_neighbours"]
        by_clock, why = reach_by_clock(
            float(row["age"]),
            None if since is None else float(since),
            acknowledged=bool(acknowledged & fire),
            going=bool(going & fire),
        )
        if by_clock > reach:
            due.append((by_clock, why, (acknowledged | going) - fire))
    return due


async def run_station_alerts(db: Database) -> int:
    """One pass: alert the next stations to each fire that needs them. Returns
    how many people were alerted."""
    told = 0
    for row in await db.fetch(_WAITING_SQL, sorted(COORDINATING_AGENCIES), MORE_UNITS):
        # How far each agency was alerted: the reaches come in order.
        alerted = dict(zip(row["agencies"], row["reaches"], strict=True))
        for reach, reason, spared in _due(row):
            if all(alerted[agency] >= reach for agency in alerted.keys() - spared):
                continue
            try:
                told += await alert_more_stations(
                    db, row["area_id"], reach, reason, leave_out=spared
                )
            except Exception:
                log.error("station_alert_failed", area_id=str(row["area_id"]), exc_info=True)
    return told


async def ring_what_was_not(db: Database) -> int:
    """Ring the live fires whose alarm did not go out (v1.12.74). Returns how
    many there were."""
    rows = await db.fetch(_UNRUNG_SQL)
    for row in rows:
        try:
            log.error("alarm_did_not_go_out", area_id=str(row["area_id"]))
            await ring_unsent(
                db, row["area_id"], after=_ON_ITS_WAY_S, reported_by=row["reporter_id"]
            )
            if await ask_further(db, row["area_id"]) == 0 and row["report_id"] is not None:
                await tell_nobody_reached(db, row["report_id"])
        except Exception:
            log.error("alarm_not_rung_again", area_id=str(row["area_id"]), exc_info=True)
    return len(rows)


async def station_alerts_tick() -> None:
    """Scheduled job: run one pass against the shared database. One part that
    fails keeps none of the others from running."""
    if not database.is_connected:
        return
    for part in (ring_what_was_not, run_station_alerts, tell_waiting):
        try:
            await part(database)
        except Exception:
            log.error("station_alerts_tick_failed", part=part.__name__, exc_info=True)


def start_station_alerts_scheduler() -> None:
    """Start the scheduler (idempotent)."""
    global _scheduler
    if _scheduler is not None:
        return
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        station_alerts_tick,
        trigger="interval",
        seconds=_TICK_SECONDS,
        id="station_alerts",
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    log.info("station_alerts_scheduler_started")


def shutdown_station_alerts_scheduler() -> None:
    """Stop the scheduler (idempotent)."""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        log.info("station_alerts_scheduler_stopped")
