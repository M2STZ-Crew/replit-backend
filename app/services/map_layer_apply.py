"""Apply an approved map_layer_update_request to its target layer (Phase 12, Section 6).

The proposed_data is validated against the layer's own create/update schema, then a
generic INSERT/UPDATE is built (handling enum casts and GeoJSON geometry). DELETE
removes the target row. Raises BadRequestError on invalid proposals.

``change_row`` and ``delete_row`` are also what an Admin's own edits go through
(map_layers_admin). Both write what was there into the audit log (v1.12.74).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import asyncpg
from fastapi import Request
from pydantic import BaseModel, ValidationError

from app.core.exceptions import (
    BadRequestError,
    ForbiddenError,
    MigrationPendingError,
    NotFoundError,
)
from app.core.logging import get_logger
from app.db.session import Database
from app.schemas.auth import AuthenticatedUser
from app.schemas.equipment import EquipmentCreate, EquipmentUpdate
from app.schemas.map_layer import (
    BodyOfWaterCreate,
    BodyOfWaterUpdate,
    CisternCreate,
    CisternUpdate,
    EvacuationSiteCreate,
    EvacuationSiteUpdate,
    HydrantCreate,
    HydrantUpdate,
    RiskZoneCreate,
    RiskZoneUpdate,
)
from app.services.access import admin_access
from app.services.audit import record_audit
from app.services.place_names import find_barangay

log = get_logger(__name__)


@dataclass(frozen=True)
class LayerSpec:
    """Per-layer mapping: target table, validation models, enum-cast columns."""

    table: str
    create_model: type[BaseModel]
    update_model: type[BaseModel]
    enum_casts: dict[str, str]


LAYER_SPECS: dict[str, LayerSpec] = {
    "hydrant": LayerSpec("hydrants", HydrantCreate, HydrantUpdate, {}),
    "evacuation_site": LayerSpec(
        "evacuation_sites", EvacuationSiteCreate, EvacuationSiteUpdate, {}
    ),
    "risk_zone": LayerSpec(
        "risk_zones", RiskZoneCreate, RiskZoneUpdate, {"risk_level": "public.risk_level"}
    ),
    "bodies_of_water": LayerSpec(
        "bodies_of_water", BodyOfWaterCreate, BodyOfWaterUpdate, {}
    ),
    "underground_cistern": LayerSpec("underground_cisterns", CisternCreate, CisternUpdate, {}),
    "equipment": LayerSpec(
        "equipment", EquipmentCreate, EquipmentUpdate, {"status": "public.equipment_status"}
    ),
}


def _column_sql(
    key: str, params: list[Any], value: Any, enum_casts: dict[str, str]
) -> tuple[str, str]:
    """Return (column, placeholder) for one field, appending its value to params."""
    if key == "area_geojson":
        params.append(value)
        return "area_geom", f"extensions.ST_GeomFromGeoJSON(${len(params)})::geography"
    params.append(value)
    if key in enum_casts:
        return key, f"${len(params)}::{enum_casts[key]}"
    return key, f"${len(params)}"


async def _do_create(
    conn: Any, request: Request, admin: AuthenticatedUser, spec: LayerSpec, data: dict[str, Any]
) -> UUID:
    """Insert a new layer row from validated data; return its id."""
    cols: list[str] = []
    placeholders: list[str] = []
    params: list[Any] = []
    for key, value in data.items():
        col, ph = _column_sql(key, params, value, spec.enum_casts)
        cols.append(col)
        placeholders.append(ph)
    try:
        kept = await conn.fetchval(
            f"insert into public.{spec.table} ({', '.join(cols)}) "
            f"values ({', '.join(placeholders)}) returning to_jsonb({spec.table})::text",
            *params,
        )
    except asyncpg.exceptions.UndefinedColumnError as exc:
        raise MigrationPendingError() from exc
    row = json.loads(kept)
    new_id = UUID(str(row["id"]))
    await record_audit(
        conn,
        request,
        admin,
        action="map_layer.create",
        entity_type="map_layer",
        entity_id=new_id,
        after_state=row,
        metadata=_what(spec.table, row),
    )
    return new_id


def _what(table: str, row: dict[str, Any]) -> dict[str, Any]:
    """Which one it is, for whoever reads the audit log."""
    return {"table": table, "name": row.get("name") or row.get("code") or row.get("barangay")}


async def change_row(
    db: Database,
    request: Request,
    admin: AuthenticatedUser,
    table: str,
    row_id: UUID,
    fields: dict[str, Any],
    *,
    returning: str = "id",
    enum_casts: dict[str, str] | None = None,
    not_found: str = "Target record not found.",
) -> dict[str, Any]:
    """Change some fields of one row and answer ``returning``."""
    async with db.acquire() as conn, conn.transaction():
        return await _change(
            conn,
            request,
            admin,
            table,
            row_id,
            fields,
            returning=returning,
            enum_casts=enum_casts,
            not_found=not_found,
        )


async def _change(
    conn: Any,
    request: Request,
    admin: AuthenticatedUser,
    table: str,
    row_id: UUID,
    fields: dict[str, Any],
    *,
    returning: str = "id",
    enum_casts: dict[str, str] | None = None,
    not_found: str = "Target record not found.",
) -> dict[str, Any]:
    """A column the database does not have yet (switching water off before migration
    20261120090000) is a 409."""
    if not fields:
        raise BadRequestError("No fields provided to update.")
    set_parts: list[str] = []
    params: list[Any] = [row_id]
    for key, value in fields.items():
        if key == "area_geojson" and value is None:
            set_parts.append("area_geom = null")
            continue
        col, ph = _column_sql(key, params, value, enum_casts or {})
        set_parts.append(f"{col} = {ph}")
    try:
        kept = await conn.fetchval(
            f"select to_jsonb(t)::text from public.{table} t where t.id = $1 for update",
            row_id,
        )
        if kept is None:
            raise NotFoundError(not_found)
        changed = dict(
            await conn.fetchrow(
                f"update public.{table} set {', '.join(set_parts)} where id = $1 "
                f"returning to_jsonb({table})::text as whole_row, {returning}",
                *params,
            )
        )
    except asyncpg.exceptions.UndefinedColumnError as exc:
        log.warning("map_update_waits_for_migration", table=table, error=str(exc))
        raise MigrationPendingError() from exc
    before, after = json.loads(kept), json.loads(changed.pop("whole_row"))
    other = [k for k in after if k != "updated_at" and after[k] != before.get(k)]
    await record_audit(
        conn,
        request,
        admin,
        action="map_layer.update",
        entity_type="map_layer",
        entity_id=row_id,
        before_state={k: before.get(k) for k in other},
        after_state={k: after[k] for k in other},
        metadata=_what(table, before),
    )
    return changed


async def delete_row(
    db: Database,
    request: Request,
    admin: AuthenticatedUser,
    table: str,
    row_id: UUID,
    not_found: str = "Target record not found.",
) -> None:
    """Delete one row for good. All of it goes into the audit log, so that it can be
    put back, and what stands on the map only its own city's Admins and the central
    hub delete."""
    async with db.acquire() as conn, conn.transaction():
        await _delete(conn, request, admin, table, row_id, not_found)


async def _delete(
    conn: Any,
    request: Request,
    admin: AuthenticatedUser,
    table: str,
    row_id: UUID,
    not_found: str = "Target record not found.",
) -> None:
    kept = await conn.fetchval(
        f"delete from public.{table} t where t.id = $1 returning to_jsonb(t)::text", row_id
    )
    if kept is None:
        raise NotFoundError(not_found)
    row = json.loads(kept)
    await _ensure_own_city(conn, admin, row)
    await record_audit(
        conn,
        request,
        admin,
        action="map_layer.delete",
        entity_type="map_layer",
        entity_id=row_id,
        before_state=row,
        metadata=_what(table, row),
    )


async def _ensure_own_city(conn: Any, admin: AuthenticatedUser, row: dict[str, Any]) -> None:
    lat = row.get("latitude", row.get("centroid_lat"))
    lng = row.get("longitude", row.get("centroid_lng"))
    access = admin_access(admin)
    if lat is None or lng is None or (access is not None and access.governs_all):
        return
    barangay = await find_barangay(conn, float(lat), float(lng))
    if barangay is None or barangay.city != admin.org_city:
        where = f"This is in {barangay.city}" if barangay else "This is outside Metro Manila"
        raise ForbiddenError(
            f"{where}. Only Admins of its own city and the central hub can delete it.",
            error_code="another_city",
        )


async def apply_map_layer_request(
    conn: Any,
    request: Request,
    admin: AuthenticatedUser,
    layer_type: str,
    operation: str,
    target_id: UUID | None,
    proposed_data: dict[str, Any],
) -> UUID:
    """Apply an approved request to its target layer, in the transaction that approves
    it; return the affected row id."""
    spec = LAYER_SPECS.get(layer_type)
    if spec is None:
        raise BadRequestError(f"Unsupported layer type: {layer_type}.")

    if operation == "delete":
        if target_id is None:
            raise BadRequestError("A delete request requires target_id.")
        await _delete(conn, request, admin, spec.table, target_id)
        return target_id

    if operation == "create":
        try:
            model = spec.create_model.model_validate(proposed_data)
        except ValidationError as exc:
            raise BadRequestError(f"Invalid proposed_data for create: {exc}") from exc
        return await _do_create(conn, request, admin, spec, model.model_dump())

    if operation == "update":
        if target_id is None:
            raise BadRequestError("An update request requires target_id.")
        try:
            model = spec.update_model.model_validate(proposed_data)
        except ValidationError as exc:
            raise BadRequestError(f"Invalid proposed_data for update: {exc}") from exc
        await _change(
            conn,
            request,
            admin,
            spec.table,
            target_id,
            model.model_dump(exclude_unset=True),
            enum_casts=spec.enum_casts,
        )
        return target_id

    raise BadRequestError(f"Unsupported operation: {operation}.")