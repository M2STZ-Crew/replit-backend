"""When a fire's own stations do not answer, the next ones are alerted (v1.12.69).

27 Dec 2026, answered "When help is needed": the neighbouring cities if no fire
station has acknowledged a fire 3 minutes after its first alert, or no fire
crew is on the way after 8; all of Metro Manila if that is still so 3 minutes
after theirs. The rule is ``alert_reach.reach_by_clock``.

Only the fire service counts: police who saw it cannot put it out. A police,
medical or barangay team that has already answered is left alone, though: it is
not the one that is missing.

A raised alarm alerts the others at once (app/api/routes/alarm_requests.py). The
tick looks at the level as well, for a raise whose server stopped in between.

The tick runs every 20 s. A free-tier host that sleeps skips ticks while asleep;
a new report wakes it, and it then stays awake long enough for this
(app/workers/coordinator_pings.py).
"""

from __future__ import annotations

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.logging import get_logger
from app.db.session import Database, database
from app.services.alert_reach import (
    CLOCK_STOPS_S,
    EVERYONE,
    NEIGHBOURS,
    OWN_CITY,
    reach_by_alarm,
    reach_by_clock,
)
from app.services.incident import COORDINATING_AGENCIES, active_area_sql
from app.services.incident_notify import alert_more_stations

log = get_logger(__name__)

_TICK_SECONDS = 20
_scheduler: AsyncIOScheduler | None = None

# The live fires that have not alerted everyone, by what the fire service was
# told (every fire asks for it) and who has answered.
_WAITING_SQL = f"""
select a.id as area_id, a.alarm_level::text as alarm_level, max(al.reach) as reach,
       extract(epoch from now() - min(al.alerted_at)) as age,
       extract(epoch from now() - min(al.alerted_at) filter (where al.reach = {NEIGHBOURS}))
         as since_neighbours,
       array(select distinct aa.agency::text from public.area_acceptances aa
              where aa.area_id = a.id and aa.agency is not null) as acknowledged,
       array(select distinct u.agency_type::text
               from public.dispatch_logs d join public.users u on u.id = d.responder_id
              where d.area_id = a.id and d.status <> 'withdrawn'
                and u.agency_type is not null) as going
  from public.areas a
  join public.area_alerts al on al.area_id = a.id and al.agency::text = any($1::text[])
 where {active_area_sql("a")}
 group by a.id
having max(al.reach) < {EVERYONE}
"""


async def run_station_alerts(db: Database) -> int:
    """One pass: alert the next stations to each fire that needs them. Returns
    how many people were alerted."""
    fire = set(COORDINATING_AGENCIES)
    told = 0
    for row in await db.fetch(_WAITING_SQL, sorted(fire)):
        acknowledged, going = set(row["acknowledged"]), set(row["going"])
        reach, reason = OWN_CITY, "new"
        if float(row["age"]) <= CLOCK_STOPS_S:
            since = row["since_neighbours"]
            reach, reason = reach_by_clock(
                float(row["age"]),
                None if since is None else float(since),
                acknowledged=bool(acknowledged & fire),
                going=bool(going & fire),
            )
        answered = (acknowledged | going) - fire
        by_alarm = reach_by_alarm(row["alarm_level"])
        if by_alarm > max(reach, int(row["reach"])):
            reach, reason, answered = by_alarm, "alarm", set()
        if reach <= int(row["reach"]):
            continue
        try:
            told += await alert_more_stations(
                db, row["area_id"], reach, reason, leave_out=answered
            )
        except Exception:
            log.error("station_alert_failed", area_id=str(row["area_id"]), exc_info=True)
    return told


async def station_alerts_tick() -> None:
    """Scheduled job: run one pass against the shared database."""
    if not database.is_connected:
        return
    try:
        await run_station_alerts(database)
    except Exception:
        log.error("station_alerts_tick_failed", exc_info=True)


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
