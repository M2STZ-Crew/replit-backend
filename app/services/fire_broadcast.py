"""Every citizen hears of a verified fire (v1.12.38).

18 Nov 2026: "even outside of 100m everyone get notified (but in the 100m can
only corroborate)", and "Everyone, once verified". Once staff verify a fire
(reported -> verified), every citizen with RepLiT on a phone gets one alert,
in the language they read the app in, that opens the fire's details. Waiting
for the verification keeps a false report from alarming the whole city.

Left out: the citizens within 100 m with a fresh location, who are asked "Do
you see it too?" instead and are the only ones who can corroborate
(app/workers/neighborhood.py); the fire's own reporters, who hear of it
already; and accounts frozen for deletion. It is news once per fire
(app/services/citizen_news.py).

v1.12.42 (18 Nov 2026: "create a placeholder for voice for far incidents
(outside 100m). and remain the sound of near incident"): this alert has a
voice of its own, in English or Tagalog (res/raw/sound_far_en and
sound_far_tl, on app v1.12.53's channels), and says the fire's street. A phone
on an older app vibrates: it played the nearby alert's recording (v1.12.65).
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any
from uuid import UUID

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import Database
from app.integrations.fcm import PushService, far_voice
from app.services.citizen_copy import fire_verified
from app.services.citizen_news import FIRE_VERIFIED, News, tell_everyone
from app.services.practice import same_kind_as_area_sql

log = get_logger(__name__)

# The neighbourhood alert's radius (app/workers/neighborhood.py).
CORROBORATION_RADIUS_M = 100

# Sent after the verify answers, so the coordinator does not wait on it; kept
# here so the task is not collected mid-way.
_running: set[asyncio.Task[Any]] = set()


def spawn(job: Coroutine[Any, Any, Any]) -> None:
    """Run [job] after the request, logging rather than raising."""

    async def guarded() -> None:
        try:
            await job
        except Exception:
            log.error("fire_broadcast_failed", exc_info=True)

    task = asyncio.create_task(guarded())
    _running.add(task)
    task.add_done_callback(_running.discard)


async def notify_residents_of_verified_fire(
    db: Database, area_id: UUID, push: PushService | None = None
) -> int:
    """Alert every citizen but the reporters and corroborators of fire [area_id];
    return how many phones."""
    area = await db.fetchrow(
        "select designation, centroid_lat, centroid_lng, created_at "
        "from public.areas where id = $1",
        area_id,
    )
    if area is None or area["centroid_lat"] is None or area["centroid_lng"] is None:
        return 0
    lat, lng = float(area["centroid_lat"]), float(area["centroid_lng"])
    not_theirs = await db.fetch(
        f"""
        select r.reporter_id as id
          from public.area_reports ar
          join public.reports r on r.id = ar.report_id
         where ar.area_id = $1 and r.reporter_id is not null
        union
        -- Within 100 m with a fresh location: asked to corroborate instead.
        select u.id
          from public.users u
         where u.role::text = 'general_user'
           and {same_kind_as_area_sql(1)}
           and u.location_updated_at > now() - make_interval(mins => $4::int)
           and extensions.ST_DWithin(
               u.location, extensions.ST_GeographyFromText($2), $3::double precision)
        """,
        area_id,
        f"SRID=4326;POINT({lng} {lat})",
        CORROBORATION_RADIUS_M,
        get_settings().neighborhood_location_max_age_minutes,
    )
    # The fire's name, "Near F. Victor Street" (v1.12.42); it was its Area
    # number, so the alert said "a fire on Area 3".
    designation = area["designation"]
    reported = area["created_at"]
    return await tell_everyone(
        db,
        News(
            type=FIRE_VERIFIED,
            area_id=area_id,
            copy=lambda language: fire_verified(language, designation),
            data={
                "type": FIRE_VERIFIED,
                "area_id": str(area_id),
                "designation": designation or "",
                "lat": str(lat),
                "lng": str(lng),
                "reported_at": reported.isoformat() if reported is not None else "",
            },
            tag=f"fire-{area_id}",
            voice=far_voice,
        ),
        but=[row["id"] for row in not_theirs],
        push=push,
    )
