"""Map-layer update request workflow endpoints (Phase 12, Section 6).

Sub-admins propose create/update/delete changes to map layers or equipment; admins
approve (which applies the change) or reject. proposed_data is jsonb (no codec, so
dumped/loaded explicitly).

Who answers (v1.12.75): the fire Admins of the Coordinator's own city, who know the
place, and the central hub. Until then every fire Admin of Metro Manila had every
proposal in their list.

What a testing Coordinator proposes is a testing Admin's to answer, and nobody
else sees it (v1.12.66). Approving it changes nothing on the map: that is one
for everybody.
"""

from __future__ import annotations

import json
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, status

from app.api.deps import CurrentUser, DatabaseDep, MapRequestReviewer, StaffUser
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.schemas.auth import AuthenticatedUser
from app.schemas.map_layer_request import (
    MapLayerRequestCreate,
    MapLayerRequestResponse,
    MapLayerReviewRequest,
)
from app.services.access import FIRE_AGENCIES, admin_access
from app.services.alert_reach import city_sql
from app.services.map_layer_apply import apply_map_layer_request
from app.services.map_request_notify import tell_requester
from app.services.practice import asked_by_kind_sql

log = get_logger(__name__)

# The water layers fire coordinators manage (v1.12.43).
_WATER_LAYERS = frozenset({"hydrant", "bodies_of_water", "underground_cistern"})

_MOST_LISTED = 500

router = APIRouter(prefix="/map-layer-requests", tags=["map-layer-requests"])

_COLS = (
    "id, requested_by, organization_id, layer_type::text as layer_type, "
    "operation::text as operation, target_id, proposed_data, reason, "
    "status::text as status, reviewed_by, reviewed_at, review_notes, applied_at, "
    "created_at, updated_at, "
    # Who asked, for the Admin deciding (v1.12.43).
    "(select u.full_name from public.users u where u.id = requested_by) "
    "as requested_by_name, "
    "(select o.name from public.organizations o where o.id = organization_id) "
    "as organization_name"
)


def _row_to_dict(row: Any) -> dict[str, Any]:
    """Normalize a request row: parse the jsonb proposed_data into a dict."""
    data = dict(row)
    pd = data.get("proposed_data")
    data["proposed_data"] = json.loads(pd) if isinstance(pd, str) else (pd or {})
    return data


@router.post(
    "",
    response_model=MapLayerRequestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a map-layer update request (sub-admin)",
)
async def submit_request(
    payload: MapLayerRequestCreate, user: StaffUser, db: DatabaseDep
) -> MapLayerRequestResponse:
    """Submit a pending map-layer/equipment change request (sub-admin)."""
    if user.role != "sub_admin":
        raise ForbiddenError("Only a sub-admin may submit map-layer update requests.")
    if payload.layer_type == "equipment":
        # Anybody's could be named here, and it is no map layer: an organization
        # changes its own directly (routes/equipment.py).
        raise ForbiddenError("You change your organization's equipment without a request.")
    # Water resources are added, changed and switched off by fire coordinators
    # (v1.12.43, 19 Nov 2026: Fire Volunteer and BFP coordinators).
    if payload.layer_type in _WATER_LAYERS and user.agency_type not in FIRE_AGENCIES:
        raise ForbiddenError(
            "Water resources are proposed by Fire Volunteer and BFP coordinators.",
            error_code="not_fire_coordinator",
        )
    operation, proposed = payload.operation, payload.proposed_data
    if payload.layer_type in _WATER_LAYERS and operation == "delete":
        # A coordinator switches a source off; it stays on record (19 Nov 2026).
        operation, proposed = "update", {"is_active": False}
    row = await db.fetchrow(
        f"""
        insert into public.map_layer_update_requests
            (requested_by, organization_id, layer_type, operation, target_id,
             proposed_data, reason)
        values ($1, $2, $3::public.map_layer_type, $4::public.map_layer_operation,
                $5, $6::jsonb, $7)
        returning {_COLS}
        """,
        user.id,
        user.primary_org_id,
        payload.layer_type,
        operation,
        payload.target_id,
        json.dumps(proposed),
        payload.reason,
    )
    assert row is not None
    log.info("map_layer_request_submitted", request_id=str(row["id"]), by=str(user.id))
    return MapLayerRequestResponse.model_validate(_row_to_dict(row))


@router.get(
    "/mine",
    response_model=list[MapLayerRequestResponse],
    summary="List my map-layer update requests",
)
async def my_requests(
    user: CurrentUser, db: DatabaseDep
) -> list[MapLayerRequestResponse]:
    """List the caller's own map-layer update requests."""
    rows = await db.fetch(
        f"select {_COLS} from public.map_layer_update_requests "
        "where requested_by = $1 order by created_at desc",
        user.id,
    )
    return [MapLayerRequestResponse.model_validate(_row_to_dict(r)) for r in rows]


