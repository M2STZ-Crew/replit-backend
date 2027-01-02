"""Incident reporting API (Phase 6).

POST /reports/submit: multipart SOS submission — photo (<=5MB JPEG/PNG) + optional
video (<=1.5MB MP4), device GPS, compass bearing (metadata only), multi-agency
selection. Extracts EXIF GPS and cross-references it against the device GPS at a
100 m threshold (Section 3.1).

v1.12.74: the report and its fire are saved first and together
(app/services/report_intake.py), and the stations ring right after that. The photo
and whatever else belongs to a new report follow beside the alarm: nothing of it
can hold the alarm up, or keep the report from being taken.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Coroutine
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, File, Form, Request, UploadFile, status

from app.api.deps import CurrentUser, DatabaseDep, StorageClientDep
from app.api.routes.incidents import finish_incident_change
from app.core.config import get_settings
from app.core.exceptions import BadRequestError, ExternalServiceError
from app.core.logging import get_logger
from app.db.session import Database
from app.integrations.fcm import PushService
from app.realtime.events import broadcast_report_photo
from app.schemas.auth import AuthenticatedUser
from app.schemas.report import ReportResponse, ReportSubmitResponse
from app.services import report_strikes
from app.services.access import acting_agency
from app.services.acknowledge import (
    OWN_REPORT_ROLES,
    OwnReportAck,
    acknowledge_own_report,
)
from app.services.alarm_status import under_control_at_sql
from app.services.alert_reach import stations_reached
from app.services.exif import extract_gps, validate_image
from app.services.geo import haversine_m
from app.services.incident import (
    COORDINATING_AGENCIES,
    active_area_sql,
    status_for_citizen_app,
)
from app.services.incident_notify import (
    alert_agencies_asked_later,
    ring_again,
    ring_stations,
)
from app.services.map_feed import publish_area_change
from app.services.place_names import outside_metro_manila
from app.services.report_facts import BY_HAND, MOCKED, waited
from app.services.report_intake import (
    Media,
    NewReport,
    SavedReport,
    refuse_a_second,
    save_report,
    store_media,
)
from app.services.unanswered import tell_nobody_reached
from app.workers.neighborhood import notify_area_neighbors

log = get_logger(__name__)

router = APIRouter(prefix="/reports", tags=["reports"])

_VALID_AGENCIES = {"fire_volunteer", "bfp", "barangay", "medical", "police"}

# Every RepLiT report is a fire report. The app locks its "Fire" choice on, and
# the server holds to the same rule, so an older build, or a request made by
# hand, cannot file a report that leaves the Fire Volunteers out of it.
FIRE_AGENCY = "fire_volunteer"


def _parse_agencies(raw: str) -> list[str]:
    """Parse + validate a comma-separated agency list against agency_type values.

    The Fire Volunteers are always first: added when the list leaves them out,
    and never listed twice.
    """
    agencies = [a.strip() for a in raw.split(",") if a.strip()]
    invalid = [a for a in agencies if a not in _VALID_AGENCIES]
    if invalid:
        raise BadRequestError(f"Invalid agency selection: {', '.join(invalid)}.")
    return list(dict.fromkeys([FIRE_AGENCY, *agencies]))


async def _sign_or_none(
    storage: StorageClientDep, bucket: str, path: str | None
) -> str | None:
    """Sign a private object, returning None (not a 502) when it can't be signed.

    A deleted/missing object makes Supabase return 400 on sign; without this, one
    orphaned report would break the entire /reports/mine listing.
    """
    if not path:
        return None
    try:
        return await storage.create_signed_url(bucket=bucket, path=path)
    except ExternalServiceError:
        log.warning("report_media_unsigned", bucket=bucket, path=path)
        return None


# Coordinators and Responders report as staff: their reports count as fully
# verified whatever their own profile shows (PRD v14 §4.1, "Coordinator and
# Responder reports carry an implicit V = 1.0"; §4.6.3, 12 Nov 2026).
_STAFF_REPORTER_ROLES = frozenset({"admin", "sub_admin", "response_team"})


def _reporter_verified_percent(user: AuthenticatedUser) -> int:
    """The V a report carries: 100 from staff, else the reporter's own."""
    if user.role in _STAFF_REPORTER_ROLES:
        return 100
    return int(user.verified_percent or 0)


# --------------------------------------------------------------------------- #
# What a new report sets off
# --------------------------------------------------------------------------- #
# The answer waits this long for it. What takes longer goes on after the answer:
# whoever stands at a fire is not left looking at "Sending".
_ANSWER_AFTER_S = 8.0

