"""WebSocket real-time endpoint (Phase 10, Section 8/10).

Authenticates the Supabase access token on the upgrade (``/ws?token=<jwt>`` or an
``Authorization: Bearer`` header), then runs a subscribe / unsubscribe / ping /
location protocol over JSON text frames. Subscribable channels are bounded by the
same agency-visibility rules as the REST incident feed. A response_team member may
push GPS fixes ('location'), which are persisted and fanned out to the incident
channel. A periodic server ping keeps idle connections alive; the Admin console
answers each with one of its own, and one that stops answering is asleep: no fire
rings there, and the alarm doesn't count it as reached (v1.12.76).

Citizens connect too: ``map:areas`` is the live citizen map, one AreaSummary
per change (app/services/map_feed.py), open to every signed-in user; and
``track:<area_id>`` carries the sanitised TrackingSnapshot for Track It Live
(app/services/tracking.py), only to the citizen who reported that incident. A
citizen who has not verified a phone is refused at the upgrade, as on every
gated REST route.

An open line is looked at again every two minutes (v1.12.74): it ends when its
account was switched off, moved or signed out, or was opened on another phone. Most
of these close it at once (``manager.close_user``); this finds what they missed.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from pydantic import ValidationError

from app.api.deps import (
    ACCOUNTS_SQL,
    CURRENT_USER_SQL,
    email_gate_applies,
    phone_gate_applies,
)
from app.api.routes.incidents import after_responder_fix
from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.core.security import decode_access_token
from app.db.session import Database, database
from app.realtime.events import broadcast_responder_location
from app.realtime.manager import manager
from app.schemas.auth import AuthenticatedUser
from app.schemas.incident import ResponderLocationCreate
from app.services.incident import (
    can_respond,
    record_responder_location,
    visible_agencies,
)
from app.services.map_feed import MAP_CHANNEL
from app.services.one_device import (
    SignedInElsewhereError,
    SignInEndedError,
    assert_newest_session,
    newest_sessions,
)
from app.services.org_standing import FROZEN
from app.services.practice import (
    assert_same_kind_organization,
    is_same_kind,
    world_channel,
)
from app.services.tracking import can_track

log = get_logger(__name__)

router = APIRouter()

_HEARTBEAT_SECONDS = 30
_LOOKED_AT_EVERY_S = 120


async def authenticate_websocket(websocket: WebSocket) -> AuthenticatedUser | None:
    """Validate the access token (?token= or Authorization) and load the user, or None."""
    token = websocket.query_params.get("token")
    if not token:
        header = websocket.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            token = header[7:]
    if not token:
        return None
    try:
        claims = await decode_access_token(token, websocket.app.state.http_client)
    except Exception:
        return None
    sub = claims.get("sub")
    if not isinstance(sub, str):
        return None
    try:
        user_id = UUID(sub)
    except ValueError:
        return None
    session_id = claims.get("session_id")
    try:
        await assert_newest_session(database, user_id, session_id)
    except (SignedInElsewhereError, SignInEndedError):
        return None
    row = await database.fetchrow(CURRENT_USER_SQL, user_id)
    return None if row is None else _admitted({**row, "session_id": session_id})


def _admitted(row: Mapping[str, Any]) -> AuthenticatedUser | None:
    """The account, as every HTTP request reads it; None if it gets no socket."""
    profile = dict(row)
    # A deactivated account gets no socket, as it gets no HTTP request; nor does
    # one that asked to be deleted, or anyone of a suspended or revoked
    # organization (v1.12.51).
    if profile.pop("is_active", True) is False:
        return None
    if profile.pop("deletion_requested_at", None) is not None:
        return None
    if profile.pop("org_standing", "active") in FROZEN:
        return None
    return AuthenticatedUser.model_validate(profile)


def _rights(user: AuthenticatedUser) -> tuple[object, ...]:
    """What decides which channels an account may join."""
    return user.role, user.agency_type, user.primary_org_id, user.is_practice


async def look_at_open_lines(db: Database) -> int:
    """Close every line its account or its sign-in no longer allows."""
    lines = manager.lines()
    if not lines:
        return 0
    people = {user.id for user in lines.values()}
    accounts = {
        row["id"]: _admitted(row) for row in await db.fetch(ACCOUNTS_SQL, list(people))
    }
    newest = await newest_sessions(db, people)

    def may_stay(was: AuthenticatedUser) -> bool:
        now = accounts.get(was.id)
        if now is None or _rights(now) != _rights(was):
            return False
        return was.session_id is None or newest is None or newest.get(was.id) == was.session_id

    return await manager.close(
        [conn_id for conn_id, was in lines.items() if not may_stay(was)], "sign_in_changed"
    )


async def keep_looking_at_open_lines() -> None:
    while True:
        await asyncio.sleep(_LOOKED_AT_EVERY_S)
        try:
            await look_at_open_lines(database)
        except Exception:
            # Without the database nobody is sent away.
            log.warning("ws_lines_not_looked_at", exc_info=True)


async def _incident_visible(
    db: Database, incident_id: UUID, user: AuthenticatedUser
) -> bool:
    """True if the incident is visible to the user's agency (admin: always)."""
    agencies = visible_agencies(user)
    if agencies is None:
        return True
    if not agencies:
        return False
    visible = await db.fetchval(
        """
        select exists (
            select 1 from public.area_reports ar
            join public.reports r on r.id = ar.report_id
            where ar.area_id = $1
              and r.selected_agencies && $2::public.agency_type[]
        )
        """,
        incident_id,
        agencies,
    )
    return bool(visible)


