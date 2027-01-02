"""Map-layer read endpoints (Phase 12, Section 7 #22-#26).

Read-only views of the GIS layers (hydrants, evacuation sites, risk zones, bodies
of water, underground cisterns; since v1.12.60 fire stations, police stations and
hospitals), available to any authenticated user. Polygon geometries are returned
as GeoJSON. Writes are in map_layers_admin, checks on site in hydrant_ops.

Hydrants, evacuation sites, cisterns, facilities and (v1.12.43) bodies of water
can be switched off without deleting them. Every map reads the active ones;
``include_inactive`` is for the Admin who edits the map, who would otherwise lose
sight of a row the moment they switched it off.

The lists are kept in memory and answer 304 to whoever has them already
(app/services/map_layer_cache.py, v1.12.74).
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, TypeAdapter

from app.api.deps import CurrentUser, DatabaseDep
from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.db.session import Database
from app.schemas.auth import AuthenticatedUser
from app.schemas.map_layer import (
    BodyOfWaterResponse,
    CisternResponse,
    EvacuationSiteResponse,
    FacilityResponse,
    HydrantResponse,
    RiskZoneResponse,
)
from app.services import map_layer_cache
from app.services.access import MANAGE_MAP, admin_access
from app.services.fire_levels import level_of
from app.services.water_status import CISTERN_COLS, HYDRANT_COLS

log = get_logger(__name__)

router = APIRouter(prefix="/map", tags=["map-layers"])


def _for_resident(user: AuthenticatedUser, row: dict[str, Any]) -> dict[str, Any]:
    """Citizens see where water is, never whether it works (v1.12.43): that is
    for responders, who act on it. A source keeps its colour on their map once
    a check found it Functional; any other is gray."""
    if user.role != "general_user":
        return row
    status = "status" if "status" in row else "effective_status"
    hidden: dict[str, Any] = {
        "verified": bool(row.get("verified")) and row[status] == "operational",
        status: "unknown",
        "ground_truth_by": None,
        "ground_truth_at": None,
        "ground_truth_notes": None,
        "checked_by_name": None,
        "checked_by_org": None,
    }
    if status == "effective_status":
        hidden |= {"bfp_status": "unknown", "ground_truth_status": None}
    return {**row, **hidden}


_EVAC_COLS = (
    "id, name, latitude, longitude, capacity, address, contact_info, "
    "city, outside_pasay, is_active, created_at, updated_at, has_roof"
)
_FACILITY_COLS = (
    "id, kind, name, latitude, longitude, address, city, is_active, created_at, updated_at"
)
_RISK_COLS = (
    "id, barangay, name, risk_level::text as risk_level, description, "
    "centroid_lat, centroid_lng, radius_m, "
    "extensions.ST_AsGeoJSON(area_geom) as area_geojson, created_at, updated_at"
)
_WATER_COLS = (
    "id, name, water_type, latitude, longitude, is_accessible, description, "
    "extensions.ST_AsGeoJSON(area_geom) as area_geojson, created_at, updated_at, "
    "is_active"
)
# Before migration 20261120090000 (v1.12.43) bodies_of_water has no is_active:
# every source is on, as before, rather than no water on any map.
_WATER_COLS_BEFORE_1_12_43 = _WATER_COLS.removesuffix(", is_active")


def _active_only(user: AuthenticatedUser, include_inactive: bool) -> str:
    """The ``where`` for a list: active rows, unless the map's editor asks for all."""
    access = admin_access(user)
    if include_inactive and access is not None and access.can(MANAGE_MAP):
        return ""
    return "where is_active"