# Kept here, so that none is collected on the way.
_running: set[asyncio.Task[Any]] = set()


def _beside(job: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
    task = asyncio.create_task(job)
    _running.add(task)
    task.add_done_callback(_running.discard)
    return task


async def finish_reports(within: float = 20.0) -> None:
    """The server stops: what new reports have set off is finished first."""
    if _running:
        await asyncio.wait(set(_running), timeout=within)


async def _ring(db: Database, saved: SavedReport, report: NewReport, *, crew: bool) -> int | None:
    """Alert whoever this report is news to. Returns how many phones and open
    consoles of the fire service its fire has reached; None: not known, or a
    station has answered it already.

    The report that makes a fire rings its stations, and so does one of a fire
    that nobody has answered and that had gone quiet. One that joins a known fire
    alerts only the agencies nobody asked for before (v1.12.71); to the others it
    is news on the dashboard, not another alarm. ``crew``: whoever reports it is
    of the fire service.
    """
    area_id, sender = saved.area_id, report.reporter_id
    if saved.new_fire:
        reached = await ring_stations(db, area_id, reported_by=sender, answered=crew)
    elif saved.unanswered:
        reached = await ring_again(db, area_id, skip=sender)
    else:
        try:
            await alert_agencies_asked_later(db, area_id, reported_by=sender)
        except Exception:
            log.error("agencies_asked_later_failed", area_id=str(area_id), exc_info=True)
        if saved.answered:
            return None
        reached = (await stations_reached(db, [area_id])).get(area_id)
    if reached == 0 and not crew:
        await tell_nobody_reached(db, report.id)
    return reached


async def _store_media(
    db: Database,
    storage: StorageClientDep,
    saved: SavedReport,
    report: NewReport,
    files: list[Media],
) -> None:
    """The photo and the video, and then the pages that already show the fire."""
    await store_media(db, storage, report.id, files)
    await broadcast_report_photo(saved.area_id)


async def _tell_the_rest(
    db: Database,
    saved: SavedReport,
    report: NewReport,
    own_ack: OwnReportAck | None,
    ring: asyncio.Task[int | None],
) -> None:
    """Everyone else, once the stations are told: the people within 100 m, the
    open maps and pages. Each step on its own, so none can keep the next from
    happening."""
    await asyncio.wait({ring})
    area_id = saved.area_id
    try:
        # Around the fire's centre, not this reporter's place (Section 3.5): for a
        # report that joins one the two differ, and every later round of the
        # 60-second worker goes by the centre.
        await notify_area_neighbors(db, PushService(), area_id, saved.lat, saved.lng)
    except Exception:
        log.error("immediate_neighbor_notify_failed", area_id=str(area_id), exc_info=True)
    try:
        # The reporter can be asked about the next fire near them.
        await db.execute(
            "update public.users set latitude = $2, longitude = $3, "
            "location_updated_at = now(), last_active_at = now() "
            "where id = $1",
            report.reporter_id,
            report.lat,
            report.lng,
        )
    except Exception:
        log.error("reporter_place_not_kept", report_id=str(report.id), exc_info=True)
    await publish_area_change(db, area_id)
    if own_ack is not None:
        # The same broadcast an Accept makes: dashboards move it to Verified and
        # every resident hears of a verified fire.
        try:
            await finish_incident_change(
                db,
                area_id,
                "incident_verified" if own_ack.outcome == "verified" else "incident_accepted",
                skip_reporter=report.reporter_id,
            )
        except Exception:
            log.error("own_report_ack_broadcast_failed", area_id=str(area_id), exc_info=True)


@router.post(
    "/submit",
    response_model=ReportSubmitResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit an incident report (SOS)",
)
async def submit_report(
    request: Request,
    user: CurrentUser,
    db: DatabaseDep,
    storage: StorageClientDep,
    device_lat: Annotated[float, Form(ge=-90, le=90)],
    device_lng: Annotated[float, Form(ge=-180, le=180)],
    photo: Annotated[UploadFile, File(description="Incident photo, JPEG/PNG <=5MB")],
    selected_agencies: Annotated[str, Form(description="Comma-separated agencies")] = "",
    device_gps_accuracy_m: Annotated[float | None, Form()] = None,
    compass_bearing: Annotated[float | None, Form(ge=0, lt=360)] = None,
    notes: Annotated[str | None, Form(max_length=2000)] = None,
    video: Annotated[UploadFile | None, File(description="Optional MP4 <=1.5MB")] = None,
    waited_s: Annotated[
        str | None,
        Form(description="Seconds it waited on the phone for a signal (app v2.0.17)"),
    ] = None,
    place: Annotated[
        str | None,
        Form(
            description="'by_hand' when its sender put it on the map (app v2.0.17), "
            "'mocked' when an app on the phone made it up (app v2.0.18)"
        ),
    ] = None,
) -> ReportSubmitResponse:
    """Validate, store, EXIF-cross-reference, and persist a citizen incident report."""
    settings = get_settings()
    agencies = _parse_agencies(selected_agencies)

    # Paused or removed after prank reports (v1.12.41): refused with
    # reporting_paused, before the photo is even read. 911 still works.
    await report_strikes.assert_may_report(db, user)

    # One report at a time: while the caller's last one is still a live incident,
    # a second is refused (409 report_in_progress).
    await refuse_a_second(db, user.id)

    # Nobody on RepLiT is there: whoever reports from outside Metro Manila waited
    # for a station that never came (v1.12.74). A practice fire may be anywhere.
    exact = device_gps_accuracy_m
    if exact is not None and not (math.isfinite(exact) and exact >= 0):
        exact = None
    if not user.is_practice and await outside_metro_manila(
        db, device_lat, device_lng, accuracy_m=exact
    ):
        raise BadRequestError(
            "RepLiT covers Metro Manila only. Call 911 for help where you are.",
            error_code="outside_metro_manila",
        )

    # --- Photo: validate type, size, and that it's a real image ---
    photo_bytes = await photo.read()
    if photo.content_type not in ("image/jpeg", "image/png"):
        raise BadRequestError("Photo must be JPEG or PNG.")
    if len(photo_bytes) > settings.report_max_photo_bytes:
        raise BadRequestError("Photo exceeds the 5 MB limit.")
    validate_image(photo_bytes)
    photo_ext = ".png" if photo.content_type == "image/png" else ".jpg"

    # --- Optional video: type + size only (resolution/duration are client-enforced) ---
    video_bytes: bytes | None = None
    if video is not None and video.filename:
        video_bytes = await video.read()
        if video.content_type != "video/mp4":
            raise BadRequestError("Video must be MP4.")
        if len(video_bytes) > settings.report_max_video_bytes:
            raise BadRequestError("Video exceeds the 1.5 MB limit.")

    # --- EXIF GPS + device-vs-EXIF cross-reference (Section 3.1) ---
    exif = extract_gps(photo_bytes)
    has_exif = exif is not None
    gps_discrepancy_m: float | None = None
    gps_discrepancy_flag = False
    if exif is not None:
        gps_discrepancy_m = haversine_m(device_lat, device_lng, exif[0], exif[1])
        gps_discrepancy_flag = gps_discrepancy_m > settings.gps_discrepancy_threshold_m

    # --- Save the report with its fire (storage paths: <user_id>/<report_id>.<ext>) ---
    report_id = uuid4()
    files = [
        Media(
            column="photo_url",
            bucket="incident-photos",
            path=f"{user.id}/{report_id}{photo_ext}",
            content=photo_bytes,
            content_type=photo.content_type,
        )
    ]
    if video_bytes is not None:
        files.append(
            Media(
                column="video_url",
                bucket="incident-videos",
                path=f"{user.id}/{report_id}.mp4",
                content=video_bytes,
                content_type="video/mp4",
            )
        )
    report = NewReport(
        id=report_id,
        reporter_id=user.id,
        practice=user.is_practice,
        lat=device_lat,
        lng=device_lng,
        accuracy_m=exact,
        exif=exif,
        gps_discrepancy_m=gps_discrepancy_m,
        gps_discrepancy_flag=gps_discrepancy_flag,
        compass_bearing=compass_bearing,
        photo_path=files[0].path,
        photo_size=len(photo_bytes),
        video_path=files[1].path if len(files) > 1 else None,
        video_size=len(files[1].content) if len(files) > 1 else None,
        agencies=agencies,
        verified_percent=_reporter_verified_percent(user),
        # The database takes no NUL.
        notes=(notes or "").replace("\x00", "").strip() or None,
        waited_s=waited(waited_s),
        place_by_hand=place == BY_HAND,
        place_mocked=place == MOCKED,
    )
    saved = await save_report(db, report)
    area_id = saved.area_id

    # --- The stations at once, the photo beside them, everyone else after them ---
    staff = user.role in OWN_REPORT_ROLES
    crew = staff and acting_agency(user) in COORDINATING_AGENCIES
    ring = _beside(_ring(db, saved, report, crew=crew))
    media = _beside(_store_media(db, storage, saved, report, files))

    # A coordinator or responder who reports a fire is there: their report
    # starts acknowledged by their organisation, with no self-acknowledge step
    # (v1.12.44, 19 Nov 2026: "Acknowledged on sending"). Best-effort: the
    # report stands, and anyone may still acknowledge it, if this fails.
    own_ack: OwnReportAck | None = None
    if staff:
        try:
            own_ack = await acknowledge_own_report(db, request, user, area_id)
        except Exception:
            log.error("own_report_ack_failed", area_id=str(area_id), exc_info=True)
    rest = _beside(_tell_the_rest(db, saved, report, own_ack, ring))
    await asyncio.wait({ring, media, rest}, timeout=_ANSWER_AFTER_S)
    reached = ring.result() if ring.done() and ring.exception() is None else None

    if not has_exif:
        note = "No EXIF GPS (e.g. gallery upload)."
    elif gps_discrepancy_flag:
        note = "GPS discrepancy flagged for Sub-Admin review."
    else:
        note = "Device and EXIF GPS agree."
    log.info(
        "report_submitted",
        report_id=str(report_id),
        user_id=str(user.id),
        area_id=str(area_id),
        has_exif=has_exif,
        gps_discrepancy_flag=gps_discrepancy_flag,
        new_fire=saved.new_fire,
        stations_reached=reached,
    )
    return ReportSubmitResponse(
        id=report_id,
        created_at=saved.created_at,
        has_exif=has_exif,
        gps_discrepancy_m=gps_discrepancy_m,
        gps_discrepancy_flag=gps_discrepancy_flag,
        area_id=area_id,
        area_designation=saved.designation,
        message=f"Report submitted. {note}",
        acknowledged=own_ack is not None,
        stations_reached=None if own_ack is not None else reached,
    )


@router.get("/mine", response_model=list[ReportResponse], summary="List my reports")
async def list_my_reports(
    user: CurrentUser, db: DatabaseDep, storage: StorageClientDep
) -> list[ReportResponse]:
    """Return the caller's reports with signed media URLs and incident progress."""
    # A report can sit in more than one area (the junction allows overlap zones),
    # so pick one to report progress against: an active incident in preference to
    # a closed one, then the most recent. Without this a reporter whose area was
    # merged would see the absorbed area's stale status.
    rows = await db.fetch(
        f"""
        select r.id, r.device_lat, r.device_lng, r.has_exif, r.gps_discrepancy_m,
               r.gps_discrepancy_flag, r.compass_bearing, r.selected_agencies,
               r.user_verified_percent, r.photo_url, r.video_url, r.created_at,
               a.id as area_id,
               a.designation as area_designation,
               a.status::text as area_status,
               a.declined_at as area_declined_at,
               a.confidence_band::text as area_confidence_band,
               a.alarm_level::text as area_alarm_level,
               {under_control_at_sql("a")} as area_under_control_at
        from public.reports r
        left join lateral (
            select ar.area_id
            from public.area_reports ar
            join public.areas a2 on a2.id = ar.area_id
            where ar.report_id = r.id
            order by ({active_area_sql("a2")}) desc, a2.reported_at desc
            limit 1
        ) picked on true
        left join public.areas a on a.id = picked.area_id
        where r.reporter_id = $1
        order by r.created_at desc
        limit 100
        """,
        user.id,
    )
    # Whether anyone was there to hear it, while nobody has answered it.
    waiting = {r["area_id"] for r in rows if r["area_status"] == "reported"}
    reached = await stations_reached(db, waiting)
    items: list[ReportResponse] = []
    for r in rows:
        items.append(
            ReportResponse(
                id=r["id"],
                device_lat=r["device_lat"],
                device_lng=r["device_lng"],
                has_exif=r["has_exif"],
                gps_discrepancy_m=r["gps_discrepancy_m"],
                gps_discrepancy_flag=r["gps_discrepancy_flag"],
                compass_bearing=r["compass_bearing"],
                selected_agencies=list(r["selected_agencies"]),
                user_verified_percent=r["user_verified_percent"],
                photo_url=await _sign_or_none(storage, "incident-photos", r["photo_url"]),
                video_url=await _sign_or_none(storage, "incident-videos", r["video_url"]),
                created_at=r["created_at"],
                area_id=r["area_id"],
                area_designation=r["area_designation"],
                area_status=status_for_citizen_app(r["area_status"]),
                area_declined_at=r.get("area_declined_at"),
                area_confidence_band=r["area_confidence_band"],
                area_alarm_level=r.get("area_alarm_level"),
                area_under_control_at=r.get("area_under_control_at"),
                stations_reached=reached.get(r["area_id"]),
            )
        )
    return items