"""A fire code is pressed once, however often its button is (v1.12.75)."""

from __future__ import annotations

import asyncio
from uuid import UUID

import httpx

from tests.database.world import World

CHIEF = "fv-pasay.coordinator1"


async def _code(world: World, number: str) -> UUID:
    found: UUID = await world.db.fetchval(
        "select id from public.fire_codes where code_number = $1", number
    )
    return found


async def _press(
    world: World, fire: str, number: str, notes: str | None = None
) -> httpx.Response:
    code = await _code(world, number)
    return await world.post(CHIEF, f"/fire-codes/{code}/press", area_id=fire, notes=notes)


async def _fought(world: World) -> str:
    """A fire that Fire Volunteer Pasay is at."""
    fire = await world.fire()
    assert (await world.post(CHIEF, f"/incidents/{fire}/accept")).is_success
    assert (await world.going(CHIEF, fire)).is_success
    assert (await world.post(CHIEF, f"/incidents/{fire}/arrived")).is_success
    burning = {"fire_type": "structural", "fire_subtype": "residential"}
    assert (await world.post(CHIEF, f"/incidents/{fire}/fire-type", **burning)).is_success
    await world.quiet()
    world.phones.sent.clear()
    return fire


async def _pressed(world: World, fire: str) -> int:
    return int(await world.db.fetchval(
        "select count(*) from public.fire_code_events where area_id = $1", UUID(fire)
    ))


async def test_pressed_twice_it_rings_once(world: World) -> None:
    """The answer was slow, so the button was pressed again; or both at once."""
    fire = await _fought(world)
    path = f"/fire-codes/{await _code(world, 'FC-7')}/press"
    answers = await asyncio.gather(*(world.post(CHIEF, path, area_id=fire) for _ in range(4)))
    await world.quiet()
    assert [a.status_code for a in answers] == [201] * 4
    assert len({a.json()["id"] for a in answers}) == 1
    assert await _pressed(world, fire) == 1
    heard = world.phones.heard("fire_code")
    assert heard, "somebody is to hear it"
    assert set(heard.values()) == {1}


async def test_another_press_is_another(world: World) -> None:
    fire = await _fought(world)
    first = await _press(world, fire, "FC-6", "Hydrant is dry")
    for answer in (
        await _press(world, fire, "FC-6", "Two tankers"),
        await _press(world, fire, "FC-7", "Hydrant is dry"),
    ):
        assert answer.status_code == 201, answer.text
        assert answer.json()["id"] != first.json()["id"]
    assert await _pressed(world, fire) == 3

    # A minute later it is pressed because it is needed again.
    async with world.db.transaction():
        await world.db.execute("set local session_replication_role = replica")
        await world.db.execute(
            "update public.fire_code_events set pressed_at = pressed_at - interval '61 seconds'"
        )
    again = await _press(world, fire, "FC-6", "Hydrant is dry")
    assert again.json()["id"] != first.json()["id"]
    assert await _pressed(world, fire) == 4


async def test_under_control_is_declared_again_once_it_was_not(world: World) -> None:
    """FC-2 a second time in the same minute: the first, unless the fire has flared up."""
    fire = await _fought(world)
    controlled = "select under_control_at is not null from public.areas where id = $1"
    first = await _press(world, fire, "FC-2")
    assert first.status_code == 201, first.text
    assert await world.db.fetchval(controlled, UUID(fire))
    second = await _press(world, fire, "FC-2")
    assert second.json()["id"] == first.json()["id"]
    await world.quiet()

    raised = await world.post(
        "bfp-pasay.coordinator1", "/alarm-requests/raise",
        area_id=fire, alarm_level="second_alarm", notes="It is spreading",
    )
    assert raised.is_success, raised.text
    third = await _press(world, fire, "FC-2")
    assert third.status_code == 201, third.text
    assert third.json()["id"] != first.json()["id"]
    assert await _pressed(world, fire) == 2


# --------------------------------------------------------------------------- #
# Who reads them
# --------------------------------------------------------------------------- #
async def test_codes_are_read_by_those_who_may_open_the_fire(world: World) -> None:
    fire = await _fought(world)
    assert (await _press(world, fire, "FC-1")).is_success

    async def read(who: str, query: str = "") -> tuple[int, int]:
        answer = await world.get(who, f"/fire-codes/events{query}")
        return answer.status_code, len(answer.json()) if answer.is_success else 0

    of_it = f"?area_id={fire}"
    for who in (CHIEF, "bfp-pasay.responder1", "hub.admin1"):
        assert await read(who, of_it) == (200, 1), who
        assert await read(who) == (200, 1), who
    # Nobody asked for the police, and the testing world is another.
    assert await read("pnp-pasay.coordinator1", of_it) == (403, 0)
    assert await read("testing.coordinator1", of_it) == (404, 0)
    for who in ("pnp-pasay.coordinator1", "testing.coordinator1"):
        assert await read(who) == (200, 0), who
    assert (await read("citizen1"))[0] == 403
