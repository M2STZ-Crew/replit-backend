"""RepLiT's own app on a real database (v1.12.74).

What two people do in the same moment, what is left when something stops halfway,
and what a query finds: a pretend database answers none of it. Each test here has a
database of its own, made from supabase/migrations with the people of world.py.

They are left out unless TEST_DATABASE_URL names a PostGIS server on this machine:

    docker run -d -p 127.0.0.1:55432:5432 -e POSTGRES_PASSWORD=tests postgis/postgis:17-3.5
    TEST_DATABASE_URL=postgresql://postgres:tests@127.0.0.1:55432/postgres pytest tests/database

GitHub runs them for every pull request (.github/workflows/tests.yml). Google,
Supabase and the internet are stood in for; nothing leaves this machine.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
import pytest

from app.api.deps import get_email_client, get_semaphore_client, get_storage_client
from app.api.routes import reports
from app.core.config import get_settings
from app.db import session
from app.integrations import fcm
from app.main import app
from app.services import citizen_phones, incident_notify, report_intake
from tests.database.world import SECRET, SignIns, World, settle

SERVER = os.environ.get("TEST_DATABASE_URL", "")
# Every test drops and makes databases: never anywhere but on this machine.
assert not SERVER or urlsplit(SERVER).hostname in ("localhost", "127.0.0.1")
MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
STUBS = Path(__file__).with_name("supabase.sql")
_TEMPLATE = f"replit_tests_{os.getpid()}"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if SERVER:
        return
    skip = pytest.mark.skip(reason="needs TEST_DATABASE_URL, a PostGIS server on this machine")
    for item in items:
        if Path(__file__).parent in item.path.parents:
            item.add_marker(skip)


def _url(database: str) -> str:
    return urlunsplit(urlsplit(SERVER)._replace(path=f"/{database}"))


@asynccontextmanager
async def _alone() -> AsyncIterator[asyncpg.Connection]:
    """The server to ourselves, for what its databases share. The lock is one of the
    database that the server's address names, so every run asks for the same."""
    server = await asyncpg.connect(SERVER, ssl=False)
    try:
        await server.execute("select pg_advisory_lock(7291)")
        yield server
    finally:
        await server.close()


async def _server(*statements: str) -> None:
    async with _alone() as server:
        for statement in statements:
            await server.execute(statement)


async def _new(name: str, like: str = "template1") -> None:
    await _server(
        f"drop database if exists {name} with (force)", f"create database {name} template {like}"
    )


@pytest.fixture(scope="session")
def _template() -> Iterator[str]:
    """The database as the migrations make it, with everyone in it."""

    async def make() -> None:
        await _new(_TEMPLATE)
        db = await asyncpg.connect(_url(_TEMPLATE), ssl=False)
        try:
            async with _alone():
                await db.execute(STUBS.read_text("utf-8"))
            for file in sorted(MIGRATIONS.glob("*.sql")):
                try:
                    await db.execute(file.read_text("utf-8"))
                except Exception as exc:
                    raise RuntimeError(f"{file.name}: {exc}") from exc
            await settle(db)
        finally:
            await db.close()

    asyncio.run(make())
    yield _TEMPLATE
    asyncio.run(_server(f"drop database if exists {_TEMPLATE} with (force)"))


@pytest.fixture
async def world(_template: str, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[World]:
    name = f"{_template}_one"
    await _new(name, _template)
    settings = get_settings()
    monkeypatch.setattr(settings, "database_url", _url(name))
    monkeypatch.setattr(settings, "supabase_jwt_secret", SECRET)
    monkeypatch.setattr(settings, "supabase_url", "http://supabase.test")
    make_pool = asyncpg.create_pool
    monkeypatch.setattr(
        session.asyncpg, "create_pool", lambda **kw: make_pool(**{**kw, "ssl": False})
    )
    # Each test has an event loop of its own, and these belong to one.
    monkeypatch.setattr(session.database, "_pool", None)
    monkeypatch.setattr(session.database, "_connecting", asyncio.Lock())
    monkeypatch.setattr(session.database, "_tried_at", float("-inf"))
    monkeypatch.setattr(report_intake, "_one_at_a_time", asyncio.Lock())
    await session.database.connect()
    looking = await asyncpg.connect(_url(name), ssl=False)
    outside = httpx.AsyncClient(transport=httpx.MockTransport(SignIns(looking)))
    monkeypatch.setattr(app.state, "http_client", outside, raising=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://replit.test", timeout=60
    ) as client:
        world = World(looking, client)
        monkeypatch.setattr(fcm, "_fcm_app", object())
        monkeypatch.setattr(fcm.messaging, "send_each_for_multicast", world.phones)
        monkeypatch.setattr(fcm.messaging, "send", world.phones.to_topic)
        monkeypatch.setattr(fcm.messaging, "subscribe_to_topic", world.phones.join)
        monkeypatch.setattr(fcm.messaging, "unsubscribe_from_topic", world.phones.leave)
        monkeypatch.setattr(citizen_phones, "_settle_from", float("-inf"))
        # Nobody waits for a recording to end, or for a second try.
        monkeypatch.setattr(fcm, "_LONGEST_WAIT", 0.0)
        monkeypatch.setattr(fcm, "_AGAIN_S", (0.0, 0.0))
        monkeypatch.setattr(incident_notify, "_AGAIN_S", 0.0)
        monkeypatch.setattr(
            reports, "store_media", partial(report_intake.store_media, waits=(0.0, 0.0, 0.0))
        )
        app.dependency_overrides[get_storage_client] = lambda: world.storage
        app.dependency_overrides[get_email_client] = lambda: world.messages
        app.dependency_overrides[get_semaphore_client] = lambda: world.messages
        try:
            yield world
            await world.quiet()
        finally:
            for line in world.lines:
                await line.end()
            app.dependency_overrides.clear()
            await looking.close()
            await session.database.disconnect()
            await _server(f"drop database if exists {name} with (force)")
