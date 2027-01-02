"""Area clustering service (Section 3.4).

Assigns each new report to an area:
  1. a live one within 50 m that is still going on (v1.12.74)     -> match,
  2. else a same-location area (within 50 m) updated < 1 hour ago -> new version
     (Area 1.2, 1.3 ...),
  3. else a brand-new area.
All of it inside the caller's transaction, one report at a time
(app/services/report_intake.py). On every change it recomputes the centroid
(arithmetic mean) and the confidence score 0.4*N + 0.3*S + 0.3*V. Spatial proximity
uses PostGIS (schema-qualified so it works through the transaction pooler regardless
of search_path); centroid/spread use Python.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from uuid import UUID

import asyncpg

from app.core.logging import get_logger
from app.services.geo import haversine_m
from app.services.incident import active_area_sql, versionable_area_sql
from app.services.place_names import Place, place_line, place_name, with_number
from app.services.practice import same_world_sql

log = get_logger(__name__)

# 12 November 2026: "50m actual incident, 100m corroboration". An Area is the
# reports within 50 m of its centre (it was 300 m; PRD v14 §4.3 said 100 m);
# the neighbours asked to corroborate are those within 100 m
# (app/workers/neighborhood.py).
CLUSTER_RADIUS_M = 50
_CLUSTER_RADIUS_M = CLUSTER_RADIUS_M
_VERSION_WINDOW = "1 hour"

# Which live fire a report belongs to (v1.12.74). It was any that had changed in
# the last 5 minutes, so with a sixth quiet minute the next report made a second
# fire of one the crews were still fighting, and rang every station again. Now
# one that nobody has acknowledged yet and that changed within the hour, or one
# somebody works on: it changed within 3 hours, or a crew there was heard from.
# A fire that was only forgotten open takes in no new one: it would go unheard.
_UNANSWERED_WINDOW = "60 minutes"
_WORKED_ON_WINDOW = "3 hours"
_CREW_WINDOW = "30 minutes"
# Still unacknowledged after this long without news: the stations ring again.
_QUIET = "5 minutes"


@dataclass(frozen=True)
class Grouped:
    """The fire a report went to."""

    area_id: UUID
    # The report made it.
    new: bool = False
    # It was there, but nobody had acknowledged it and it had gone quiet.
    unanswered: bool = False


def _designation(base_number: int, version: int) -> str:
    """The Area's number: 'Area 1' (v1) or 'Area 1.2' (v2). Since v1.12.42 it
    is only its code (areas.area_code, the PDF report's reference); what every
    screen and alert calls the fire is its street (app/services/place_names.py)."""
    return f"Area {base_number}" if version <= 1 else f"Area {base_number}.{version}"


async def cluster_report(
    db: asyncpg.Connection,
    *,
    report_id: UUID,
    lat: float,
    lng: float,
    place: Place,
    practice: bool = False,
) -> Grouped:
    """Cluster a report into an area (match / version / new).

    ``place`` is what is around the report (place_names.look_up), for the name of
    a new fire. ``practice``: the reporter's account is a practice one
    (v1.12.54), so the report joins or makes only a practice fire; a real report,
    only a real one.
    """
    point = f"SRID=4326;POINT({lng} {lat})"
    world = same_world_sql(practice, "a")

    # 1) A live fire within 50 m that is still going on. Its row is held until
    # the report is saved: a reject or a merge at this moment comes before it,
    # and the report makes a new fire, or after it, and sees the report.
    match = await db.fetchrow(
        f"""
        select a.id,
               a.status = 'reported' and a.updated_at < now() - interval '{_QUIET}'
                   as unanswered
          from public.areas a
         where {active_area_sql("a")}
           and {world}
           and extensions.ST_DWithin(
                 a.centroid, extensions.ST_GeographyFromText($1), {_CLUSTER_RADIUS_M})
           and case when a.status = 'reported'
                    then a.updated_at > now() - interval '{_UNANSWERED_WINDOW}'
                    else a.updated_at > now() - interval '{_WORKED_ON_WINDOW}'
                      or exists (select 1 from public.responder_locations l
                                  where l.area_id = a.id
                                    and l.created_at > now() - interval '{_CREW_WINDOW}')
               end
         order by extensions.ST_Distance(a.centroid, extensions.ST_GeographyFromText($1))
         limit 1
           for update of a
        """,
        point,
    )
    if match is not None:
        area_id: UUID = match["id"]
        await _attach_and_recompute(db, area_id, report_id)
        log.info("report_clustered", area_id=str(area_id), mode="match")
        return Grouped(area_id, unanswered=bool(match["unanswered"]))

    # 2) Same-location area updated within the last hour -> a new version.
    version_src = await db.fetchrow(
        f"""
        select a.id, a.base_number from public.areas a
        where {versionable_area_sql("a")}
          and {world}
          and extensions.ST_DWithin(
                a.centroid, extensions.ST_GeographyFromText($1), {_CLUSTER_RADIUS_M})
          and a.base_number is not null
          and a.updated_at > now() - interval '{_VERSION_WINDOW}'
        order by a.updated_at desc
        limit 1
        """,
        point,
    )
    if version_src is not None:
        base = int(version_src["base_number"])
        next_version = int(
            await db.fetchval(
                "select coalesce(max(version), 0) + 1 from public.areas where base_number = $1",
                base,
            )
        )
        area_id = await _create_area(
            db, lat, lng, base, next_version, version_src["id"], place=place, practice=practice
        )
        await _attach_and_recompute(db, area_id, report_id)
        log.info(
            "report_clustered", area_id=str(area_id), mode="version",
            designation=_designation(base, next_version),
        )
        return Grouped(area_id, new=True)

    # 3) Brand-new area.
    base = int(await db.fetchval("select nextval('public.areas_base_number_seq')"))
    area_id = await _create_area(
        db, lat, lng, base, 1, None, place=place, practice=practice
    )
    await _attach_and_recompute(db, area_id, report_id)
    log.info(
        "report_clustered", area_id=str(area_id), mode="new",
        designation=_designation(base, 1),
    )
    return Grouped(area_id, new=True)


async def _numbered(db: asyncpg.Connection, place: Place) -> Place:
    """The place with its number, or without one if that cannot be read: a
    savepoint, because a name is no reason to lose the fire."""
    try:
        async with db.transaction():
            return await with_number(db, place)
    except Exception:
        log.warning("place_number_failed", exc_info=True)
        return place


async def _create_area(
    db: asyncpg.Connection,
    lat: float,
    lng: float,
    base_number: int,
    version: int,
    parent_area_id: UUID | None,
    *,
    place: Place,
    practice: bool = False,
) -> UUID:
    """Insert a new pending area centered on the report's coordinates, named
    after the streets there (v1.12.42) and its barangay (v1.12.45), keeping
    its number as its code."""
    place = await _numbered(db, place)
    name = place_name(place, lat, lng)
    code = _designation(base_number, version)
    # Of the kind of its reporter in the same row (v1.12.74): a practice fire was
    # a real one until a second statement marked it.
    barangay = place.barangay
    new_id: UUID = await db.fetchval(
        """
        insert into public.areas
            (designation, area_code, place_street, place_cross, place_number,
             base_number, version, parent_area_id,
             centroid_lat, centroid_lng, status, reported_at,
             place_line, barangay_pcode, is_practice)
        values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, 'reported', now(), $11, $12, $13)
        returning id
        """,
        name,
        code,
        place.street,
        place.cross,
        place.number,
        base_number,
        version,
        parent_area_id,
        lat,
        lng,
        place_line(place, lat, lng) if barangay is not None else None,
        barangay.pcode if barangay is not None else None,
        practice,
    )
    log.info("area_named", area_id=str(new_id), designation=name, area_code=code)
    return new_id


async def _attach_and_recompute(
    db: asyncpg.Connection, area_id: UUID, report_id: UUID
) -> None:
    """Add the report to the area, then recompute centroid + confidence."""
    await db.execute(
        "insert into public.area_reports (area_id, report_id) values ($1, $2) "
        "on conflict do nothing",
        area_id,
        report_id,
    )
    await recompute_area(db, area_id)


async def recompute_area(db: asyncpg.Connection, area_id: UUID) -> None:
    """Recompute centroid + confidence (0.4*N + 0.3*S + 0.3*V) and detect overlaps,
    in the caller's transaction."""
    rows = await db.fetch(
        """
        select r.device_lat as lat, r.device_lng as lng, r.user_verified_percent as vp
        from public.area_reports ar
        join public.reports r on r.id = ar.report_id
        where ar.area_id = $1
        """,
        area_id,
    )
    n = len(rows)
    if n == 0:
        return
    lats = [float(r["lat"]) for r in rows]
    lngs = [float(r["lng"]) for r in rows]
    c_lat = sum(lats) / n
    c_lng = sum(lngs) / n
    distances = [haversine_m(c_lat, c_lng, la, lo) for la, lo in zip(lats, lngs, strict=True)]
    sigma = statistics.pstdev(distances) if n > 1 else 0.0

    n_score = min(n / 10.0, 1.0)
    s_score = max(0.0, 1.0 - sigma / float(_CLUSTER_RADIUS_M))
    v_score = (sum(float(r["vp"]) for r in rows) / n) / 100.0
    confidence = 0.4 * n_score + 0.3 * s_score + 0.3 * v_score

    await db.execute(
        """
        update public.areas
           set centroid_lat = $2, centroid_lng = $3, report_count = $4,
               n_score = $5, s_score = $6, v_score = $7, confidence_score = $8
         where id = $1
        """,
        area_id,
        c_lat,
        c_lng,
        n,
        round(n_score, 4),
        round(s_score, 4),
        round(v_score, 4),
        round(confidence, 4),
    )
    try:
        async with db.transaction():  # a savepoint: the report stands without it
            await _detect_overlaps(db, area_id)
    except Exception:
        log.error("overlaps_not_detected", area_id=str(area_id), exc_info=True)


