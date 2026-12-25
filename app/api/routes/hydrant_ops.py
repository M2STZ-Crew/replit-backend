"""Checking hydrants and fire tanks on site, and BFP's hydrant list (Phase 12,
Section 12; v1.12.60).

A Fire Volunteer or BFP coordinator or responder who checked a hydrant or fire
tank says it is Functional or Non-functional, or takes the check back; each is
in the audit log. An Admin imports BFP's own list from a CSV. These sit on top
of the generic Admin CRUD in map_layers_admin.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, File, Request, UploadFile

from app.api.deps import DatabaseDep, MapManager, StaffUser
from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.db.session import Database
from app.schemas.auth import AuthenticatedUser
from app.schemas.map_layer import (
    CisternResponse,
    HydrantImportResult,
    HydrantResponse,
    WaterCheckRequest,
)
from app.services.water_status import (
    CHECKED_SOURCES,
    CISTERN_COLS,
    HYDRANT_COLS,
    checks_water,
    save_check,
)

log = get_logger(__name__)

router = APIRouter(prefix="/map", tags=["map-layers"])

_COLS = {"hydrant": HYDRANT_COLS, "cistern": CISTERN_COLS}
_NOT_FOUND = {"hydrant": "Hydrant not found.", "cistern": "Fire tank not found."}
# The column each kind's answer carries its status in.
_STATUS = {"hydrant": "effective_status", "cistern": "status"}
# BFP's own words in its CSV.
_VALID_STATUS = {"operational", "non_operational", "under_maintenance", "unknown"}


def _assert_checks_water(user: AuthenticatedUser) -> None:
    if not checks_water(user):
        raise ForbiddenError(
            "Only Fire Volunteer and BFP coordinators and responders check hydrants "
            "and fire tanks.",
            error_code="not_fire_staff",
        )


async def _load(db: Database, kind: str, source_id: UUID) -> dict[str, Any]:
    table = CHECKED_SOURCES[kind][0]
    row = await db.fetchrow(
        f"select {_COLS[kind]} from public.{table} where id = $1", source_id
    )
    if row is None:
        raise NotFoundError(_NOT_FOUND[kind])
    return dict(row)


async def _check(
    kind: str,
    source_id: UUID,
    payload: WaterCheckRequest,
    request: Request,
    user: AuthenticatedUser,
    db: Database,
) -> dict[str, Any]:
    """Save what the check found; the source as every map now shows it."""
    _assert_checks_water(user)
    if user.is_practice:
        # A practice account sees its answer and changes nothing on the real map.
        return {
            **await _load(db, kind, source_id),
            _STATUS[kind]: payload.status,
            "ground_truth_status": payload.status,
            "verified": True,
            "ground_truth_by": user.id,
            "ground_truth_at": datetime.now(UTC),
            "ground_truth_notes": payload.notes,
            "checked_by_name": user.full_name,
        }
    async with db.acquire() as conn, conn.transaction():
        found = await save_check(
            conn, request, user, kind, source_id, payload.status, notes=payload.notes
        )
    if not found:
        raise NotFoundError(_NOT_FOUND[kind])
    log.info("water_source_checked", kind=kind, source_id=str(source_id), by=str(user.id))
    return await _load(db, kind, source_id)


async def _uncheck(
    kind: str, source_id: UUID, request: Request, user: AuthenticatedUser, db: Database
) -> dict[str, Any]:
    """Take the check back: the source is Unverified again."""
    _assert_checks_water(user)
    if user.is_practice:
        return await _load(db, kind, source_id)
    async with db.acquire() as conn, conn.transaction():
        found = await save_check(conn, request, user, kind, source_id, None)
    if not found:
        raise NotFoundError(_NOT_FOUND[kind])
    log.info("water_source_unchecked", kind=kind, source_id=str(source_id), by=str(user.id))
    return await _load(db, kind, source_id)


@router.post(
    "/hydrants/{layer_id}/ground-truth",
    response_model=HydrantResponse,
    summary="Say what checking a hydrant found (Fire Volunteer and BFP staff)",
)
async def check_hydrant(
    layer_id: UUID,
    payload: WaterCheckRequest,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> HydrantResponse:
    """Functional or Non-functional, for the next six months or until the next check."""
    return HydrantResponse.model_validate(
        await _check("hydrant", layer_id, payload, request, user, db)
    )


@router.delete(
    "/hydrants/{layer_id}/ground-truth",
    response_model=HydrantResponse,
    summary="Take back a hydrant's check (Fire Volunteer and BFP staff)",
)
async def uncheck_hydrant(
    layer_id: UUID, request: Request, user: StaffUser, db: DatabaseDep
) -> HydrantResponse:
    """The hydrant is Unverified again."""
    return HydrantResponse.model_validate(
        await _uncheck("hydrant", layer_id, request, user, db)
    )


@router.post(
    "/underground-cisterns/{layer_id}/ground-truth",
    response_model=CisternResponse,
    summary="Say what checking a fire tank found (Fire Volunteer and BFP staff)",
)
async def check_cistern(
    layer_id: UUID,
    payload: WaterCheckRequest,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> CisternResponse:
    """The same rule as a hydrant's (v1.12.60)."""
    return CisternResponse.model_validate(
        await _check("cistern", layer_id, payload, request, user, db)
    )