async def _list(
    request: Request,
    user: AuthenticatedUser,
    db: Database,
    model: type[BaseModel],
    table: str,
    query: str,
    *,
    before: str | None = None,
) -> Response:
    """One of the lists below. ``before`` is its query for a database without the
    newest migration."""

    async def build() -> bytes:
        try:
            rows = await db.fetch(query)
        except asyncpg.exceptions.UndefinedColumnError:
            if before is None:
                raise
            log.warning("map_layer_waits_for_migration", table=table)
            rows = await db.fetch(before)
        found = [model.model_validate(_for_resident(user, dict(r))) for r in rows]
        return TypeAdapter(list[model]).dump_json(found)  # type: ignore[valid-type]

    citizen = user.role == "general_user"
    return await map_layer_cache.answer(
        request,
        db,
        f"{'citizens' if citizen else 'staff'}: {query}",
        [table],
        build,
        at_once=not citizen,
    )


# --------------------------------------------------------------------------- #
# Hydrants
# --------------------------------------------------------------------------- #
@router.get("/hydrants", response_model=list[HydrantResponse], summary="List hydrants")
async def list_hydrants(
    request: Request, user: CurrentUser, db: DatabaseDep, include_inactive: bool = False
) -> Response:
    """List active hydrants: Unverified, Functional or Non-functional."""
    return await _list(
        request, user, db, HydrantResponse, "hydrants",
        f"select {HYDRANT_COLS} from public.hydrants "
        f"{_active_only(user, include_inactive)} order by code nulls last, id",
    )


@router.get(
    "/hydrants/{layer_id}", response_model=HydrantResponse, summary="Get a hydrant"
)
async def get_hydrant(
    layer_id: UUID, user: CurrentUser, db: DatabaseDep
) -> HydrantResponse:
    """Get one hydrant by id."""
    row = await db.fetchrow(
        f"select {HYDRANT_COLS} from public.hydrants where id = $1", layer_id
    )
    if row is None:
        raise NotFoundError("Hydrant not found.")
    return HydrantResponse.model_validate(_for_resident(user, dict(row)))


# --------------------------------------------------------------------------- #
# Evacuation sites
# --------------------------------------------------------------------------- #
@router.get(
    "/evacuation-sites",
    response_model=list[EvacuationSiteResponse],
    summary="List evacuation sites",
)
async def list_evacuation_sites(
    request: Request, user: CurrentUser, db: DatabaseDep, include_inactive: bool = False
) -> Response:
    """List active evacuation sites."""
    return await _list(
        request, user, db, EvacuationSiteResponse, "evacuation_sites",
        f"select {_EVAC_COLS} from public.evacuation_sites "
        f"{_active_only(user, include_inactive)} order by name, id",
    )


@router.get(
    "/evacuation-sites/{layer_id}",
    response_model=EvacuationSiteResponse,
    summary="Get an evacuation site",
)
async def get_evacuation_site(
    layer_id: UUID, user: CurrentUser, db: DatabaseDep
) -> EvacuationSiteResponse:
    """Get one evacuation site by id."""
    row = await db.fetchrow(
        f"select {_EVAC_COLS} from public.evacuation_sites where id = $1", layer_id
    )
    if row is None:
        raise NotFoundError("Evacuation site not found.")
    return EvacuationSiteResponse.model_validate(dict(row))


# --------------------------------------------------------------------------- #
# Fire stations, police stations and hospitals (v1.12.60)
# --------------------------------------------------------------------------- #
@router.get(
    "/facilities",
    response_model=list[FacilityResponse],
    summary="List fire stations, police stations and hospitals",
)
async def list_facilities(
    request: Request, user: CurrentUser, db: DatabaseDep, include_inactive: bool = False
) -> Response:
    """List Metro Manila's active fire stations, police stations and hospitals."""
    return await _list(
        request, user, db, FacilityResponse, "facilities",
        f"select {_FACILITY_COLS} from public.facilities "
        f"{_active_only(user, include_inactive)} order by kind, name, id",
    )


# --------------------------------------------------------------------------- #
# Risk zones
# --------------------------------------------------------------------------- #
@router.get("/risk-zones", response_model=list[RiskZoneResponse], summary="List risk zones")
async def list_risk_zones(request: Request, user: CurrentUser, db: DatabaseDep) -> Response:
    """List BFP per-barangay risk zones."""
    return await _list(
        request, user, db, RiskZoneResponse, "risk_zones",
        f"select {_RISK_COLS} from public.risk_zones order by barangay, id",
    )


