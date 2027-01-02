"""The map's layers (v1.12.74): each leaves the database once, however many people
open their map, and nothing is lost from it for good."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from app.db.session import database
from app.services import map_layer_cache
from tests.database.world import HERE, World

LAYERS = {
    "hydrants": "hydrants",
    "evacuation-sites": "evacuation_sites",
    "facilities": "facilities",
    "risk-zones": "risk_zones",
    "bodies-of-water": "bodies_of_water",
    "underground-cisterns": "underground_cisterns",
    "barangays": "barangays",
}


class Reads:
    """What the server reads of the layers' tables, counting them aside."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    def of(self, table: str) -> int:
        return sum(f"from public.{table}" in q and "count(*)" not in q for q in self.queries)


@pytest.fixture
async def reads(world: World, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Reads]:
    map_layer_cache.forget()
    seen, fetch = Reads(), database.fetch

    async def counted(query: str, *args: Any) -> Any:
        seen.queries.append(query)
        return await fetch(query, *args)

    monkeypatch.setattr(database, "fetch", counted)
    yield seen
    map_layer_cache.forget()


@pytest.fixture
async def hydrant(world: World) -> str:
    """One in Pasay."""
    answer = await world.post(
        "bfp-pasay.admin1", "/map/hydrants",
        code="H-074", latitude=HERE[0], longitude=HERE[1], address="F. Victor Street",
    )
    assert answer.status_code == 201, answer.text
    return str(answer.json()["id"])


async def ask(world: World, who: str, method: str, path: str, **more: Any) -> httpx.Response:
    headers = {**world.signed_in(who), **more.pop("headers", {})}
    return await world.client.request(method, path, headers=headers, **more)


async def log(world: World, action: str) -> dict[str, Any]:
    row = await world.db.fetchrow(
        "select before_state::text as before, after_state::text as after, "
        "metadata::text as metadata, actor_user_id, ip_address is not null as from_where "
        "from public.audit_logs where action = $1",
        action,
    )
    assert row is not None
    return {k: json.loads(v) if isinstance(v, str) else v for k, v in dict(row).items()}


# --------------------------------------------------------------------------- #
# Read once
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("path", LAYERS)
async def test_a_hundred_maps_read_a_layer_once(world: World, reads: Reads, path: str) -> None:
    answers = await asyncio.gather(
        *(world.get(f"citizen{n % 6 + 1}", f"/map/{path}") for n in range(100))
    )
    assert {a.status_code for a in answers} == {200}
    assert len({a.content for a in answers}) == 1
    assert reads.of(LAYERS[path]) == 1


@pytest.mark.parametrize("path", LAYERS)
@pytest.mark.parametrize("weak", [False, True])
async def test_who_has_the_newest_hears_so_in_a_few_bytes(
    world: World, reads: Reads, path: str, weak: bool
) -> None:
    first = await world.get("citizen1", f"/map/{path}")
    etag = first.headers["etag"]
    again = await ask(
        world, "citizen2", "GET", f"/map/{path}",
        headers={"If-None-Match": f"W/{etag}" if weak else etag},
    )
    assert (again.status_code, again.content) == (304, b"")
    assert again.headers["etag"] == etag
    old = await ask(world, "citizen2", "GET", f"/map/{path}", headers={"If-None-Match": '"old"'})
    assert (old.status_code, old.content) == (200, first.content)


