"""What the coordinator app's Accept sheet relies on (hermetic).

"I am going too" on an Accept names the unit: the response row carries it, as does
its audit entry, and a blank unit is stored as none. Whether two fires are one is in
tests/database/test_merging.py.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import pytest

from app.api.routes import incidents
from app.schemas.incident import SelfDispatchRequest
from tests.test_v12 import AREA, _Db, _user


class _UnitDb(_Db):
    """The v12 fake, keeping what the response row and its audit entry say."""

    def __init__(self, status: str) -> None:
        super().__init__(status)
        self.vehicles: list[str | None] = []
        self.audit_metadata: list[dict[str, Any]] = []

    async def fetchval(self, query: str, *args: Any) -> Any:
        if " ".join(query.split()).startswith("insert into public.dispatch_logs"):
            self.vehicles.append(args[4])
        return await super().fetchval(query, *args)

    async def execute(self, query: str, *args: Any) -> str:
        if " ".join(query.split()).startswith("insert into public.audit_logs"):
            self.audit_metadata.append(json.loads(args[9]))
        return await super().execute(query, *args)


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _finish(_db: Any, _id: UUID, event_type: str, **_: Any) -> str:
        return event_type

    monkeypatch.setattr(incidents, "finish_incident_change", _finish)


async def _respond(db: _Db, payload: SelfDispatchRequest) -> None:
    await incidents.self_dispatch(
        AREA, payload, None, _user("sub_admin"), db  # type: ignore[arg-type]
    )


async def test_going_too_records_the_unit_on_the_response() -> None:
    db = _UnitDb("verified")
    await _respond(db, SelfDispatchRequest(vehicle_name="  Tanker 1 "))
    assert db.vehicles == ["Tanker 1"]
    assert db.state.status == "en_route"
    assert db.audit_metadata[-1]["vehicle_name"] == "Tanker 1"


async def test_a_blank_unit_is_none() -> None:
    db = _UnitDb("verified")
    await _respond(db, SelfDispatchRequest(vehicle_name="   "))
    assert db.vehicles == [None]


async def test_responding_without_a_unit_still_works() -> None:
    db = _UnitDb("verified")
    await _respond(db, SelfDispatchRequest())
    assert db.vehicles == [None]
