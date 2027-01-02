"""asyncpg connection pool and database access wrapper.

A single process-wide asyncpg pool against the Supabase Postgres (transaction
pooler). The backend connects as the privileged Postgres role, so queries bypass
RLS — application-layer RBAC plus the DB authority triggers are the enforcement
(see project memory: service_role/RLS model). Statement caching is disabled for
compatibility with the Supabase transaction pooler.

v1.12.74: a server that started while the database could not be reached never tried
again, and answered 503 until it was deployed anew. It now connects on the next
request and every few seconds until it has (:meth:`Database.keep_trying`); and no
request waits for a free connection longer than :data:`_WAIT_S`.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import asyncpg

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.logging import get_logger

log = get_logger(__name__)

# Seconds until a request without a free connection is told to come back, and
# until a connection that is being made counts as failed.
_WAIT_S = 10.0
# How soon a connection that the database would not make is asked for again.
_REFUSED_S = 0.25
# While there is no connection at all: how often it is tried by itself, and how
# often at most, however many requests come in.
_AGAIN_S = 5.0
_AT_MOST_EVERY_S = 2.0


class DatabaseNotConfiguredError(AppError):
    """Raised when a DB operation runs without an initialized pool (HTTP 503)."""

    status_code = 503
    error_code = "database_unavailable"


class DatabaseBusyError(AppError):
    """Every connection was taken, or none could be made, for too long (HTTP 503)."""

    status_code = 503
    error_code = "database_busy"


class Database:
    """Thin async wrapper around an asyncpg connection pool."""

    def __init__(self) -> None:
        self._pool: asyncpg.Pool | None = None
        self._connecting = asyncio.Lock()
        self._tried_at = float("-inf")

    @property
    def pool(self) -> asyncpg.Pool:
        """Return the live pool or raise if the DB has not connected."""
        if self._pool is None:
            raise DatabaseNotConfiguredError(
                "Database pool is not initialized (DATABASE_URL missing or unreachable)."
            )
        return self._pool

    @property
    def is_connected(self) -> bool:
        """True once a pool has been created."""
        return self._pool is not None

    async def connect(self) -> None:
        """Create the asyncpg pool. No-op if DATABASE_URL is unset; resilient to errors."""
        if not get_settings().database_configured:
            log.warning(
                "database_not_configured", detail="DATABASE_URL is empty; DB features disabled"
            )
            return
        await self._connect()

    async def keep_trying(self) -> None:
        """Connect as soon as the database can be reached; done once it could."""
        while self._pool is None and get_settings().database_configured:
            await asyncio.sleep(_AGAIN_S)
            await self._connect()

    async def _connect(self) -> None:
        """One try at a time: whoever waited for it has its outcome too."""
        async with self._connecting:
            if self._pool is None and time.monotonic() - self._tried_at >= _AT_MOST_EVERY_S:
                await self._make_pool()
                self._tried_at = time.monotonic()

    async def _make_pool(self) -> None:
        settings = get_settings()
        try:
            self._pool = await asyncpg.create_pool(
                dsn=settings.database_url,
                min_size=settings.db_pool_min_size,
                max_size=settings.db_pool_max_size,
                command_timeout=settings.db_command_timeout,
                timeout=_WAIT_S,
                statement_cache_size=0,  # required for the Supabase transaction pooler
                ssl="require",
                server_settings={
                    "search_path": "public,extensions",
                    "application_name": "replit_backend",
                },
            )
            log.info(
                "database_pool_connected",
                min_size=settings.db_pool_min_size,
                max_size=settings.db_pool_max_size,
            )
        except Exception:
            self._pool = None
            log.error("database_pool_connect_failed", exc_info=True)

    async def disconnect(self) -> None:
        """Close the pool if open."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
            log.info("database_pool_closed")

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[asyncpg.Connection]:
        """Acquire a pooled connection as an async context manager."""
        if self._pool is None and get_settings().database_configured:
            await self._connect()
        pool = self.pool
        connection = await self._free(pool)
        try:
            yield connection
        finally:
            await pool.release(connection)

    async def _free(self, pool: asyncpg.Pool) -> Any:
        """A connection nobody uses. The pool makes a new one while all are taken; when
        the database refuses it, one of the others may be free a moment later."""
        until = time.monotonic() + _WAIT_S
        while True:
            try:
                return await pool.acquire(timeout=until - time.monotonic())
            except (OSError, asyncpg.PostgresError) as exc:  # a TimeoutError is an OSError
                if isinstance(exc, TimeoutError) or time.monotonic() + _REFUSED_S >= until:
                    log.error("database_connection_waited_too_long", reason=repr(exc))
                    raise DatabaseBusyError("RepLiT is very busy. Try again in a moment.") from exc
            await asyncio.sleep(_REFUSED_S)

    async def fetch(self, query: str, *args: Any) -> list[asyncpg.Record]:
        """Run a query and return all rows."""
        async with self.acquire() as connection:
            rows: list[asyncpg.Record] = await connection.fetch(query, *args)
            return rows

    async def fetchrow(self, query: str, *args: Any) -> asyncpg.Record | None:
        """Run a query and return the first row, or None."""
        async with self.acquire() as connection:
            return await connection.fetchrow(query, *args)

    async def fetchval(self, query: str, *args: Any) -> Any:
        """Run a query and return the first column of the first row."""
        async with self.acquire() as connection:
            return await connection.fetchval(query, *args)

    async def execute(self, query: str, *args: Any) -> str:
        """Execute a statement and return its status tag."""
        async with self.acquire() as connection:
            status_tag: str = await connection.execute(query, *args)
            return status_tag

    async def healthcheck(self) -> bool:
        """Return True if a trivial `select 1` succeeds."""
        try:
            return bool(await self.fetchval("select 1") == 1)
        except Exception:
            log.warning("database_healthcheck_failed", exc_info=True)
            return False


# Process-wide singleton, connected/disconnected by the app lifespan.
database = Database()