"""Crowdsourced neighborhood notification worker (Section 3.5).

Every 60 s, for each active area, pushes an alert — in each user's language
(citizen_copy.NEIGHBOUR_ALERT: Tagalog, or English) — to the citizens whose
last known location is within 100 m of the centroid (12 Nov 2026: "100m
corroboration"; PRD v13/v14 §4.2 had 150 m, and 300 m before it dragged in too
many unrelated households in dense Pasay) and was reported within the last
NEIGHBORHOOD_LOCATION_MAX_AGE_MINUTES (30): a location the phone sent hours ago is
where they were, not where they are (5 Nov 2026, issue list 2.2) — excluding the area's reporters,
users who already responded (Report/Ignore), users at the 10-alert cap and anyone
alerted in the last 60 s — and records per-(area, user) state. Stops
automatically once an incident is resolved or rejected (only active areas are
processed).

When the fire is out, whoever was alerted to it hears that too (v1.12.65; 27 Dec
2026, answered "Yes, tell them"): notify_neighbors_fire_out.

Never staff (v1.12.65): theirs is their agency's "New incident". A coordinator
near a new fire heard both at once, up to ten times over, and the alert led them
to an incident, not to the question it asks.
"""

from __future__ import annotations

from uuid import UUID

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import Database, database
from app.integrations.fcm import PushService, SoundCategory, token_versions
from app.services import report_strikes
from app.services.citizen_copy import (
    NEIGHBOUR_ALERT,
    Language,
    by_language,
    language_of,
    nearby_fire_out,
)
from app.services.incident import active_area_sql
from app.services.notification_inbox import record_inbox
from app.services.practice import same_kind_as_area_sql

log = get_logger(__name__)

# The Tagalog alert PRD v14 §4.2 was written with; residents who read the app in
# English get NEIGHBOUR_ALERT["en"].
_ALERT_TITLE, _ALERT_BODY = NEIGHBOUR_ALERT["tl"]
# Nobody farther than this from the fire is alerted (PRD v14 §4.2, §4.13.3).
NEIGHBORHOOD_RADIUS_M = 100
_MAX_ALERTS = 10
_BATCH = 500  # FCM's most in one multicast

# Whoever was alerted to fire $1, or to one that was merged into it. Not who
# reported it: they hear the stages of their report. Nor who asked for no more
# alerts about it: the app promises that for "Ignore" and "Not in the area".
_ALERTED_SQL = """
with recursive fires as (
    select $1::uuid as id
    union
    select a.id from public.areas a join fires f on a.merged_into_area_id = f.id
)
select distinct u.id as user_id, u.language
  from public.neighborhood_notifications nn
  join fires on fires.id = nn.area_id
  join public.users u on u.id = nn.user_id
 where nn.alerts_sent > 0
   and coalesce(nn.response::text, '') not in ('ignore', 'not_in_area')
   and u.role::text = 'general_user'
   and (to_jsonb(u) ->> 'deletion_requested_at') is null
   and u.id not in (
       select r.reporter_id from public.area_reports ar
         join public.reports r on r.id = ar.report_id
        where ar.area_id = $1 and r.reporter_id is not null
   )
"""

_scheduler: AsyncIOScheduler | None = None