@router.delete(
    "/underground-cisterns/{layer_id}/ground-truth",
    response_model=CisternResponse,
    summary="Take back a fire tank's check (Fire Volunteer and BFP staff)",
)
async def uncheck_cistern(
    layer_id: UUID, request: Request, user: StaffUser, db: DatabaseDep
) -> CisternResponse:
    """The fire tank is Unverified again."""
    return CisternResponse.model_validate(
        await _uncheck("cistern", layer_id, request, user, db)
    )


@router.post(
    "/hydrants/import",
    response_model=HydrantImportResult,
    summary="Import/sync BFP hydrants from a CSV (admin)",
)
async def import_hydrants_csv(
    admin: MapManager,
    db: DatabaseDep,
    file: Annotated[UploadFile, File()],
) -> HydrantImportResult:
    """Add or move hydrants from BFP's list (columns: code, latitude, longitude,
    address, bfp_status), matched by code. BFP's status stays on record; the map
    says Unverified until someone checks the hydrant on site."""
    content = await file.read()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BadRequestError("CSV must be UTF-8 encoded.") from exc

    reader = csv.DictReader(io.StringIO(text))
    created = 0
    updated = 0
    errors: list[str] = []
    for line_no, raw in enumerate(reader, start=2):
        try:
            code = (raw.get("code") or "").strip()
            lat = float(raw["latitude"])
            lng = float(raw["longitude"])
        except (KeyError, ValueError, TypeError):
            errors.append(f"row {line_no}: missing/invalid latitude or longitude")
            continue
        status_val = (raw.get("bfp_status") or raw.get("status") or "unknown").strip().lower()
        if status_val not in _VALID_STATUS:
            errors.append(f"row {line_no}: invalid bfp_status '{status_val}'")
            continue
        address = (raw.get("address") or "").strip() or None
        existing = (
            await db.fetchval("select id from public.hydrants where code = $1", code)
            if code
            else None
        )
        if existing is not None:
            await db.execute(
                """
                update public.hydrants
                   set latitude = $2, longitude = $3,
                       address = coalesce($4, address),
                       bfp_status = $5::public.hydrant_status, bfp_synced_at = now(),
                       source = 'bfp_csv'
                 where id = $1
                """,
                existing,
                lat,
                lng,
                address,
                status_val,
            )
            updated += 1
        else:
            await db.execute(
                """
                insert into public.hydrants
                    (code, latitude, longitude, address, bfp_status, bfp_synced_at, source)
                values ($1, $2, $3, $4, $5::public.hydrant_status, now(), 'bfp_csv')
                """,
                code or None,
                lat,
                lng,
                address,
                status_val,
            )
            created += 1

    log.info(
        "hydrants_csv_imported",
        created=created,
        updated=updated,
        errors=len(errors),
        by=str(admin.id),
    )
    return HydrantImportResult(created=created, updated=updated, errors=errors)
