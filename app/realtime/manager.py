"""In-process WebSocket connection manager (Phase 10, Section 8/10).

Tracks active WebSocket connections and their channel subscriptions, and fans out
messages to every connection subscribed to a channel. Single-process only: with
multiple Uvicorn workers each worker holds its own registry (a Redis/pub-sub
backplane is deferred to Phase 17). Channels: ``incident:<uuid>``, ``org:<uuid>``,
``role:<role>``, ``agency:<agency>``.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Iterable
from typing import Any
from uuid import UUID, uuid4

from fastapi import WebSocket

from app.core.logging import get_logger
from app.schemas.auth import AuthenticatedUser

log = get_logger(__name__)

# How long whoever closes a line waits for it. One to a phone that is gone takes
# most of a minute to end.
_CLOSES_WITHIN_S = 1.0

# Pings in a row that an Admin console may leave unanswered before it counts as
# asleep. One can get lost; a page that its browser has put to sleep answers none,
# though the browser keeps its line open. (A computer that is gone answers not even
# the web server's own pings, which end its line within a minute.)
_ASLEEP_AFTER = 2


class ConnectionManager:
    """Registry of live WebSocket connections and their channel subscriptions."""

    def __init__(self) -> None:
        self._connections: dict[str, WebSocket] = {}
        self._users: dict[str, AuthenticatedUser] = {}
        self._channel_members: defaultdict[str, set[str]] = defaultdict(set)
        self._subscriptions: defaultdict[str, set[str]] = defaultdict(set)
        self._closing: set[asyncio.Task[None]] = set()
        # Pings left unanswered, of the lines that answer them.
        self._unanswered: dict[str, int] = {}

    def connect(self, websocket: WebSocket, user: AuthenticatedUser) -> str:
        """Register an accepted connection; return its connection id."""
        conn_id = uuid4().hex
        self._connections[conn_id] = websocket
        self._users[conn_id] = user
        log.info("ws_connected", conn_id=conn_id, user_id=str(user.id), role=user.role)
        return conn_id

    def disconnect(self, conn_id: str) -> None:
        """Remove a connection and all of its subscriptions."""
        for channel in self._subscriptions.pop(conn_id, set()):
            members = self._channel_members.get(channel)
            if members is not None:
                members.discard(conn_id)
                if not members:
                    del self._channel_members[channel]
        self._connections.pop(conn_id, None)
        self._users.pop(conn_id, None)
        self._unanswered.pop(conn_id, None)
        log.info("ws_disconnected", conn_id=conn_id)

    def is_open(self, conn_id: str) -> bool:
        """False from the moment a line is closed, though its end may take a while."""
        return conn_id in self._connections

    def lines(self) -> dict[str, AuthenticatedUser]:
        """Every open line and whose it is, as of when it was opened."""
        return dict(self._users)

    def answered(self, conn_id: str) -> None:
        """Its other end is awake. The Admin console answers every ping since
        v1.12.76; an older page and the app answer none, and count as awake."""
        if self.is_open(conn_id):
            self._unanswered[conn_id] = 0

    def pinged(self, conn_id: str) -> None:
        """One more ping goes out to it."""
        if conn_id in self._unanswered:
            self._unanswered[conn_id] += 1
            if self._unanswered[conn_id] == _ASLEEP_AFTER:
                log.info("ws_asleep", conn_id=conn_id)

    def is_awake(self, conn_id: str) -> bool:
        """False once it has left several pings in a row unanswered."""
        return self._unanswered.get(conn_id, 0) < _ASLEEP_AFTER

    def subscribe(self, conn_id: str, channel: str) -> None:
        """Add a connection to a channel."""
        if not self.is_open(conn_id):
            return
        self._channel_members[channel].add(conn_id)
        self._subscriptions[conn_id].add(channel)

    def unsubscribe(self, conn_id: str, channel: str) -> None:
        """Remove a connection from a channel."""
        self._subscriptions[conn_id].discard(channel)
        members = self._channel_members.get(channel)
        if members is not None:
            members.discard(conn_id)
            if not members:
                del self._channel_members[channel]

    async def send_personal(self, conn_id: str, message: dict[str, Any]) -> None:
        """Send a JSON message to one connection (no-op if it vanished)."""
        websocket = self._connections.get(conn_id)
        if websocket is not None:
            await websocket.send_json(message)

    async def broadcast(self, channel: str, message: dict[str, Any]) -> int:
        """Send a JSON message to every connection on a channel; return how many got it."""
        sent = 0
        for conn_id in list(self._channel_members.get(channel, set())):
            websocket = self._connections.get(conn_id)
            if websocket is None:
                continue
            try:
                await websocket.send_json(message)
                sent += 1
            except Exception:
                self.disconnect(conn_id)
        return sent

    async def close_organization(self, org_id: UUID) -> int:
        """Drop every open line of one organization's people (it was frozen)."""
        theirs = [c for c, u in self._users.items() if u.primary_org_id == org_id]
        return await self.close(theirs, "organization_frozen")

    async def close_user(self, user_id: UUID) -> int:
        """Drop one person's open lines: switched off, moved or signed out. Whoever
        may still have one opens it again, and is looked at anew (v1.12.74)."""
        theirs = [c for c, u in self._users.items() if u.id == user_id]
        return await self.close(theirs, "sign_in_changed")

    async def close(self, conn_ids: Iterable[str], reason: str) -> int:
        """Drop these lines; return how many there were."""

        async def hang_up(conn_id: str, websocket: WebSocket) -> None:
            try:
                await websocket.close(code=1008, reason=reason)
            except Exception:
                log.info("ws_close_failed", conn_id=conn_id)

        ending = set()
        for conn_id in conn_ids:
            websocket = self._connections.get(conn_id)
            if websocket is None:
                continue
            # Off its channels first, so nothing more reaches it whatever the close does.
            self.disconnect(conn_id)
            task = asyncio.create_task(hang_up(conn_id, websocket))
            ending.add(task)
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)
        if ending:
            log.info("ws_lines_closed", lines=len(ending), reason=reason)
            await asyncio.wait(ending, timeout=_CLOSES_WITHIN_S)
        return len(ending)

    def admins(self) -> list[AuthenticatedUser]:
        """Every Admin with an open console that is awake, once each: a new fire
        rings there."""
        awake = (u for c, u in self._users.items() if u.role == "admin" and self.is_awake(c))
        return list({u.id: u for u in awake}.values())

    def channel_size(self, channel: str) -> int:
        """Number of connections currently subscribed to a channel."""
        return len(self._channel_members.get(channel, set()))


# Module-level singleton shared by the WS endpoint and (Part 2) the REST mutations.
manager = ConnectionManager()