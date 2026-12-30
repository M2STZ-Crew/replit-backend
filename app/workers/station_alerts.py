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
    NEIGHBOURS,
    reach_by_alarm,
    reach_by_clock,
)
from app.services.fire_code_notify import MORE_UNITS
from app.services.incident import COORDINATING_AGENCIES, active_area_sql
from app.services.incident_notify import alert_more_stations

log = get_logger(__name__)

_TICK_SECONDS = 20
_scheduler: AsyncIOScheduler | None = None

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
                and u.agency_type is not null) as going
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
    if float(row["age"]) <= CLOCK_STOPS_S:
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