@router.get(
    "/risk-zones/{layer_id}", response_model=RiskZoneResponse, summary="Get a risk zone"
)
async def get_risk_zone(
    layer_id: UUID, user: CurrentUser, db: DatabaseDep
) -> RiskZoneResponse:
    """Get one risk zone by id."""
    row = await db.fetchrow(
        f"select {_RISK_COLS} from public.risk_zones where id = $1", layer_id
    )
    if row is None:
        raise NotFoundError("Risk zone not found.")
    return RiskZoneResponse.model_validate(dict(row))


# --------------------------------------------------------------------------- #
# Bodies of water
# --------------------------------------------------------------------------- #
@router.get(
    "/bodies-of-water",
    response_model=list[BodyOfWaterResponse],
    summary="List bodies of water",
)
async def list_bodies_of_water(
    request: Request, user: CurrentUser, db: DatabaseDep, include_inactive: bool = False
) -> Response:
    """List bodies of water usable as firefighting water sources. One switched
    off (v1.12.43) leaves every map but the editor's, like a hydrant."""
    return await _list(
        request, user, db, BodyOfWaterResponse, "bodies_of_water",
        f"select {_WATER_COLS} from public.bodies_of_water "
        f"{_active_only(user, include_inactive)} order by name, id",
        before=f"select {_WATER_COLS_BEFORE_1_12_43} from public.bodies_of_water order by name",
    )


@router.get(
    "/bodies-of-water/{layer_id}",
    response_model=BodyOfWaterResponse,
    summary="Get a body of water",
)
async def get_body_of_water(
    layer_id: UUID, user: CurrentUser, db: DatabaseDep
) -> BodyOfWaterResponse:
    """Get one body of water by id."""
    try:
        row = await db.fetchrow(
            f"select {_WATER_COLS} from public.bodies_of_water where id = $1", layer_id
        )
    except asyncpg.exceptions.UndefinedColumnError:
        log.warning("water_switch_off_waits_for_migration")
        row = await db.fetchrow(
            f"select {_WATER_COLS_BEFORE_1_12_43} from public.bodies_of_water where id = $1",
            layer_id,
        )
    if row is None:
        raise NotFoundError("Body of water not found.")
    return BodyOfWaterResponse.model_validate(dict(row))


# --------------------------------------------------------------------------- #
# Underground cisterns
# --------------------------------------------------------------------------- #
@router.get(
    "/underground-cisterns",
    response_model=list[CisternResponse],
    summary="List underground cisterns",
)
async def list_cisterns(
    request: Request, user: CurrentUser, db: DatabaseDep, include_inactive: bool = False
) -> Response:
    """List active underground cisterns: Unverified, Functional or Non-functional."""
    return await _list(
        request, user, db, CisternResponse, "underground_cisterns",
        f"select {CISTERN_COLS} from public.underground_cisterns "
        f"{_active_only(user, include_inactive)} order by code nulls last, id",
    )


@router.get(
    "/underground-cisterns/{layer_id}",
    response_model=CisternResponse,
    summary="Get an underground cistern",
)
async def get_cistern(
    layer_id: UUID, user: CurrentUser, db: DatabaseDep
) -> CisternResponse:
    """Get one underground cistern by id."""
    row = await db.fetchrow(
        f"select {CISTERN_COLS} from public.underground_cisterns where id = $1", layer_id
    )
    if row is None:
        raise NotFoundError("Underground cistern not found.")
    return CisternResponse.model_validate(_for_resident(user, dict(row)))


# --------------------------------------------------------------------------- #
# Barangays (v1.12.45)
# --------------------------------------------------------------------------- #
# What app 2.0.8 and before write for a High zone: research-based, never a BFP
# designation (the user's risk file, 19 Nov 2026).
RISK_LABEL = "High fire-risk zone (research-based)"
# And outside Pasay, where no list exists (25 Dec 2026).
ESTIMATE_LABEL = "High fire risk (estimate, not from BFP)"