async def notify_area_neighbors(
    db: Database, push: PushService, area_id: UUID, lat: float, lng: float
) -> int:
    """Push the alert to eligible citizens near an area; return the number alerted."""
    # Verify-first (v1.12.41): a fire only residents on verify-first after
    # prank reports have reported waits for staff to verify it.
    if await report_strikes.held_for_verification(db, area_id):
        return 0
    point = f"SRID=4326;POINT({lng} {lat})"
    max_age = get_settings().neighborhood_location_max_age_minutes
    users = await db.fetch(
        f"""
        select u.id as user_id, u.language
        from public.users u
        where u.role::text = 'general_user'
          -- Out since this round began: they hear "Fire out", and not this after it.
          and exists (
              select 1 from public.areas f where f.id = $1 and {active_area_sql("f")}
          )
          and u.location is not null
          -- Practice fires ask practice accounts only, real ones real (v1.12.54).
          and {same_kind_as_area_sql(1)}
          and u.location_updated_at > now() - make_interval(mins => $4::int)
          and extensions.ST_DWithin(
                u.location, extensions.ST_GeographyFromText($2), $3::double precision)
          and exists (
              select 1 from public.device_tokens dt
              where dt.user_id = u.id and dt.is_active
          )
          and u.id not in (
              select r.reporter_id from public.area_reports ar
              join public.reports r on r.id = ar.report_id
              where ar.area_id = $1 and r.reporter_id is not null
          )
          and not exists (
              select 1 from public.neighborhood_notifications nn
              where nn.area_id = $1 and nn.user_id = u.id
                and (nn.response is not null
                     or nn.alerts_sent >= {_MAX_ALERTS}
                     or (nn.last_sent_at is not null
                         and nn.last_sent_at > now() - interval '60 seconds'))
          )
        """,
        area_id,
        point,
        NEIGHBORHOOD_RADIUS_M,
        max_age,
    )
    if not users:
        return 0
    user_ids = [u["user_id"] for u in users]

    # The first alert and the reminders after it (one a minute, up to ten,
    # until they answer) play "01 NEARBY INCIDENT" (v1.12.33), and each replaces
    # the last in the shade. Each in the language the citizen reads the app in.
    languages: dict[UUID, Language] = {
        u["user_id"]: language_of(u.get("language")) for u in users
    }
    for language, ids in by_language(languages).items():
        alert = NEIGHBOUR_ALERT[language]
        await _push(db, push, area_id, ids, "neighborhood_alert", "citizen", alert)

    await db.execute(
        f"""
        insert into public.neighborhood_notifications (area_id, user_id, alerts_sent, last_sent_at)
        select $1, uid, 1, now() from unnest($2::uuid[]) as uid
        on conflict (area_id, user_id) do update
           set alerts_sent = least(
                   public.neighborhood_notifications.alerts_sent + 1, {_MAX_ALERTS}),
               last_sent_at = now()
        """,
        area_id,
        user_ids,
    )
    for language, ids in by_language(languages).items():
        title, body = NEIGHBOUR_ALERT[language]
        await record_inbox(db, ids, "fire_alert", title, body, {"area_id": str(area_id)})
    log.info("neighborhood_alerts_sent", area_id=str(area_id), users=len(user_ids))
    return len(user_ids)


async def notify_neighbors_fire_out(
    db: Database, area_id: UUID, push: PushService | None = None
) -> int:
    """Tell whoever was alerted to this fire that it is out; return how many."""
    users = await db.fetch(_ALERTED_SQL, area_id)
    if not users:
        return 0
    designation = await db.fetchval("select designation from public.areas where id = $1", area_id)
    push = push or PushService()
    languages = {u["user_id"]: language_of(u["language"]) for u in users}
    for language, ids in by_language(languages).items():
        title, body = nearby_fire_out(language, designation)
        await record_inbox(db, ids, "nearby_fire_out", title, body, {"area_id": str(area_id)})
        await _push(db, push, area_id, ids, "nearby_fire_out", "fire_out", (title, body))
    log.info("neighborhood_fire_out_sent", area_id=str(area_id), users=len(users))
    return len(users)


async def _push(
    db: Database,
    push: PushService,
    area_id: UUID,
    user_ids: list[UUID],
    type_: str,
    sound: SoundCategory,
    text: tuple[str, str],
) -> None:
    """Push news of a fire nearby to these users' phones; retire dead tokens."""
    title, body = text
    rows = await db.fetch(
        "select fcm_token, app_version from public.device_tokens "
        "where user_id = any($1::uuid[]) and is_active",
        user_ids,
    )
    for start in range(0, len(rows), _BATCH):
        batch = rows[start : start + _BATCH]
        result = await push.send_to_tokens(
            tokens=[row["fcm_token"] for row in batch],
            title=title,
            body=body,
            data={"type": type_, "area_id": str(area_id)},
            sound=sound,
            # One per fire in the shade: "Fire out" takes the place of the alert.
            tag=f"nearby-{area_id}",
            versions=token_versions(batch),
        )
        if result.invalid_tokens:
            await db.execute(
                "update public.device_tokens set is_active = false "
                "where fcm_token = any($1::text[])",
                result.invalid_tokens,
            )


async def neighborhood_tick() -> None:
    """Scheduled 60 s job: alert neighbors for every active area."""
    if not database.is_connected:
        return
    push = PushService()
    areas = await database.fetch(
        f"""
        select id, centroid_lat, centroid_lng
        from public.areas
        where {active_area_sql()}
        """
    )
    for area in areas:
        try:
            await notify_area_neighbors(
                database,
                push,
                area["id"],
                float(area["centroid_lat"]),
                float(area["centroid_lng"]),
            )
        except Exception:
            log.error("neighborhood_tick_failed", area_id=str(area["id"]), exc_info=True)


def start_neighborhood_scheduler() -> None:
    """Start the 60 s neighborhood-notification scheduler (idempotent)."""
    global _scheduler
    if _scheduler is not None:
        return
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        neighborhood_tick,
        trigger="interval",
        seconds=60,
        id="neighborhood_notifications",
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    log.info("neighborhood_scheduler_started")


def shutdown_neighborhood_scheduler() -> None:
    """Stop the scheduler (idempotent)."""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        log.info("neighborhood_scheduler_stopped")