"""Who may do what at a fire (v1.12.74), on a real database.

Everybody in Metro Manila sees every fire. What happens to it is for the stations it
has alerted, and once somebody goes, for those who are going.
"""

from __future__ import annotations

from uuid import UUID

import pytest

from tests.database.world import World

NOT_ALERTED = (403, "not_alerted")
NOT_GOING = (409, "not_going")


async def _fire(world: World, *, crew: bool = False, there: bool = False) -> str:
    """A fire in Pasay, acknowledged and, with a ``crew``, on its way to it."""
    fire = await world.fire()
    await world.post("fv-pasay.coordinator1", f"/incidents/{fire}/accept")
    if crew:
        assert (await world.going("fv-pasay.responder1", fire)).status_code == 200
    if there:
        await world.post("fv-pasay.responder1", f"/incidents/{fire}/arrived")
    await world.quiet()
    return fire


# --------------------------------------------------------------------------- #
# Reject
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("who", "answer"),
    [
        ("fv-pasay.coordinator1", (200, None)),
        ("bfp-pasay.coordinator1", (200, None)),
        ("bfp-valenzuela.coordinator1", NOT_ALERTED),
        ("fv-manila.coordinator1", NOT_ALERTED),
        ("testing.coordinator1", (404, "not_found")),
    ],
)
async def test_a_fire_is_rejected_by_a_station_it_alerted(
    world: World, who: str, answer: tuple[int, str | None]
) -> None:
    fire = await _fire(world)
    said = await world.post(who, f"/incidents/{fire}/reject", reason="Nothing there")
    assert (said.status_code, said.json().get("error")) == answer
    assert await world.status(fire) == ("rejected" if answer[0] == 200 else "verified")


@pytest.mark.parametrize(
    ("who", "status"),
    [
        ("bfp-pasay.coordinator1", 409),
        ("bfp-valenzuela.coordinator1", 403),
        # Whose crew it is.
        ("fv-pasay.coordinator1", 200),
    ],
)
async def test_nobody_else_calls_a_crew_back(world: World, who: str, status: int) -> None:
    fire = await _fire(world, crew=True)
    said = await world.post(who, f"/incidents/{fire}/reject", reason="Nothing there")
    assert said.status_code == status, said.text
    assert await world.status(fire) == ("rejected" if status == 200 else "en_route")


async def test_once_a_neighbour_is_asked_it_may_reject_too(world: World) -> None:
    fire = await _fire(world)
    await world.db.execute(
        "insert into public.area_alerts (area_id, agency, reach, cities, reason) "
        "values ($1, 'bfp', 2, '{Makati}', 'nobody_going')", UUID(fire),
    )
    said = await world.post(
        "bfp-makati.coordinator1", f"/incidents/{fire}/reject", reason="Nothing there"
    )
    assert said.status_code == 200, said.text


# --------------------------------------------------------------------------- #
# What happens there
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("who", "status"),
    [
        ("bfp-valenzuela.coordinator1", 409),
        ("bfp-pasay.coordinator1", 409),
        ("bfp-pasay.responder1", 403),
        # A crew without RepLiT at hand says it by radio.
        ("fv-pasay.coordinator1", 200),
        ("fv-pasay.responder1", 200),
    ],
)
async def test_arrived_is_for_who_is_going(world: World, who: str, status: int) -> None:
    fire = await _fire(world, crew=True)
    said = await world.post(who, f"/incidents/{fire}/arrived")
    assert said.status_code == status, said.text
    assert await world.status(fire) == ("arrived" if status == 200 else "en_route")


@pytest.mark.parametrize(
    ("who", "status"),
    [("bfp-valenzuela.coordinator1", 409), ("fv-pasay.coordinator1", 200)],
)
async def test_what_is_burning_is_for_who_is_there(world: World, who: str, status: int) -> None:
    fire = await _fire(world, there=True, crew=True)
    said = await world.post(
        who, f"/incidents/{fire}/fire-type", fire_type="structural", fire_subtype="residential"
    )
    assert said.status_code == status, said.text


# --------------------------------------------------------------------------- #
# The alarm level
# --------------------------------------------------------------------------- #
async def _asked(world: World) -> tuple[str, str]:
    """A fire whose crew asks BFP for the 2nd alarm; the fire and the request."""
    fire = await _fire(world, crew=True, there=True)
    typed = await world.post(
        "fv-pasay.responder1", f"/incidents/{fire}/fire-type",
        fire_type="structural", fire_subtype="residential",
    )
    assert typed.status_code == 200, typed.text
    asked = await world.post(
        "fv-pasay.coordinator1", "/alarm-requests", area_id=fire,
        requested_alarm_level="second_alarm", justification="It spreads",
    )
    assert asked.status_code == 201, asked.text
    await world.quiet()
    return fire, asked.json()["id"]


@pytest.mark.parametrize(
    ("who", "answer"),
    [
        ("bfp-pasay.coordinator1", (200, None)),
        ("bfp-pasay.admin1", (200, None)),
        ("bfp-valenzuela.coordinator1", NOT_ALERTED),
        ("bfp-valenzuela.admin1", NOT_ALERTED),
    ],
)
@pytest.mark.parametrize("act", ["execute", "reject", "raise"])
async def test_the_level_is_for_the_bfp_station_the_fire_has_reached(
    world: World, act: str, who: str, answer: tuple[int, str | None]
) -> None:
    fire, request = await _asked(world)
    if act == "raise":
        said = await world.post(
            who, "/alarm-requests/raise", area_id=fire, alarm_level="third_alarm"
        )
    else:
        said = await world.post(who, f"/alarm-requests/{request}/{act}")
    await world.quiet()
    assert (said.status_code, said.json().get("error")) == answer
    level = await world.db.fetchval(
        "select alarm_level::text from public.areas where id = $1", UUID(fire)
    )
    raised = {"execute": "second_alarm", "raise": "third_alarm"} if answer[0] == 200 else {}
    assert level == raised.get(act, "positive_fire_alarm")


async def test_a_testing_account_answers_no_real_request(world: World) -> None:
    fire, request = await _asked(world)
    await world.db.execute(
        "update public.users set agency_type = 'bfp', primary_org_id = null "
        "where full_name = 'testing.coordinator1'"
    )
    for act in ("reject", "execute"):
        said = await world.post("testing.coordinator1", f"/alarm-requests/{request}/{act}")
        assert said.status_code == 404, said.text
    assert await world.db.fetchval("select status::text from public.alarm_requests") == "pending"
    assert await world.status(fire) == "arrived"
