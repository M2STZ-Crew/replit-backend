"""What Coordinators propose for the map, and who answers (v1.12.75).

Every fire Admin of Metro Manila had every proposal in their list, and two of them who
approved one at the same moment made two hydrants.
"""

from __future__ import annotations

import asyncio
from typing import Any

from tests.database.world import HERE, World, uid

NEW = {"code": "P-1", "latitude": HERE[0], "longitude": HERE[1], "address": "Kaligtasan St."}


async def _propose(world: World, who: str = "fv-pasay.coordinator1", **change: Any) -> Any:
    body = {"layer_type": "hydrant", "operation": "create", "proposed_data": NEW, **change}
    return await world.post(who, "/map-layer-requests", **body)


async def _listed(world: World, who: str) -> list[str]:
    return [r["id"] for r in (await world.get(who, "/map-layer-requests?status=pending")).json()]


async def _hydrants(world: World) -> int:
    return int(await world.db.fetchval("select count(*) from public.hydrants"))


async def test_the_own_citys_admins_and_the_hub_answer(world: World) -> None:
    asked = (await _propose(world)).json()["id"]
    for who in ("fv-pasay.admin1", "bfp-pasay.admin1", "hub.admin1"):
        assert await _listed(world, who) == [asked], who
    assert await _listed(world, "bfp-makati.admin1") == []
    for act in ("approve", "reject"):
        answer = await world.post("bfp-makati.admin1", f"/map-layer-requests/{asked}/{act}")
        assert answer.status_code == 404, act
    assert await _hydrants(world) == 0

    answer = await world.post("bfp-pasay.admin1", f"/map-layer-requests/{asked}/approve")
    assert answer.status_code == 200, answer.text
    assert await _listed(world, "hub.admin1") == [] and await _hydrants(world) == 1
    written = await world.db.fetchrow(
        "select actor_user_id, after_state->>'code' as code from public.audit_logs "
        "where action = 'map_layer.create'"
    )
    assert tuple(written) == (uid("bfp-pasay.admin1"), "P-1")


async def test_two_answers_at_once_make_one_hydrant(world: World) -> None:
    for n in range(5):
        asked = (await _propose(world)).json()["id"]
        answers = await asyncio.gather(
            *(
                world.post(who, f"/map-layer-requests/{asked}/approve")
                for who in ("fv-pasay.admin1", "bfp-pasay.admin1", "hub.admin1")
            )
        )
        assert sorted(a.status_code for a in answers) == [200, 409, 409], n
        assert await _hydrants(world) == n + 1


async def test_one_that_cannot_be_applied_waits(world: World) -> None:
    asked = (await _propose(world, proposed_data={**NEW, "latitude": 200})).json()["id"]
    answer = await world.post("hub.admin1", f"/map-layer-requests/{asked}/approve")
    assert answer.status_code == 400, answer.text
    assert await _listed(world, "hub.admin1") == [asked] and await _hydrants(world) == 0


async def test_somebody_elses_equipment_is_no_map_entry(world: World) -> None:
    answer = await _propose(
        world, layer_type="equipment", operation="delete", target_id=str(uid("any")),
        proposed_data={},
    )
    assert answer.status_code == 403
