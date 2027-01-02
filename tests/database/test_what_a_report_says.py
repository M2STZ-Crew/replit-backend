"""When a report was written and how exact its place is, on a real database
(v1.12.74)."""

from __future__ import annotations

from datetime import datetime

import pytest

from tests.database.world import World


async def _as_staff_see(world: World, fire: str) -> tuple[dict, dict]:
    """The fire in a coordinator's list, and its first report on its page."""
    shown = (await world.get("bfp-pasay.coordinator1", "/incidents?limit=50")).json()
    page = (await world.get("bfp-pasay.coordinator1", f"/incidents/{fire}")).json()
    reports = (await world.get("bfp-pasay.coordinator1", f"/incidents/{fire}/reports")).json()
    listed = next(f for f in shown if f["id"] == fire)
    facts = ("place_exact_to_m", "place_by_hand", "place_mocked", "written_at")
    assert [page[k] for k in facts] == [listed[k] for k in facts]
    assert page["reports"][0]["written_at"] == reports[0]["written_at"]
    return listed, reports[0]


async def test_a_report_that_waited_says_when_it_was_written(world: World) -> None:
    answer = await world.report("citizen1", waited_s="4500")
    assert answer.status_code == 201, answer.text
    fire = answer.json()["area_id"]
    await world.quiet()
    listed, report = await _as_staff_see(world, fire)
    sent = datetime.fromisoformat(report["created_at"])
    written = datetime.fromisoformat(report["written_at"])
    assert (sent - written).total_seconds() == pytest.approx(4500, abs=1)
    assert listed["written_at"] == report["written_at"]

    # Someone else sends a fresh one: the fire is burning now.
    assert (await world.report("citizen2")).status_code == 201
    await world.quiet()
    listed, _ = await _as_staff_see(world, fire)
    assert listed["written_at"] is None


async def test_how_exact_a_place_is(world: World) -> None:
    answer = await world.report("citizen1", device_gps_accuracy_m="2000")
    fire = answer.json()["area_id"]
    await world.quiet()
    listed, report = await _as_staff_see(world, fire)
    assert (listed["place_exact_to_m"], report["device_gps_accuracy_m"]) == (2000, 2000)
    assert (listed["place_by_hand"], listed["written_at"]) == (False, None)

    # One that is exact, at the same place, settles it.
    await world.report("citizen2", device_gps_accuracy_m="12")
    await world.quiet()
    listed, _ = await _as_staff_see(world, fire)
    assert listed["place_exact_to_m"] is None


async def test_a_place_set_on_the_map(world: World) -> None:
    answer = await world.report("citizen1", place="by_hand")
    fire = answer.json()["area_id"]
    await world.quiet()
    listed, report = await _as_staff_see(world, fire)
    assert (listed["place_by_hand"], report["place_by_hand"]) == (True, True)
    assert listed["place_exact_to_m"] is None
    # A phone that was there says so too.
    await world.report("citizen2", device_gps_accuracy_m="12")
    await world.quiet()
    assert (await _as_staff_see(world, fire))[0]["place_by_hand"] is False


async def test_a_place_made_up_by_an_app(world: World) -> None:
    answer = await world.report("citizen1", place="mocked", device_gps_accuracy_m="5")
    fire = answer.json()["area_id"]
    await world.quiet()
    listed, report = await _as_staff_see(world, fire)
    assert (listed["place_mocked"], report["place_mocked"]) == (True, True)
    assert listed["place_by_hand"] is False and listed["place_exact_to_m"] is None
    # A hand on the map is no proof of it; a phone that was there is.
    await world.report("citizen2", place="by_hand")
    await world.quiet()
    assert (await _as_staff_see(world, fire))[0]["place_mocked"] is True
    await world.report("citizen3", device_gps_accuracy_m="12")
    await world.quiet()
    assert (await _as_staff_see(world, fire))[0]["place_mocked"] is False


@pytest.mark.parametrize(
    "odd",
    [
        {"waited_s": "soon"},
        {"waited_s": "nan", "place": "x" * 400},
        {"waited_s": "1e308", "device_gps_accuracy_m": "1e300"},
    ],
)
async def test_nothing_odd_about_it_costs_a_report(world: World, odd: dict[str, str]) -> None:
    answer = await world.report("citizen1", **odd)
    assert answer.status_code == 201, answer.text
    await world.quiet()
    await _as_staff_see(world, answer.json()["area_id"])