def _heard_on(channel: str, user: AuthenticatedUser) -> str:
    """The channel as this account hears it: the shared feeds (the map, an
    agency's, the Admins') are one per kind, practice or real (v1.12.54)."""
    if channel == MAP_CHANNEL or channel.startswith(("agency:", "role:")):
        return world_channel(channel, user.is_practice)
    return channel


async def authorize_channel(user: AuthenticatedUser, channel: str, db: Database) -> bool:
    """Decide whether a user may subscribe to a channel."""
    if not await _may_join(user, channel, db):
        return False
    kind, _, ident = channel.partition(":")
    if kind in ("incident", "track"):
        # A fire of the other kind, practice or real (v1.12.54), is nobody's
        # to follow: not even an Admin's.
        try:
            area_id = UUID(ident)
        except ValueError:
            return False
        return await is_same_kind(db, area_id, user)
    if kind == "org":
        # An organization's own channel carries its requests: a testing Admin
        # hears testing organizations', every other Admin the real ones'
        # (v1.12.66).
        try:
            await assert_same_kind_organization(db, UUID(ident), user)
        except (ValueError, NotFoundError):
            return False
    return True


async def _may_join(user: AuthenticatedUser, channel: str, db: Database) -> bool:
    """The rules by role and agency, before the kind of fire."""
    if user.role == "admin":
        return True
    if channel == MAP_CHANNEL:
        # The live map is GET /areas as it changes: whoever may read one may
        # follow the other. (Citizens without a verified phone never get here:
        # the socket refuses them at the upgrade.)
        return True
    kind, _, ident = channel.partition(":")
    if not ident:
        return False
    if kind == "incident":
        try:
            incident_id = UUID(ident)
        except ValueError:
            return False
        return await _incident_visible(db, incident_id, user)
    if kind == "track":
        try:
            area_id = UUID(ident)
        except ValueError:
            return False
        return await can_track(db, user, area_id)
    if kind == "role":
        return ident == user.role
    if kind == "agency":
        return ident == user.agency_type
    if kind == "org":
        return user.primary_org_id is not None and str(user.primary_org_id) == ident
    return False


async def _heartbeat(conn_id: str, websocket: WebSocket) -> None:
    """Send a periodic ping so idle connections (and proxies) stay alive."""
    try:
        while True:
            await asyncio.sleep(_HEARTBEAT_SECONDS)
            manager.pinged(conn_id)
            await websocket.send_json({"type": "ping"})
    except Exception:
        return