async def test_a_change_is_on_the_next_map(
    world: World, reads: Reads, hydrant: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At once for staff; a citizen's map asks again after ten seconds."""

    async def codes(who: str) -> list[tuple[str, str]]:
        hydrants = (await world.get(who, "/map/hydrants")).json()
        return [(h["code"], h["effective_status"]) for h in hydrants]

    staff, citizen = "bfp-pasay.responder1", "citizen1"
    assert await codes(staff) == await codes(citizen) == [("H-074", "unknown")]

    found = await world.post(staff, f"/map/hydrants/{hydrant}/ground-truth", status="operational")
    assert found.status_code == 200, found.text
    assert await codes(staff) == [("H-074", "operational")]

    renamed = {"code": "H-75"}
    answer = await ask(world, "hub.admin1", "PATCH", f"/map/hydrants/{hydrant}", json=renamed)
    assert answer.status_code == 200, answer.text
    assert await codes(staff) == [("H-75", "operational")]
    assert await codes(citizen) == [("H-074", "unknown")]
    monkeypatch.setattr(map_layer_cache, "_BEHIND_S", 0.0)
    assert await codes(citizen) == [("H-75", "unknown")]

    answer = await ask(world, "hub.admin1", "DELETE", f"/map/hydrants/{hydrant}")
    assert answer.status_code == 204
    assert await codes(staff) == await codes(citizen) == []


async def test_the_editor_sees_what_is_switched_off_and_nobody_else(
    world: World, reads: Reads, hydrant: str
) -> None:
    off = {"is_active": False}
    await ask(world, "bfp-pasay.admin1", "PATCH", f"/map/hydrants/{hydrant}", json=off)
    every = "/map/hydrants?include_inactive=true"
    assert len((await world.get("bfp-pasay.admin1", every)).json()) == 1
    for who in ("bfp-pasay.coordinator1", "pnp-pasay.admin1", "citizen1"):
        assert (await world.get(who, every)).json() == []


# --------------------------------------------------------------------------- #
# Nothing is lost for good
# --------------------------------------------------------------------------- #
async def test_only_its_own_city_or_the_hub_deletes_a_hydrant(world: World, hydrant: str) -> None:
    path = f"/map/hydrants/{hydrant}"
    for who in ("pnp-valenzuela.admin1", "bfp-manila.admin1"):
        refused = await ask(world, who, "DELETE", path)
        assert (refused.status_code, refused.json()["error"]) == (403, "another_city")
        assert refused.json()["message"].startswith("This is in Pasay. ")
    assert (await world.get("citizen1", path)).status_code == 200
    # Refused, so there is nothing to read of it either.
    count = "select count(*) from public.audit_logs where action = 'map_layer.delete'"
    assert await world.db.fetchval(count) == 0
    # Every agency's Admin may, in Pasay.
    assert (await ask(world, "pnp-pasay.admin1", "DELETE", path)).status_code == 204
    assert (await ask(world, "hub.admin1", "DELETE", path)).status_code == 404


async def test_a_deleted_hydrant_can_be_put_back(world: World, hydrant: str) -> None:
    before = await world.db.fetchval(
        "select to_jsonb(h)::text from public.hydrants h where id = $1", UUID(hydrant)
    )
    assert (await ask(world, "hub.admin1", "DELETE", f"/map/hydrants/{hydrant}")).is_success
    kept = await log(world, "map_layer.delete")
    assert kept["before"] == json.loads(before)
    assert kept["metadata"] == {"table": "hydrants", "name": "H-074"}
    assert kept["actor_user_id"] is not None and kept["from_where"]
    assert await world.db.fetchval(
        "select count(*) from public.audit_logs where action like 'map_layer.%'"
    ) == 2  # added, deleted


async def test_an_edit_keeps_what_was_there(world: World, hydrant: str) -> None:
    moved = {"latitude": 14.7, "longitude": 120.95, "address": "F. Victor Street"}
    answer = await ask(world, "fv-pasay.admin1", "PATCH", f"/map/hydrants/{hydrant}", json=moved)
    assert answer.status_code == 200, answer.text
    kept = await log(world, "map_layer.update")
    # The address was sent along, but it's the same.
    assert set(kept["before"]) - {"location"} == {"latitude", "longitude"}
    assert (kept["before"]["latitude"], kept["before"]["longitude"]) == HERE
    assert kept["after"]["latitude"] == 14.7
    assert kept["metadata"] == {"table": "hydrants", "name": "H-074"}


async def test_an_approved_request_goes_the_same_way(world: World) -> None:
    """A coordinator asks for a court to go: the Admin's yes deletes it, in its own city."""
    court = await world.post(
        "bfp-pasay.admin1", "/map/evacuation-sites",
        name="Covered court", latitude=HERE[0], longitude=HERE[1],
    )

    async def asked_by(who: str) -> str:
        asked = await world.post(
            who, "/map-layer-requests",
            layer_type="evacuation_site", operation="delete", target_id=court.json()["id"],
            reason="Torn down",
        )
        assert asked.status_code == 201, asked.text
        return f"/map-layer-requests/{asked.json()['id']}/approve"

    refused = await world.post("bfp-makati.admin1", await asked_by("bfp-makati.coordinator1"))
    assert (refused.status_code, refused.json()["error"]) == (403, "another_city")
    path = await asked_by("bfp-pasay.coordinator1")
    assert (await world.post("bfp-pasay.admin1", path)).status_code == 200
    assert (await log(world, "map_layer.delete"))["before"]["name"] == "Covered court"


async def test_what_is_not_there(world: World) -> None:
    for method, more in (("DELETE", {}), ("PATCH", {"json": {"address": "Taft Avenue"}})):
        answer = await ask(world, "hub.admin1", method, f"/map/hydrants/{uuid4()}", **more)
        assert (answer.status_code, answer.json()["message"]) == (404, "Hydrant not found.")
