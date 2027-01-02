"""The live line ends with the rights of whoever opened it (v1.12.74). It was looked
at only when it opened, and may stay open for hours."""

from __future__ import annotations

import pytest

from app.api.routes import ws
from app.db.session import database
from app.realtime.manager import manager
from tests.database.world import World, uid

CREW, BOSS = "fv-pasay.responder1", "fv-pasay.coordinator1"


async def _look() -> int:
    """What happens every two minutes."""
    return await ws.look_at_open_lines(database)


async def test_who_is_switched_off_hears_no_more_fires(world: World) -> None:
    crew, boss = await world.line(CREW), await world.line(BOSS)
    first = await world.fire("citizen1")
    assert crew.news() == boss.news() == [first]

    off = await world.post(BOSS, f"/team/responders/{uid(CREW)}/deactivate")
    assert off.status_code == 200, off.text
    assert crew.closed and not boss.closed

    second = await world.fire("citizen2", at=(14.5278, 120.9914))
    assert crew.news() == [first] and boss.news() == [first, second]
    again = await world.line(CREW)
    assert again.closed and not again.heard


async def test_signing_out_ends_it(world: World) -> None:
    phone = await world.sign_in(CREW)
    line = await world.line(CREW, phone)
    assert await _look() == 0 and not line.closed
    out = await world.client.post("/auth/logout", headers=phone)
    assert out.status_code == 204 and line.closed


async def test_a_sign_in_ended_elsewhere_ends_it_within_two_minutes(world: World) -> None:
    line = await world.line(CREW, await world.sign_in(CREW))
    await world.db.execute("delete from auth.sessions where user_id = $1", uid(CREW))
    assert await _look() == 1 and line.closed


async def test_the_newest_phone_has_the_line(world: World) -> None:
    """One phone per account."""
    old = await world.sign_in(CREW)
    before = await world.line(CREW, old)
    new = await world.sign_in(CREW)
    assert before.closed, "at once"
    after = await world.line(CREW, new)
    assert not after.closed
    again = await world.line(CREW, old)
    assert again.closed, "the older phone tries again"
    assert await _look() == 0 and not after.closed


@pytest.mark.parametrize(
    ("change", "stays"),
    [
        ("primary_org_id = (select id from organizations where name = 'fv-makati')", False),
        ("role = 'sub_admin'", False),
        ("is_active = false", False),
        ("deletion_requested_at = now()", False),
        ("full_name = 'Another Name'", True),
    ],
    ids=["moved", "another role", "switched off", "to be deleted", "renamed"],
)
async def test_what_changed_meanwhile_is_found(world: World, change: str, stays: bool) -> None:
    crew, boss = await world.line(CREW), await world.line(BOSS)
    await world.db.execute(f"update public.users set {change} where id = $1", uid(CREW))
    assert await _look() == (0 if stays else 1)
    assert crew.closed is not stays and not boss.closed


async def test_a_frozen_organization_is_found(world: World) -> None:
    crew, other = await world.line(CREW), await world.line("bfp-pasay.responder1")
    await world.db.execute(
        "update public.organizations set standing = 'suspended', is_active = false "
        "where name = 'fv-pasay'"
    )
    assert await _look() == 1 and crew.closed and not other.closed


async def test_without_the_database_nobody_is_sent_away(world: World) -> None:
    class Down:
        async def fetch(self, *_: object) -> None:
            raise ConnectionError

    line = await world.line(CREW)
    with pytest.raises(ConnectionError):
        await ws.look_at_open_lines(Down())  # type: ignore[arg-type]
    assert not line.closed and len(manager.lines()) == 1