# Two distinct Areas this close may be one fire split in two: twice the
# cluster radius, as it was (600 m for 300 m).
_OVERLAP_RADIUS_M = 2 * CLUSTER_RADIUS_M
_OVERLAP_WINDOW = "120 seconds"


async def _detect_overlaps(db: asyncpg.Connection, area_id: UUID) -> None:
    """Record pending overlaps with other active areas whose centroids are <100 m apart.

    Areas sharing a base number are versions of the same location (Area 7, 7.2, 7.3 ...),
    so they sit metres apart by construction. Flagging those asks the dispatcher to merge
    an area with its own history — noise, not signal. Section 3.4 targets two *distinct*
    incidents that were accidentally split, so the same version chain is excluded.
    """
    others = await db.fetch(
        f"""
        select b.id as other_id, extensions.ST_Distance(a.centroid, b.centroid) as dist
        from public.areas a
        join public.areas b on b.id <> a.id
        where a.id = $1
          and {active_area_sql("a")}
          and {active_area_sql("b")}
          and b.is_practice = a.is_practice
          and (a.base_number is null or b.base_number is null
               or a.base_number <> b.base_number)
          and extensions.ST_DWithin(a.centroid, b.centroid, {_OVERLAP_RADIUS_M})
        """,
        area_id,
    )
    for row in others:
        other_id: UUID = row["other_id"]
        distance = float(row["dist"])
        a_id, b_id = (area_id, other_id) if area_id < other_id else (other_id, area_id)
        await db.execute(
            f"""
            insert into public.area_overlaps (area_a_id, area_b_id, distance_m, expires_at)
            values ($1, $2, $3, now() + interval '{_OVERLAP_WINDOW}')
            on conflict (area_a_id, area_b_id) do nothing
            """,
            a_id,
            b_id,
            distance,
        )