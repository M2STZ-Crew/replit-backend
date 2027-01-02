"""Who can say that they see a fire too (v1.12.75), on a real database."""

from __future__ import annotations

from uuid import UUID

import pytest

from tests.database.world import HERE, World

NEXT_DOOR = (HERE[0] + 0.0005, HERE[1])  # 55 m
DOWN_THE_ROAD = (HERE[0] + 0.0015, HERE[1])  # 165 m


async def _answer(world: World, who: str, fire: str, response: str = "report") -> int:
    answer = await world.post(
        who, "/notifications/respond", area_id=fire, response=response
    )
    return answer.status_code


async def _kept(world: World, fire: str) -> list[tuple[str, str | None]]:
    return [tuple(r) for r in await world.db.fetch(
        "select u.full_name, n.response::text from public.neighborhood_notifications n "
        "join public.users u on u.id = n.user_id where n.area_id = $1 order by 1",
        UUID(fire),
    )]


async def test_a_neighbour_says_so_before_being_asked(world: World) -> None:
    await world.citizen("neighbour", at=NEXT_DOOR, phone=False)
    fire = await world.fire()
    assert await _kept(world, fire) == []
    assert await _answer(world, "neighbour", fire) == 200
    assert await _kept(world, fire) == [("neighbour", "report")]


@pytest.mark.parametrize(
    ("who", "status"),
    [
        ("passer", 403),  # 165 m away
        ("nowhere", 403),  # the phone never said where it is
        ("long-gone", 403),  # it was next door, an hour ago
        ("bfp-pasay.responder1", 403),  # staff are not asked
        ("testing.citizen1", 404),  # another world
    ],
)
async def test_nobody_else_confirms_it(world: World, who: str, status: int) -> None:
    await world.citizen("passer", at=DOWN_THE_ROAD)
    await world.citizen("nowhere")
    await world.citizen("long-gone", at=NEXT_DOOR)
    await world.db.execute(
        "update public.users set location_updated_at = now() - interval '1 hour' "
        "where full_name = 'long-gone'"
    )
    await world.db.execute(
        "update public.users set latitude = $1, longitude = $2, location_updated_at = now() "
        "where full_name = 'testing.citizen1'", *NEXT_DOOR,
    )
    fire = await world.fire()
    assert await _answer(world, who, fire) == status
    assert who not in dict(await _kept(world, fire))


async def test_who_was_asked_can_answer_from_anywhere(world: World) -> None:
    """They ran first, and pressed the button afterwards."""
    await world.citizen("neighbour", at=NEXT_DOOR)
    fire = await world.fire()
    assert await _kept(world, fire) == [("neighbour", None)]
    await world.db.execute(
        "update public.users set latitude = $1, longitude = $2 where full_name = 'neighbour'",
        *DOWN_THE_ROAD,
    )
    assert await _answer(world, "neighbour", fire) == 200
    assert dict(await _kept(world, fire))["neighbour"] == "report"


async def test_no_more_alerts_is_for_everybody(world: World) -> None:
    await world.citizen("passer", at=DOWN_THE_ROAD)
    fire = await world.fire()
    assert await _answer(world, "passer", fire, "ignore") == 200
    assert dict(await _kept(world, fire))["passer"] == "ignore"
