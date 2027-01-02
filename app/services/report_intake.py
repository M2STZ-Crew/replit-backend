"""A report comes in and becomes a fire (v1.12.74).

What has to hold, whatever stumbles on the way:

- a report and its fire are saved together, or not at all. They were two steps,
  and a report that stopped between them had no fire: nobody was alerted, and
  the phone took it for delivered;
- reports are grouped one at a time. Two of the same fire in the same second each
  made one, and every station rang twice;
- the photo follows beside the alarm and never stands in front of it. Without
  room for the picture there was no fire report at all.

app/api/routes/reports.py reads the request and answers it; who is rung is
app/services/incident_notify.py's.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg
from asyncpg import Record

from app.core.exceptions import ConflictError
from app.core.logging import get_logger
from app.db.session import Database
from app.integrations.supabase_storage import SupabaseStorageClient
from app.services.clustering import cluster_report
from app.services.incident import active_area_sql
from app.services.place_names import look_up

log = get_logger(__name__)

# How long a report can hold its reporter to one report at a time. The app lets
# go of a report it is following after the same 12 h (ActiveReport.staleAfter),
# so an area nobody ever picked up cannot stop someone reporting a new fire.
IN_PROGRESS_HOURS = 12

# One report at a time. The lock in this server keeps those that wait from
# holding a database line each; the one in the database is for the seconds of a
# release in which two servers run.
_one_at_a_time = asyncio.Lock()
_DATABASE_LOCK = 7291

# A line to the database that was lost, or two transactions in each other's way:
# worth a second try. Anything else would only fail again.
_TRY_AGAIN = (
    asyncpg.PostgresConnectionError,
    asyncpg.TransactionRollbackError,
    asyncpg.InterfaceError,
    OSError,  # TimeoutError too
)


@dataclass(frozen=True)
class NewReport:
    """A report as it is stored."""

    id: UUID
    reporter_id: UUID
    practice: bool
    lat: float
    lng: float
    accuracy_m: float | None
    exif: tuple[float, float] | None
    gps_discrepancy_m: float | None
    gps_discrepancy_flag: bool
    compass_bearing: float | None
    photo_path: str
    photo_size: int
    video_path: str | None
    video_size: int | None
    agencies: list[str]
    verified_percent: int
    notes: str | None
    # Seconds it waited on the phone for a signal, if it did.
    waited_s: float | None = None
    # Put on the map by hand, not by the phone.
    place_by_hand: bool = False
    # Made up by an app on the phone.
    place_mocked: bool = False


@dataclass(frozen=True)
class SavedReport:
    """A stored report and the fire it belongs to."""

    created_at: datetime
    area_id: UUID
    designation: str
    # The centre of the fire, which is not the reporter's place when it joined one.
    lat: float
    lng: float
    # It made the fire.
    new_fire: bool
    # The fire was there, but nobody had acknowledged it and it had gone quiet.
    unanswered: bool = False
    # A station has acknowledged it, or somebody is there.
    answered: bool = False


async def report_in_progress(db: Any, user_id: UUID) -> Record | None:
    """The person's newest report whose incident is still live, if any."""
    return await db.fetchrow(
        f"""
        select r.id as report_id, a.id as area_id, a.designation
        from public.reports r
        join public.area_reports ar on ar.report_id = r.id
        join public.areas a on a.id = ar.area_id
        where r.reporter_id = $1
          and r.created_at > now() - make_interval(hours => $2)
          and {active_area_sql("a")}
        order by r.created_at desc
        limit 1
        """,
        user_id,
        IN_PROGRESS_HOURS,
    )


async def refuse_a_second(db: Any, user_id: UUID) -> None:
    """409 while the person's last report is still a live incident: a second is
    almost always the same fire sent again, and would open a second area for
    responders to sort out. It says which one, for the app to follow."""
    pending = await report_in_progress(db, user_id)
    if pending is not None:
        raise ConflictError(
            "You already have a report in progress. Follow it in the app until "
            "the fire is out. For a different emergency, call a hotline.",
            error_code="report_in_progress",
            details={
                "report_id": str(pending["report_id"]),
                "area_id": str(pending["area_id"]),
                "area_designation": pending["designation"],
            },
        )


_FIRE_OF_SQL = """
select r.created_at, a.id as area_id, a.designation, a.centroid_lat, a.centroid_lng,
       a.status <> 'reported' as answered
  from public.reports r
  join public.area_reports ar on ar.report_id = r.id
  join public.areas a on a.id = ar.area_id
 where r.id = $1
 limit 1
"""

_INSERT_SQL = """
insert into public.reports (
    id, reporter_id, device_lat, device_lng, device_gps_accuracy_m,
    exif_lat, exif_lng, has_exif, gps_discrepancy_m, gps_discrepancy_flag,
    compass_bearing, photo_url, photo_size_bytes, video_url, video_size_bytes,
    selected_agencies, user_verified_percent, notes, written_at, place_by_hand, place_mocked
) values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15,
          $16::public.agency_type[], $17, $18,
          now() - make_interval(secs => $19::float8), $20, $21)
"""


