"""Map-layer write endpoints (Phase 12, Section 7 #22-#26) — admin create/update/delete.

Direct edits to the GIS layers are admin-only; non-admin sub-admins use the
map_layer_update_requests workflow (Part 6). Adding, changing and deleting
layers is for the Admin holding ``map.manage`` (Fire Volunteer, BFP and central
hub Admins, and the system Admin where one exists); every organisation's Admin
may delete a water resource (hydrant, body of water, cistern — pass 6 A00
"view · delete", A34), and all of them only in their own city but for the
central hub (v1.12.74). Checking a hydrant or fire tank on site and importing
BFP's list live in hydrant_ops. Polygon geometry is accepted as a
GeoJSON geometry and stored as geography.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request, Response, status

from app.api.deps import DatabaseDep, MapManager, WaterDeleter
from app.core.exceptions import MigrationPendingError
from app.core.logging import get_logger
from app.schemas.map_layer import (
    BodyOfWaterCreate,
    BodyOfWaterResponse,
    BodyOfWaterUpdate,
    CisternCreate,
    CisternResponse,
    CisternUpdate,
    EvacuationSiteCreate,
    EvacuationSiteResponse,
    EvacuationSiteUpdate,
    FacilityCreate,
    FacilityResponse,
    FacilityUpdate,
    HydrantCreate,
    HydrantResponse,
    HydrantUpdate,
    RiskZoneCreate,
    RiskZoneResponse,
    RiskZoneUpdate,
)
from app.services.map_layer_apply import change_row, delete_row
from app.services.water_status import CISTERN_COLS, HYDRANT_COLS

log = get_logger(__name__)

router = APIRouter(prefix="/map", tags=["map-layers"])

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
    "extensions.ST_AsGeoJSON(area_geom) as area_geojson, created_at, updated_at"
)
# And whether it is switched on (v1.12.43, migration 20261120090000).
_WATER_COLS_ACTIVE = f"{_WATER_COLS}, is_active"


# --------------------------------------------------------------------------- #
# Hydrants
# --------------------------------------------------------------------------- #
@router.post(
    "/hydrants",
    response_model=HydrantResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a hydrant (admin)",
)
async def create_hydrant(
    payload: HydrantCreate, admin: MapManager, db: DatabaseDep
) -> HydrantResponse:
    """Create a hydrant record (admin)."""
    row = await db.fetchrow(
        f"""
        insert into public.hydrants (code, latitude, longitude, address, source, is_active)
        values ($1, $2, $3, $4, $5, $6)
        returning {HYDRANT_COLS}
        """,
        payload.code,
        payload.latitude,
        payload.longitude,
        payload.address,
        payload.source,
        payload.is_active,
    )
    assert row is not None
    log.info("hydrant_created", layer_id=str(row["id"]), by=str(admin.id))
    return HydrantResponse.model_validate(dict(row))


@router.patch(
    "/hydrants/{layer_id}", response_model=HydrantResponse, summary="Update a hydrant (admin)"
)
async def update_hydrant(
    layer_id: UUID, payload: HydrantUpdate, request: Request, admin: MapManager, db: DatabaseDep
) -> HydrantResponse:
    """Patch a hydrant's base fields (admin)."""
    updated = await change_row(
        db,
        request,
        admin,
        "hydrants",
        layer_id,
        payload.model_dump(exclude_unset=True),
        returning=HYDRANT_COLS,
        not_found="Hydrant not found.",
    )
    log.info("hydrant_updated", layer_id=str(layer_id), by=str(admin.id))
    return HydrantResponse.model_validate(updated)


