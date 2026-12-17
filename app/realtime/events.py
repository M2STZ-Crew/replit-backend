"""Publish incident events to the WebSocket manager (Phase 10).

Status changes and dispatch updates fan out to the per-incident channel (clients
watching one incident) and to the relevant agency feeds (dashboards watching all
incidents for their agency, BFP<->Fire-Vol expanded two-way). Responder GPS fixes
fan out to the per-incident channel only.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.realtime.manager import manager
from app.schemas.incident import IncidentDetail
from app.services.practice import world_channel

_FIRE_AGENCIES = ("fire_volunteer", "bfp")


def _incident_agencies(detail: IncidentDetail) -> set[str]:
    """Agency channels relevant to an incident (BFP<->Fire-Vol expanded two-way)."""
    agencies: set[str] = set()
    for report in detail.reports:
        agencies.update(report.selected_agencies)
    if agencies & set(_FIRE_AGENCIES):
        agencies.update(_FIRE_AGENCIES)
    return agencies


async def broadcast_incident_event(detail: IncidentDetail, event_type: str) -> None:
    """Fan out an incident event to its incident channel and relevant agency feeds."""
    incident_id = str(detail.id)
    detail_json = detail.model_dump(mode="json")

    await manager.broadcast(
        f"incident:{incident_id}",
        {
            "type": event_type,
            "incident_id": incident_id,
            "status": detail.status,
            "incident": detail_json,
        },
    )

    feed: dict[str, Any] = {
        "type": "incident_feed",
        "event": event_type,
        "incident_id": incident_id,
        "designation": detail.designation,
        "status": detail.status,
        "alarm_level": detail.alarm_level,
        "under_control_at": (
            detail.under_control_at.isoformat() if detail.under_control_at else None
        ),
        "active_dispatch_count": detail.active_dispatch_count,
    }
    for agency in _incident_agencies(detail):
        await manager.broadcast(world_channel(f"agency:{agency}", detail.is_practice), feed)


async def broadcast_alarm_request(detail: dict[str, Any], event: str) -> None:
    """An alarm escalation request was asked, answered or taken back.

    To BFP's feed, so every open BFP queue (and the coordinator app's Queue)
    updates without a refresh, and to the incident's channel, so the asker's
    LIVE screen shows the answer. ``event`` is requested, approved, rejected,
    cancelled or deleted; ``request`` is the request as the API returns it.
    """
    message = {
        "type": "alarm_request",
        "event": event,
        "request_id": detail.get("id"),
        "incident_id": detail.get("area_id"),
        "status": detail.get("status"),
        "request": detail,
    }
    await manager.broadcast(
        world_channel("agency:bfp", bool(detail.get("is_practice"))), message
    )
    if detail.get("area_id"):
        await manager.broadcast(f"incident:{detail['area_id']}", message)


async def broadcast_responder_location(
    incident_id: UUID, responder_id: UUID, location: dict[str, Any]
) -> None:
    """Fan out one responder GPS fix to the incident channel (live map)."""
    await manager.broadcast(
        f"incident:{incident_id}",
        {
            "type": "responder_location",
            "incident_id": str(incident_id),
            "responder_id": str(responder_id),
            **location,
        },
    )

async def broadcast_roll_call(incident_id: UUID) -> None:
    """Tell screens watching an incident that its roll call or fire-out votes
    changed (v1.12.55), so they read GET /incidents/{id}/roll-call again. It
    carries no names or places: who may see those is that endpoint's to say."""
    await manager.broadcast(
        f"incident:{incident_id}",
        {"type": "roll_call", "incident_id": str(incident_id)},
    )


async def broadcast_field_request(item: dict[str, Any], event: str) -> None:
    """An on-scene request was sent or answered (v1.12.56).

    To the incident's channel, so the asker's screen shows the answer, and to
    the organisation's, so its Admins' Requests page updates without a refresh.
    ``event`` is sent, acknowledged or done; ``request`` is the request as the
    API returns it.
    """
    message = {
        "type": "field_request",
        "event": event,
        "request_id": item.get("id"),
        "incident_id": item.get("area_id"),
        "status": item.get("status"),
        "request": item,
    }
    if item.get("area_id"):
        await manager.broadcast(f"incident:{item['area_id']}", message)
    if item.get("organization_id"):
        await manager.broadcast(f"org:{item['organization_id']}", message)


async def broadcast_water_reading(incident_id: UUID, item: dict[str, Any]) -> None:
    """A unit recorded how much water a source had left (v1.12.56)."""
    await manager.broadcast(
        f"incident:{incident_id}",
        {"type": "water_reading", "incident_id": str(incident_id), "reading": item},
    )