async def save_report(db: Database, report: NewReport) -> SavedReport:
    """Store a report with its fire. A line to the database that breaks is tried
    once more with the same id: had it gone through after all, that finds it."""
    # What is around it, for the name of a new fire: read before the lock, so
    # that nobody waits for it.
    place = await look_up(db, report.lat, report.lng)

    async def save() -> SavedReport:
        async with _one_at_a_time, db.acquire() as conn, conn.transaction():
            await conn.execute("select pg_advisory_xact_lock($1)", _DATABASE_LOCK)
            # Found already: the first try did go through, and rang nobody yet.
            new_fire, unanswered = True, False
            fire = await conn.fetchrow(_FIRE_OF_SQL, report.id)
            if fire is None:
                # Again, now that nobody else is being saved: one person's phone
                # sent twice at the same moment made two fires.
                await refuse_a_second(conn, report.reporter_id)
                exif = report.exif
                await conn.execute(
                    _INSERT_SQL,
                    report.id,
                    report.reporter_id,
                    report.lat,
                    report.lng,
                    report.accuracy_m,
                    exif[0] if exif is not None else None,
                    exif[1] if exif is not None else None,
                    exif is not None,
                    report.gps_discrepancy_m,
                    report.gps_discrepancy_flag,
                    report.compass_bearing,
                    report.photo_path,
                    report.photo_size,
                    report.video_path,
                    report.video_size,
                    report.agencies,
                    report.verified_percent,
                    report.notes,
                    report.waited_s,
                    report.place_by_hand,
                    report.place_mocked,
                )
                grouped = await cluster_report(
                    conn,
                    report_id=report.id,
                    lat=report.lat,
                    lng=report.lng,
                    place=place,
                    practice=report.practice,
                )
                new_fire, unanswered = grouped.new, grouped.unanswered
                fire = await conn.fetchrow(_FIRE_OF_SQL, report.id)
                assert fire is not None
            return SavedReport(
                created_at=fire["created_at"],
                area_id=fire["area_id"],
                designation=fire["designation"],
                lat=float(fire["centroid_lat"]),
                lng=float(fire["centroid_lng"]),
                new_fire=new_fire,
                unanswered=unanswered,
                answered=bool(fire["answered"]),
            )

    try:
        return await save()
    except _TRY_AGAIN as exc:
        log.warning(
            "report_saved_again", report_id=str(report.id), error=type(exc).__name__
        )
        return await save()


# --------------------------------------------------------------------------- #
# The photo and the video
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Media:
    """A file of a report, on its way to the storage."""

    column: str  # of public.reports
    bucket: str
    path: str
    content: bytes
    content_type: str


# Seconds before a file that the storage refused is sent again.
_WAITS = (0.0, 5.0, 25.0)
# What the files that wait for that may take of this server's 512 MB. Past it, one
# that is refused is given up at once: the alarms need the memory.
_MOST_WAITING = 60_000_000
_waiting = 0


async def store_media(
    db: Database,
    storage: SupabaseStorageClient,
    report_id: UUID,
    files: list[Media],
    *,
    waits: tuple[float, ...] = _WAITS,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> None:
    """Store a report's photo and video, trying again if the storage refuses. A
    file that cannot be stored is taken off the report, which then says that it
    has none."""
    for file in files:
        if not await _stored(storage, report_id, file, waits, sleep):
            log.error("report_media_lost", report_id=str(report_id), bucket=file.bucket)
            await _without(db, report_id, file.column)


async def _stored(
    storage: SupabaseStorageClient,
    report_id: UUID,
    file: Media,
    waits: tuple[float, ...],
    sleep: Callable[[float], Awaitable[Any]],
) -> bool:
    global _waiting
    size, held = len(file.content), False
    try:
        for attempt, wait in enumerate(waits, start=1):
            if wait:
                if not held:
                    if _waiting + size > _MOST_WAITING:
                        return False
                    _waiting, held = _waiting + size, True
                await sleep(wait)
            try:
                await storage.upload(
                    bucket=file.bucket,
                    path=file.path,
                    content=file.content,
                    content_type=file.content_type,
                )
                return True
            except Exception as exc:
                log.warning(
                    "report_media_not_stored",
                    report_id=str(report_id),
                    bucket=file.bucket,
                    attempt=attempt,
                    error=str(exc),
                )
        return False
    finally:
        if held:
            _waiting -= size


async def _without(db: Database, report_id: UUID, column: str) -> None:
    """The report no longer names a file that is not there. photo_url can't be
    null; empty, it is no photo to every reader (incident_records)."""
    nothing = "''" if column == "photo_url" else "null"
    size = column.replace("_url", "_size_bytes")
    try:
        await db.execute(
            f"update public.reports set {column} = {nothing}, {size} = null where id = $1",
            report_id,
        )
    except Exception:
        log.error("report_media_still_named", report_id=str(report_id), exc_info=True)