async def _handle_location(conn_id: str, user: AuthenticatedUser, msg: dict[str, object]) -> None:
    """Persist and fan out a responder GPS fix received over the socket."""
    if not can_respond(user):
        await manager.send_personal(
            conn_id, {"type": "error", "message": "Only responders may stream location."}
        )
        return
    try:
        incident_id = UUID(str(msg.get("incident_id")))
    except (ValueError, TypeError):
        await manager.send_personal(
            conn_id, {"type": "error", "message": "Missing or invalid incident_id."}
        )
        return
    try:
        payload = ResponderLocationCreate.model_validate(msg)
    except ValidationError:
        await manager.send_personal(
            conn_id, {"type": "error", "message": "Invalid location payload."}
        )
        return
    recorded = await record_responder_location(database, incident_id, user.id, payload)
    if not recorded:
        await manager.send_personal(
            conn_id, {"type": "error", "message": "No active dispatch to this incident."}
        )
        return
    await broadcast_responder_location(
        incident_id,
        user.id,
        {
            "lat": payload.lat,
            "lng": payload.lng,
            "accuracy_m": payload.accuracy_m,
            "speed_mps": payload.speed_mps,
            "heading_deg": payload.heading_deg,
            "captured_at": payload.captured_at.isoformat(),
        },
    )
    arrived = await after_responder_fix(database, None, user, incident_id)
    await manager.send_personal(
        conn_id,
        {"type": "location_recorded", "incident_id": str(incident_id), "arrived": arrived},
    )


async def _dispatch_message(conn_id: str, user: AuthenticatedUser, raw: str) -> None:
    """Handle one inbound client frame (subscribe / unsubscribe / ping / location)."""
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError:
        await manager.send_personal(conn_id, {"type": "error", "message": "Invalid JSON."})
        return
    if not isinstance(msg, dict):
        await manager.send_personal(
            conn_id, {"type": "error", "message": "Expected a JSON object."}
        )
        return

    action = msg.get("action")
    if action == "ping":
        manager.answered(conn_id)
        await manager.send_personal(conn_id, {"type": "pong"})
        return
    if action == "location":
        await _handle_location(conn_id, user, msg)
        return
    if action in ("subscribe", "unsubscribe"):
        channel = msg.get("channel")
        if not isinstance(channel, str) or not channel:
            await manager.send_personal(
                conn_id, {"type": "error", "message": "Missing or invalid channel."}
            )
            return
        if action == "subscribe":
            if not await authorize_channel(user, channel, database):
                await manager.send_personal(
                    conn_id,
                    {
                        "type": "error",
                        "channel": channel,
                        "message": f"Not allowed to subscribe to {channel}.",
                    },
                )
                return
            # A shared fire feed (the map, an agency's) is one per kind: a
            # practice account hears the practice one.
            manager.subscribe(conn_id, _heard_on(channel, user))
            await manager.send_personal(conn_id, {"type": "subscribed", "channel": channel})
        else:
            manager.unsubscribe(conn_id, _heard_on(channel, user))
            await manager.send_personal(conn_id, {"type": "unsubscribed", "channel": channel})
        return

    await manager.send_personal(conn_id, {"type": "error", "message": "Unknown action."})


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """Authenticated real-time channel: subscribe to feeds + stream responder GPS."""
    user = await authenticate_websocket(websocket)
    if user is None:
        log.info("ws_auth_rejected")
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    if email_gate_applies(user):
        log.info("ws_email_not_verified", user_id=str(user.id))
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION, reason="email_not_verified"
        )
        return
    if phone_gate_applies(user):
        log.info("ws_phone_not_verified", user_id=str(user.id))
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION, reason="phone_not_verified"
        )
        return
    await websocket.accept()
    conn_id = manager.connect(websocket, user)
    await manager.send_personal(
        conn_id, {"type": "connected", "user_id": str(user.id), "role": user.role}
    )
    heartbeat_task = asyncio.create_task(_heartbeat(conn_id, websocket))
    try:
        while True:
            raw = await websocket.receive_text()
            if not manager.is_open(conn_id):
                break
            await _dispatch_message(conn_id, user, raw)
    except WebSocketDisconnect:
        pass
    finally:
        heartbeat_task.cancel()
        manager.disconnect(conn_id)