def _theirs(admin: AuthenticatedUser, first: int) -> tuple[str, list[Any]]:
    """SQL predicate for the proposals this Admin answers, and its arguments, numbered
    from ``first``: all of them for the central hub, else those of their own
    organization and their city's."""
    access = admin_access(admin)
    if access is not None and access.governs_all:
        return "true", []
    return (
        f"(organization_id = ${first} or organization_id in "
        f"(select o.id from public.organizations o where {city_sql('o')} = ${first + 1}))",
        [admin.primary_org_id, admin.org_city],
    )


@router.get(
    "",
    response_model=list[MapLayerRequestResponse],
    summary="List map-layer update requests (admin)",
)
async def list_requests(
    admin: MapRequestReviewer,
    db: DatabaseDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> list[MapLayerRequestResponse]:
    """The newest map-layer update requests this Admin answers, optionally of one status."""
    theirs, args = _theirs(admin, 2)
    rows = await db.fetch(
        f"select {_COLS} from public.map_layer_update_requests "
        "where ($1::text is null or status::text = $1) "
        f"and {asked_by_kind_sql(admin.is_practice, 'requested_by')} and {theirs} "
        f"order by created_at desc limit {_MOST_LISTED}",
        status_filter,
        *args,
    )
    return [MapLayerRequestResponse.model_validate(_row_to_dict(r)) for r in rows]


@router.post(
    "/{request_id}/approve",
    response_model=MapLayerRequestResponse,
    summary="Approve a request (admin) — applies the change",
)
async def approve_request(
    request_id: UUID,
    payload: MapLayerReviewRequest,
    request: Request,
    admin: MapRequestReviewer,
    db: DatabaseDep,
) -> MapLayerRequestResponse:
    """Approve a pending request and apply the proposed change to the target layer.

    A testing Admin's yes is only an answer: the Coordinator reads it, and the
    map stays as it is."""
    theirs, args = _theirs(admin, 2)
    async with db.acquire() as conn, conn.transaction():
        # Held until it is answered: of two Admins at once, the second finds it
        # reviewed. Both made their hydrant until v1.12.75.
        req = await conn.fetchrow(
            f"""
            select layer_type::text as layer_type, operation::text as operation,
                   target_id, proposed_data, status::text as status
            from public.map_layer_update_requests
            where id = $1 and {asked_by_kind_sql(admin.is_practice, "requested_by")}
              and {theirs}
              for update
            """,
            request_id,
            *args,
        )
        if req is None:
            raise NotFoundError("Request not found.")
        if req["status"] != "pending":
            raise ConflictError("This request has already been reviewed.")

        affected = None
        if not admin.is_practice:
            pd = req["proposed_data"]
            proposed = json.loads(pd) if isinstance(pd, str) else (pd or {})
            affected = await apply_map_layer_request(
                conn, request, admin, req["layer_type"], req["operation"], req["target_id"],
                proposed,
            )

        row = await conn.fetchrow(
            f"""
            update public.map_layer_update_requests
               set status = 'approved', applied_at = {"null" if admin.is_practice else "now()"},
                   reviewed_by = $2, reviewed_at = now(), review_notes = $3
             where id = $1
            returning {_COLS}
            """,
            request_id,
            admin.id,
            payload.notes,
        )
    assert row is not None
    log.info(
        "map_layer_request_approved",
        request_id=str(request_id),
        affected_id=str(affected),
        by=str(admin.id),
    )
    decided = _row_to_dict(row)
    await tell_requester(db, decided, approved=True)
    return MapLayerRequestResponse.model_validate(decided)


@router.post(
    "/{request_id}/reject",
    response_model=MapLayerRequestResponse,
    summary="Reject a request (admin)",
)
async def reject_request(
    request_id: UUID, payload: MapLayerReviewRequest, admin: MapRequestReviewer, db: DatabaseDep
) -> MapLayerRequestResponse:
    """Reject a pending map-layer update request (admin)."""
    theirs, args = _theirs(admin, 4)
    row = await db.fetchrow(
        f"""
        update public.map_layer_update_requests
           set status = 'rejected', reviewed_by = $2, reviewed_at = now(),
               review_notes = $3
         where id = $1 and status = 'pending'
           and {asked_by_kind_sql(admin.is_practice, "requested_by")} and {theirs}
        returning {_COLS}
        """,
        request_id,
        admin.id,
        payload.notes,
        *args,
    )
    if row is None:
        raise NotFoundError("No pending request found for that id.")
    log.info("map_layer_request_rejected", request_id=str(request_id), by=str(admin.id))
    decided = _row_to_dict(row)
    await tell_requester(db, decided, approved=False)
    return MapLayerRequestResponse.model_validate(decided)