# The outlines at 5 decimals (about 1 m), each drawn simplified to 2 m but for
# the High fire-risk barangays, kept as drawn.
_BARANGAY_LAYER_SQL = """
select b.pcode, b.name, b.kind, b.number, b.zone, b.district, b.city,
       extensions.ST_AsGeoJSON(
           case when r.pcode is null then b.geom_map
                else extensions.ST_Transform(b.geom, 4326) end, 5) as area_geojson,
       r.zone_id as risk_zone, r.risk_level, r.risk_source,
       r.assessment_start, r.assessment_end,
       coalesce(e.high, false) as estimated_high, e.people_per_hectare, e.station_m
  from public.barangays b
  left join public.fire_risk_barangays r on r.pcode = b.pcode
  left join public.fire_risk_estimates e on e.pcode = b.pcode
 order by b.pcode
"""


def _barangay_row(r: Any) -> dict[str, Any]:
    risk = None
    if r["risk_level"] is not None:
        risk = {
            "zone_id": r["risk_zone"],
            "level": r["risk_level"],
            "label": RISK_LABEL,
            "source": r["risk_source"],
            "assessment_start": r["assessment_start"].isoformat(),
            "assessment_end": r["assessment_end"].isoformat(),
            "official_bfp_designation": False,
        }
    # Pasay's own list first; elsewhere the estimate. ``risk`` stays Pasay's
    # alone: app 2.0.3 and before draw every one as research-based. And
    # ``fire_risk`` stays high alone: app 2.0.8 and before paint any of them red.
    fire_risk = None
    if risk is not None:
        fire_risk = {"level": "High", "estimate": False, "label": RISK_LABEL}
    elif r["estimated_high"]:
        fire_risk = {"level": "High", "estimate": True, "label": ESTIMATE_LABEL}
    return {
        "pcode": r["pcode"],
        "name": r["name"],
        "kind": r["kind"],
        "number": r["number"],
        "zone": r["zone"],
        "district": r["district"],
        "city": r["city"],
        "area_geojson": r["area_geojson"],
        "risk": risk,
        "fire_risk": fire_risk,
        "fire_level": level_of(
            r["pcode"],
            listed=risk is not None,
            people_per_hectare=r["people_per_hectare"],
            station_m=r["station_m"],
        ),
    }


@router.get(
    "/barangays",
    summary="Metro Manila's barangay outlines, with their fire risk",
    responses={
        200: {"description": "A JSON list of barangays.", "content": {"application/json": {}}}
    },
)
async def list_barangays(request: Request, user: CurrentUser, db: DatabaseDep) -> Response:
    """The barangay layer every map can switch on (v1.12.45; 19 Nov 2026: "the
    exact geographic boundary lines (polygons) of each barangay, displayed as a
    clean layer so you can color-code and highlight fire risk zones").

    Each row: PSGC code, name ("Barangay 76", "Bel-Air"), kind, number, zone,
    Manila district, city, outline (GeoJSON MultiPolygon, ``area_geojson``),
    and ``fire_level``: "high", "medium" or "low" (v1.12.63, by
    app/services/fire_levels.py), or null where nobody lives.

    For app 2.0.8 and before: ``risk`` for the 86 barangays of Pasay's High
    fire-risk zones, else null; and ``fire_risk`` for every barangay at high
    risk in Metro Manila (v1.12.60), else null.
    About 1.3 MB, sent gzipped to any client that accepts it.
    """

    async def build() -> bytes:
        rows = await db.fetch(_BARANGAY_LAYER_SQL)
        return json.dumps([_barangay_row(r) for r in rows], separators=(",", ":")).encode()

    try:
        return await map_layer_cache.answer(
            request,
            db,
            "barangays",
            ["barangays", "fire_risk_barangays", "fire_risk_estimates"],
            build,
            at_once=False,
        )
    except (asyncpg.exceptions.UndefinedTableError, asyncpg.exceptions.UndefinedColumnError):
        # Before migration 20261120150000.
        log.info("barangay_layer_waits_for_migration")
        return Response(b"[]", media_type="application/json")
