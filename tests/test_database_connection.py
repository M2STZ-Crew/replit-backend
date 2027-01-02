"""A server that lost its database, or started without it, finds it again
(v1.12.74, hermetic; tests/database has the same on a real one)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import asyncpg
import pytest

from app.db import session
from app.db.session import Database, DatabaseBusyError, DatabaseNotConfiguredError


@pytest.fixture
def tried(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """When a pool was made; ``fails`` of the first ones could not be."""
    clock = SimpleNamespace(now=0.0)
    made: list[float] = []

    async def create_pool(**kw: Any) -> Any:
        assert kw["timeout"] == session._WAIT_S
        made.append(clock.now)
        if len(made) <= 2:
            raise OSError("no route to host")
        return _Pool()

    async def sleep(seconds: float) -> None:
        clock.now += seconds

    monkeypatch.setattr(
        session, "get_settings",
        lambda: SimpleNamespace(
            database_configured=True, database_url="x", db_pool_min_size=1, db_pool_max_size=2,
            db_command_timeout=30,
        ),
    )
    monkeypatch.setattr(session.asyncpg, "create_pool", create_pool)
    monkeypatch.setattr(session.time, "monotonic", lambda: clock.now)
    monkeypatch.setattr(session.asyncio, "sleep", sleep)
    return made


class _Pool:
    busy = False
    refused = 0

    async def acquire(self, *, timeout: float) -> _Pool:  # noqa: ASYNC109
        assert 0 < timeout <= session._WAIT_S
        if self.busy:
            raise TimeoutError
        if self.refused:
            self.refused -= 1
            raise asyncpg.exceptions.TooManyConnectionsError("sorry, too many clients already")
        return self

    async def release(self, connection: Any) -> None:
        assert connection is self

    async def fetchval(self, query: str, *args: Any) -> int:
        return 1


async def test_it_goes_on_trying_until_the_database_is_there(tried: list[float]) -> None:
    db = Database()
    await db.connect()
    assert not db.is_connected
    await db.keep_trying()
    assert db.is_connected and tried == [0.0, 5.0, 10.0]


async def test_a_request_does_not_wait_for_the_next_try(tried: list[float]) -> None:
    db = Database()
    await db.connect()
    db._tried_at = float("-inf")
    with pytest.raises(DatabaseNotConfiguredError):
        await db.fetchval("select 1")
    db._tried_at = float("-inf")
    assert await db.fetchval("select 1") == 1


async def test_many_requests_at_once_are_one_try(tried: list[float]) -> None:
    db = Database()
    answers = await asyncio.gather(
        *(db.fetchval("select 1") for _ in range(20)), return_exceptions=True
    )
    assert all(isinstance(a, DatabaseNotConfiguredError) for a in answers)
    assert len(tried) == 1


async def test_without_a_free_connection_the_phone_is_told_to_come_back(
    tried: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_Pool, "busy", True)
    db = Database()
    db._pool = _Pool()  # type: ignore[assignment]
    with pytest.raises(DatabaseBusyError) as err:
        await db.fetchval("select 1")
    assert err.value.status_code == 503, "the app keeps the report and sends it again"


@pytest.mark.parametrize(("times", "comes_free"), [(3, True), (1000, False)])
async def test_a_connection_the_database_refuses_is_asked_for_again(
    tried: list[float], times: int, comes_free: bool
) -> None:
    """While all of the pool's are taken it makes another, and the database may say no."""
    db = Database()
    pool = _Pool()
    pool.refused = times
    db._pool = pool  # type: ignore[assignment]
    if comes_free:
        assert await db.fetchval("select 1") == 1
    else:
        with pytest.raises(DatabaseBusyError):
            await db.fetchval("select 1")
    assert session.time.monotonic() == pytest.approx(
        3 * session._REFUSED_S if comes_free else session._WAIT_S, abs=session._REFUSED_S
    )
