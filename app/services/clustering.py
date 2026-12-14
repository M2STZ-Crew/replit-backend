"""Area clustering service (Section 3.4).

Assigns each new report to an area:
  1. an active cluster within 50 m whose activity is < 5 min old  -> match,
  2. else a same-location area (within 50 m) updated < 1 hour ago -> new version
     (Area 1.2, 1.3 ...),
  3. else a brand-new area.
On every change it recomputes the centroid (arithmetic mean) and the confidence
score 0.4*N + 0.3*S + 0.3*V. Spatial proximity uses PostGIS (schema-qualified so it
works through the transaction pooler regardless of search_path); centroid/spread
use Python.
"""

from __future__ import annotations

import statistics
from uuid import UUID

import asyncpg

from app.core.logging import get_logger
from app.db.session import Database
from app.services.geo import haversine_m
from app.services.incident import active_area_sql, versionable_area_sql
from app.services.place_names import find_place, place_line, place_name
from app.services.practice import same_world_sql

log = get_logger(__name__)

# 12 November 2026: "50m actual incident, 100m corroboration". An Area is the
# reports within 50 m of its centre (it was 300 m; PRD v14 §4.3 said 100 m);
# the neighbours asked to corroborate are those within 100 m
# (app/workers/neighborhood.py).
CLUSTER_RADIUS_M = 50
_CLUSTER_RADIUS_M = CLUSTER_RADIUS_M
_RECENT_WINDOW = "5 minutes"
_VERSION_WINDOW = "1 hour"


def _designation(base_number: int, version: int) -> str:
    """The Area's number: 'Area 1' (v1) or 'Area 1.2' (v2). Since v1.12.42 it
    is only its code (areas.area_code, the PDF report's reference); what every
    screen and alert calls the fire is its street (app/services/place_names.py)."""
    return f"Area {base_number}" if version <= 1 else f"Area {base_number}.{version}"


async def cluster_report(
    db: Database, *, report_id: UUID, lat: float, lng: float, practice: bool = False
) -> UUID:
    """Cluster a report into an area (match / version / new); return the area id.

    ``practice``: the reporter's account is a practice one (v1.12.54), so the
    report joins or makes only a practice fire; a real report, only a real one.
    """
    point = f"SRID=4326;POINT({lng} {lat})"
    world = same_world_sql(practice, "")

    # 1) Active cluster within 50 m, active in the last 5 minutes.
    match = await db.fetchrow(
        f"""
        select id from public.areas
        where {active_area_sql()}
          and {world}
          and extensions.ST_DWithin(
                centroid, extensions.ST_GeographyFromText($1), {_CLUSTER_RADIUS_M})
          and updated_at > now() - interval '{_RECENT_WINDOW}'
        order by extensions.ST_Distance(centroid, extensions.ST_GeographyFromText($1))
        limit 1
        """,
        point,
    )
    if match is not None:
        area_id: UUID = match["id"]
        await _attach_and_recompute(db, area_id, report_id)
        log.info("report_clustered", area_id=str(area_id), mode="match")
        return area_id

    # 2) Same-location area updated within the last hour -> a new version.
    version_src = await db.fetchrow(
        f"""
        select id, base_number from public.areas
        where {versionable_area_sql()}
          and {world}
          and extensions.ST_DWithin(
                centroid, extensions.ST_GeographyFromText($1), {_CLUSTER_RADIUS_M})
          and base_number is not null
          and updated_at > now() - interval '{_VERSION_WINDOW}'
        order by updated_at desc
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
            db, lat, lng, base, next_version, version_src["id"], practice=practice
        )
        await _attach_and_recompute(db, area_id, report_id)
        log.info(
            "report_clustered", area_id=str(area_id), mode="version",
            designation=_designation(base, next_version),
        )
        return area_id

    # 3) Brand-new area.
    base = int(await db.fetchval("select nextval('public.areas_base_number_seq')"))
    area_id = await _create_area(db, lat, lng, base, 1, None, practice=practice)
    await _attach_and_recompute(db, area_id, report_id)
    log.info("report_clustered", area_id=str(
        area_id), mode="new", 
        designation=_designation(base, 1))
    return area_id


async def _create_area(
    db: Database,
    lat: float,
    lng: float,
    base_number: int,
    version: int,
    parent_area_id: UUID | None,
    *,
    practice: bool = False,
) -> UUID:
    """Insert a new pending area centered on the report's coordinates, named
    after the streets there (v1.12.42) and its barangay (v1.12.45), keeping
    its number as its code."""
    place = await find_place(db, lat, lng)
    name = place_name(place, lat, lng)
    code = _designation(base_number, version)
    # A barangay found means migration 20261120150000 is in: the full place
    # and the barangay go with the name.
    barangay = place.barangay
    extra_cols = ", place_line, barangay_pcode" if barangay is not None else ""
    extra_vals = ", $11, $12" if barangay is not None else ""
    extra = [place_line(place, lat, lng), barangay.pcode] if barangay is not None else []
    try:
        new_id: UUID = await db.fetchval(
            f"""
            insert into public.areas
                (designation, area_code, place_street, place_cross, place_number,
                 base_number, version, parent_area_id,
                 centroid_lat, centroid_lng, status, reported_at{extra_cols})
            values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, 'reported', now(){extra_vals})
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
            *extra,
        )
    except asyncpg.exceptions.UndefinedColumnError:
        # Migration 20261119120000_street_names.sql is not applied yet: the
        # fire is called by its number, as before v1.12.42, rather than not
        # reported. Named fires start once it is.
        log.warning("area_names_wait_for_migration", area_code=code)
        name = code
        new_id = await db.fetchval(
            """
            insert into public.areas
                (designation, base_number, version, parent_area_id,
                 centroid_lat, centroid_lng, status, reported_at)
            values ($1, $2, $3, $4, $5, $6, 'reported', now())
            returning id
            """,
            code,
            base_number,
            version,
            parent_area_id,
            lat,
            lng,
        )
    if practice:
        # Only a practice fire writes the column: a real one keeps its default,
        # as before migration 20261214090000.
        await db.execute(
            "update public.areas set is_practice = true where id = $1", new_id
        )
    log.info("area_named", area_id=str(new_id), designation=name, area_code=code)
    return new_id


async def _attach_and_recompute(db: Database, area_id: UUID, report_id: UUID) -> None:
    """Add the report to the area, then recompute centroid + confidence."""
    await db.execute(
        "insert into public.area_reports (area_id, report_id) values ($1, $2) "
        "on conflict do nothing",
        area_id,
        report_id,
    )
    await recompute_area(db, area_id)


async def recompute_area(db: Database, area_id: UUID) -> None:
    """Recompute centroid + confidence (0.4*N + 0.3*S + 0.3*V) and detect overlaps."""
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
    await _detect_overlaps(db, area_id)


# Two distinct Areas this close may be one fire split in two: twice the
# cluster radius, as it was (600 m for 300 m).
_OVERLAP_RADIUS_M = 2 * CLUSTER_RADIUS_M
_OVERLAP_WINDOW = "120 seconds"


async def _detect_overlaps(db: Database, area_id: UUID) -> None:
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