@router.delete(
    "/hydrants/{layer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a hydrant (admin)",
)
async def delete_hydrant(
    layer_id: UUID, request: Request, admin: WaterDeleter, db: DatabaseDep
) -> Response:
    """Delete a hydrant (admin)."""
    await delete_row(db, request, admin, "hydrants", layer_id, "Hydrant not found.")
    log.info("hydrant_deleted", layer_id=str(layer_id), by=str(admin.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
# Evacuation sites
# --------------------------------------------------------------------------- #
@router.post(
    "/evacuation-sites",
    response_model=EvacuationSiteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an evacuation site (admin)",
)
async def create_evacuation_site(
    payload: EvacuationSiteCreate, admin: MapManager, db: DatabaseDep
) -> EvacuationSiteResponse:
    """Create an evacuation site (admin)."""
    row = await db.fetchrow(
        f"""
        insert into public.evacuation_sites
            (name, latitude, longitude, capacity, address, contact_info, city, is_active,
             has_roof)
        values ($1, $2, $3, $4, $5, $6, $7, $8, $9)
        returning {_EVAC_COLS}
        """,
        payload.name,
        payload.latitude,
        payload.longitude,
        payload.capacity,
        payload.address,
        payload.contact_info,
        payload.city,
        payload.is_active,
        payload.has_roof,
    )
    assert row is not None
    log.info("evacuation_site_created", layer_id=str(row["id"]), by=str(admin.id))
    return EvacuationSiteResponse.model_validate(dict(row))


@router.patch(
    "/evacuation-sites/{layer_id}",
    response_model=EvacuationSiteResponse,
    summary="Update an evacuation site (admin)",
)
async def update_evacuation_site(
    layer_id: UUID,
    payload: EvacuationSiteUpdate,
    request: Request,
    admin: MapManager,
    db: DatabaseDep,
) -> EvacuationSiteResponse:
    """Patch an evacuation site (admin)."""
    updated = await change_row(
        db,
        request,
        admin,
        "evacuation_sites",
        layer_id,
        payload.model_dump(exclude_unset=True),
        returning=_EVAC_COLS,
        not_found="Evacuation site not found.",
    )
    log.info("evacuation_site_updated", layer_id=str(layer_id), by=str(admin.id))
    return EvacuationSiteResponse.model_validate(updated)


@router.delete(
    "/evacuation-sites/{layer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an evacuation site (admin)",
)
async def delete_evacuation_site(
    layer_id: UUID, request: Request, admin: MapManager, db: DatabaseDep
) -> Response:
    """Delete an evacuation site (admin)."""
    await delete_row(db, request, admin, "evacuation_sites", layer_id, "Evacuation site not found.")
    log.info("evacuation_site_deleted", layer_id=str(layer_id), by=str(admin.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
# Fire stations, police stations and hospitals (v1.12.60)
# --------------------------------------------------------------------------- #
@router.post(
    "/facilities",
    response_model=FacilityResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a fire station, police station or hospital (admin)",
)
async def create_facility(
    payload: FacilityCreate, admin: MapManager, db: DatabaseDep
) -> FacilityResponse:
    """Add a fire station, police station or hospital (admin)."""
    row = await db.fetchrow(
        f"""
        insert into public.facilities
            (kind, name, latitude, longitude, address, city, is_active)
        values ($1, $2, $3, $4, $5, $6, $7)
        returning {_FACILITY_COLS}
        """,
        payload.kind,
        payload.name,
        payload.latitude,
        payload.longitude,
        payload.address,
        payload.city,
        payload.is_active,
    )
    assert row is not None
    log.info("facility_created", layer_id=str(row["id"]), by=str(admin.id))
    return FacilityResponse.model_validate(dict(row))


@router.patch(
    "/facilities/{layer_id}",
    response_model=FacilityResponse,
    summary="Update a fire station, police station or hospital (admin)",
)
async def update_facility(
    layer_id: UUID, payload: FacilityUpdate, request: Request, admin: MapManager, db: DatabaseDep
) -> FacilityResponse:
    """Patch a fire station, police station or hospital (admin)."""
    updated = await change_row(
        db,
        request,
        admin,
        "facilities",
        layer_id,
        payload.model_dump(exclude_unset=True),
        returning=_FACILITY_COLS,
        not_found="Station or hospital not found.",
    )
    log.info("facility_updated", layer_id=str(layer_id), by=str(admin.id))
    return FacilityResponse.model_validate(updated)


@router.delete(
    "/facilities/{layer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a fire station, police station or hospital (admin)",
)
async def delete_facility(
    layer_id: UUID, request: Request, admin: MapManager, db: DatabaseDep
) -> Response:
    """Delete a fire station, police station or hospital (admin)."""
    await delete_row(db, request, admin, "facilities", layer_id, "Station or hospital not found.")
    log.info("facility_deleted", layer_id=str(layer_id), by=str(admin.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
# Risk zones
# --------------------------------------------------------------------------- #
@router.post(
    "/risk-zones",
    response_model=RiskZoneResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a risk zone (admin)",
)
async def create_risk_zone(
    payload: RiskZoneCreate, admin: MapManager, db: DatabaseDep
) -> RiskZoneResponse:
    """Create a risk zone; optional GeoJSON polygon boundary (admin)."""
    row = await db.fetchrow(
        f"""
        insert into public.risk_zones
            (barangay, name, risk_level, description, centroid_lat, centroid_lng,
             radius_m, area_geom)
        values ($1, $2, $3::public.risk_level, $4, $5, $6, $7,
                extensions.ST_GeomFromGeoJSON($8)::geography)
        returning {_RISK_COLS}
        """,
        payload.barangay,
        payload.name,
        payload.risk_level,
        payload.description,
        payload.centroid_lat,
        payload.centroid_lng,
        payload.radius_m,
        payload.area_geojson,
    )
    assert row is not None
    log.info("risk_zone_created", layer_id=str(row["id"]), by=str(admin.id))
    return RiskZoneResponse.model_validate(dict(row))


@router.patch(
    "/risk-zones/{layer_id}",
    response_model=RiskZoneResponse,
    summary="Update a risk zone (admin)",
)
async def update_risk_zone(
    layer_id: UUID, payload: RiskZoneUpdate, request: Request, admin: MapManager, db: DatabaseDep
) -> RiskZoneResponse:
    """Patch a risk zone (admin)."""
    updated = await change_row(
        db,
        request,
        admin,
        "risk_zones",
        layer_id,
        payload.model_dump(exclude_unset=True),
        returning=_RISK_COLS,
        enum_casts={"risk_level": "public.risk_level"},
        not_found="Risk zone not found.",
    )
    log.info("risk_zone_updated", layer_id=str(layer_id), by=str(admin.id))
    return RiskZoneResponse.model_validate(updated)


@router.delete(
    "/risk-zones/{layer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a risk zone (admin)",
)
async def delete_risk_zone(
    layer_id: UUID, request: Request, admin: MapManager, db: DatabaseDep
) -> Response:
    """Delete a risk zone (admin)."""
    await delete_row(db, request, admin, "risk_zones", layer_id, "Risk zone not found.")
    log.info("risk_zone_deleted", layer_id=str(layer_id), by=str(admin.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
# Bodies of water
# --------------------------------------------------------------------------- #
@router.post(
    "/bodies-of-water",
    response_model=BodyOfWaterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a body of water (admin)",
)
async def create_body_of_water(
    payload: BodyOfWaterCreate, admin: MapManager, db: DatabaseDep
) -> BodyOfWaterResponse:
    """Create a body of water; optional GeoJSON polygon (admin)."""
    # A new source is on: the response's is_active holds without reading it,
    # before migration 20261120090000 as after.
    row = await db.fetchrow(
        f"""
        insert into public.bodies_of_water
            (name, water_type, latitude, longitude, is_accessible, description, area_geom)
        values ($1, $2, $3, $4, $5, $6, extensions.ST_GeomFromGeoJSON($7)::geography)
        returning {_WATER_COLS}
        """,
        payload.name,
        payload.water_type,
        payload.latitude,
        payload.longitude,
        payload.is_accessible,
        payload.description,
        payload.area_geojson,
    )
    assert row is not None
    log.info("body_of_water_created", layer_id=str(row["id"]), by=str(admin.id))
    return BodyOfWaterResponse.model_validate(dict(row))


@router.patch(
    "/bodies-of-water/{layer_id}",
    response_model=BodyOfWaterResponse,
    summary="Update a body of water (admin)",
)
async def update_body_of_water(
    layer_id: UUID, payload: BodyOfWaterUpdate, request: Request, admin: MapManager, db: DatabaseDep
) -> BodyOfWaterResponse:
    """Patch a body of water (admin); ``is_active`` false switches it off (v1.12.43)."""
    fields = payload.model_dump(exclude_unset=True)
    try:
        updated = await change_row(
            db,
            request,
            admin,
            "bodies_of_water",
            layer_id,
            fields,
            returning=_WATER_COLS_ACTIVE,
            not_found="Body of water not found.",
        )
    except MigrationPendingError:
        # Before migration 20261120090000 every source is on: a change that
        # keeps it on goes through as before; switching one off waits.
        if fields.pop("is_active", True) is not True:
            raise
        updated = await change_row(
            db,
            request,
            admin,
            "bodies_of_water",
            layer_id,
            fields,
            returning=_WATER_COLS,
            not_found="Body of water not found.",
        )
    log.info("body_of_water_updated", layer_id=str(layer_id), by=str(admin.id))
    return BodyOfWaterResponse.model_validate(updated)


@router.delete(
    "/bodies-of-water/{layer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a body of water (admin)",
)
async def delete_body_of_water(
    layer_id: UUID, request: Request, admin: WaterDeleter, db: DatabaseDep
) -> Response:
    """Delete a body of water (admin)."""
    await delete_row(db, request, admin, "bodies_of_water", layer_id, "Body of water not found.")
    log.info("body_of_water_deleted", layer_id=str(layer_id), by=str(admin.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
# Underground cisterns
# --------------------------------------------------------------------------- #
@router.post(
    "/underground-cisterns",
    response_model=CisternResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an underground cistern (admin)",
)
async def create_cistern(
    payload: CisternCreate, admin: MapManager, db: DatabaseDep
) -> CisternResponse:
    """Create an underground cistern (admin)."""
    row = await db.fetchrow(
        f"""
        insert into public.underground_cisterns
            (name, code, latitude, longitude, capacity_liters, address, description, is_active)
        values ($1, $2, $3, $4, $5, $6, $7, $8)
        returning {CISTERN_COLS}
        """,
        payload.name,
        payload.code,
        payload.latitude,
        payload.longitude,
        payload.capacity_liters,
        payload.address,
        payload.description,
        payload.is_active,
    )
    assert row is not None
    log.info("cistern_created", layer_id=str(row["id"]), by=str(admin.id))
    return CisternResponse.model_validate(dict(row))


@router.patch(
    "/underground-cisterns/{layer_id}",
    response_model=CisternResponse,
    summary="Update an underground cistern (admin)",
)
async def update_cistern(
    layer_id: UUID, payload: CisternUpdate, request: Request, admin: MapManager, db: DatabaseDep
) -> CisternResponse:
    """Patch an underground cistern (admin)."""
    updated = await change_row(
        db,
        request,
        admin,
        "underground_cisterns",
        layer_id,
        payload.model_dump(exclude_unset=True),
        returning=CISTERN_COLS,
        not_found="Underground cistern not found.",
    )
    log.info("cistern_updated", layer_id=str(layer_id), by=str(admin.id))
    return CisternResponse.model_validate(updated)


@router.delete(
    "/underground-cisterns/{layer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an underground cistern (admin)",
)
async def delete_cistern(
    layer_id: UUID, request: Request, admin: WaterDeleter, db: DatabaseDep
) -> Response:
    """Delete an underground cistern (admin)."""
    await delete_row(
        db, request, admin, "underground_cisterns", layer_id, "Underground cistern not found."
    )
    log.info("cistern_deleted", layer_id=str(layer_id), by=str(admin.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
