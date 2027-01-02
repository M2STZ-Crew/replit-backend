"""Where the trucks are (v1.12.74): the newest position is the one the server got
last, whatever the phone's clock says, and a truck is its organization's."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from tests.database.world import HERE, World

NEAR, FAR = (HERE[0] + 0.01, HERE[1]), (HERE[0] + 0.03, HERE[1])


def _done(answer: httpx.Response) -> Any:
    assert answer.is_success, answer.text
    return answer.json()


async def _at(
    world: World, who: str, fire: str, at: tuple[float, float], *, clock: float = 0
) -> None:
    """A position from a phone whose clock is ``clock`` seconds ahead."""
    _done(await world.post(
        who, f"/incidents/{fire}/location", lat=at[0], lng=at[1], accuracy_m=8,
        captured_at=(datetime.now(UTC) + timedelta(seconds=clock)).isoformat(),
    ))


async def _on_the_way(world: World, *crews: tuple[str, str]) -> str:
    fire = await world.fire()
    _done(await world.post("fv-pasay.coordinator1", f"/incidents/{fire}/accept"))
    for who, truck in crews:
        await world.going(who, fire, vehicle_name=truck)
    return fire


async def test_a_wrong_clock_does_not_freeze_a_truck(world: World) -> None:
    crew = "fv-pasay.responder1"
    fire = await _on_the_way(world, (crew, "Tanker 1"))
    await _at(world, crew, fire, FAR, clock=3 * 365 * 86400)
    await _at(world, crew, fire, NEAR)
    staff_view = f"/incidents/{fire}/responders/locations"
    [staff] = _done(await world.get("fv-pasay.coordinator1", staff_view))
    [citizen] = _done(await world.get("citizen1", f"/areas/{fire}/tracking"))["responders"]
    assert round(staff["lat"], 4) == round(citizen["lat"], 4) == round(NEAR[0], 4)

    # And it is there as soon as it stands at the fire.
    for _ in range(2):
        await _at(world, crew, fire, HERE, clock=60)
    assert await world.status(fire) == "arrived"


async def test_two_brigades_with_a_tanker_1_are_two_trucks(world: World) -> None:
    fire = await _on_the_way(
        world, ("fv-pasay.responder1", "Tanker 1"), ("bfp-pasay.responder1", "tanker 1"),
    )
    await _at(world, "fv-pasay.responder1", fire, NEAR)
    await _at(world, "bfp-pasay.responder1", fire, FAR)
    seen = _done(await world.get("citizen1", f"/areas/{fire}/tracking"))["responders"]
    assert [(u["organization"], round(u["lat"], 4)) for u in seen] == [
        ("fv-pasay", round(NEAR[0], 4)), ("bfp-pasay", round(FAR[0], 4)),
    ]
    crews = _done(await world.get("fv-pasay.coordinator1", f"/incidents/{fire}/dispatches"))
    assert [d["organization_name"] for d in crews] == ["fv-pasay", "bfp-pasay"]


async def test_only_the_teams_see_where_each_report_was_sent_from(world: World) -> None:
    """Anybody signed in could read it, of past fires too (v1.12.75)."""
    fire = await world.fire("citizen1", HERE)
    near = (HERE[0] + 0.0001, HERE[1])
    assert (await world.report("citizen2", near)).status_code == 201
    for_team = _done(await world.get("fv-pasay.coordinator1", f"/areas/{fire}"))
    assert len(for_team["reports"]) == 2 and for_team["reports"][0]["device_lat"]
    for_citizen = _done(await world.get("citizen3", f"/areas/{fire}"))
    assert for_citizen["reports"] == [] and for_citizen["report_count"] == 2
    assert for_citizen["centroid_lat"] == for_team["centroid_lat"]
