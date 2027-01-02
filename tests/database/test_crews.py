"""Who is going, and what follows when they can't come (v1.12.74), on a real database."""

from __future__ import annotations

import asyncio
from uuid import UUID

import pytest

from app.db.session import database
from app.workers.station_alerts import run_station_alerts
from tests.database.world import HERE, World, ok, uid

# Too far from HERE to be the same fire, or even to ask.
ELSEWHERE = (HERE[0] - 0.004, HERE[1])
PASAY = {"bfp-pasay", "fv-pasay"}


async def _acknowledged(world: World, who: str = "citizen1", at: tuple[float, float] = HERE) -> str:
    """A fire that Fire Volunteer Pasay has acknowledged."""
    fire = await world.fire(who, at)
    answer = await world.post("fv-pasay.coordinator1", f"/incidents/{fire}/accept")
    assert answer.status_code == 200, answer.text
    await world.quiet()
    return fire


async def _sent(world: World, *people: str, to: str) -> None:
    for who in people:
        answer = await world.going(who, to)
        assert answer.status_code == 200, answer.text
    await world.quiet()


async def _going(world: World, fire: str) -> list[str]:
    """Who is still going to it, or there."""
    return [r[0] for r in await world.db.fetch(
        "select u.full_name from public.dispatch_logs d join public.users u "
        "on u.id = d.responder_id where d.area_id = $1 and d.status = 'active' order by 1",
        UUID(fire),
    )]


async def _open_again(world: World, fire: str) -> bool:
    """Acknowledged, with nothing left of the crew that didn't come."""
    row = await world.db.fetchrow(
        "select status::text, en_route_at, arrived_at from public.areas where id = $1", UUID(fire)
    )
    return tuple(row) == ("verified", None, None)


async def _actions(world: World, fire: str) -> list[str]:
    return [r[0] for r in await world.db.fetch(
        "select action from public.audit_logs where area_id = $1 "
        "and action in ('incident.withdraw', 'incident.open_again') "
        "order by created_at, action desc",
        UUID(fire),
    )]


# --------------------------------------------------------------------------- #
# "I can't go"
# --------------------------------------------------------------------------- #
async def test_a_fire_nobody_goes_to_any_more_is_open_again(world: World) -> None:
    fire = await _acknowledged(world)
    await _sent(world, "fv-pasay.responder1", to=fire)
    before = world.phones.heard()
    answer = await world.post("fv-pasay.responder1", f"/incidents/{fire}/withdraw")
    await world.quiet()
    assert (answer.status_code, answer.json()["status"]) == (200, "verified"), answer.text
    assert await _open_again(world, fire)
    assert await _actions(world, fire) == ["incident.withdraw", "incident.open_again"]

    # Its stations hear of it once more, whoever had acknowledged it too, but not the one
    # who has just said so.
    rung = world.phones.heard() - before
    assert set(rung) == {f"{s}.{p}1" for s in PASAY for p in ("coordinator", "responder")} - {
        "fv-pasay.responder1"
    }
    assert "nobody else is going" in world.phones.sent[-1].body
    # The citizen's page goes by the fire, and no alert takes back that help is coming.
    [mine] = (await world.get("citizen1", "/reports/mine")).json()
    assert mine["area_status"] == "verified"

    # Who goes next has times of their own.
    await _sent(world, "bfp-pasay.responder1", to=fire)
    assert await world.db.fetchval(
        "select a.en_route_at = d.dispatched_at from public.areas a join public.dispatch_logs d "
        "on d.area_id = a.id and d.status = 'active' where a.id = $1", UUID(fire),
    )


async def test_one_of_two_crews_can_stay_away_without_an_alarm(world: World) -> None:
    fire = await _acknowledged(world)
    await _sent(world, "fv-pasay.responder1", "bfp-pasay.responder1", to=fire)
    rung = world.phones.heard()
    answer = await world.post("fv-pasay.responder1", f"/incidents/{fire}/withdraw")
    await world.quiet()
    assert (answer.status_code, await world.status(fire)) == (200, "en_route")
    assert await _going(world, fire) == ["bfp-pasay.responder1"]
    assert world.phones.heard() == rung


async def test_only_who_is_going_can_take_it_back_and_not_once_there(world: World) -> None:
    fire = await _acknowledged(world)
    refused = await world.post("fv-pasay.responder1", f"/incidents/{fire}/withdraw")
    assert (refused.status_code, refused.json()["error"]) == (409, "not_going")
    await _sent(world, "fv-pasay.responder1", to=fire)
    there = await world.post("fv-pasay.responder1", f"/incidents/{fire}/arrived")
    assert there.status_code == 200, there.text
    refused = await world.post("fv-pasay.responder1", f"/incidents/{fire}/withdraw")
    assert (refused.status_code, refused.json()["error"]) == (409, "already_there")
    assert await world.status(fire) == "arrived"


# --------------------------------------------------------------------------- #
# One fire at a time
# --------------------------------------------------------------------------- #
async def test_going_to_another_fire_leaves_the_first(world: World) -> None:
    first = await _acknowledged(world)
    second = await _acknowledged(world, "citizen2", ELSEWHERE)
    await _sent(world, "fv-pasay.responder1", to=first)
    await _sent(world, "fv-pasay.responder1", to=second)
    assert await _open_again(world, first) and await world.status(second) == "en_route"
    assert (await _going(world, first), await _going(world, second)) == (
        [], ["fv-pasay.responder1"],
    )


async def test_a_crew_that_was_there_leaves_the_end_to_its_coordinator(world: World) -> None:
    first = await _acknowledged(world)
    second = await _acknowledged(world, "citizen2", ELSEWHERE)
    await _sent(world, "fv-pasay.responder1", to=first)
    there = await world.post("fv-pasay.responder1", f"/incidents/{first}/arrived")
    assert there.status_code == 200, there.text
    rung = world.phones.heard("incident_new", first)
    await _sent(world, "fv-pasay.responder1", to=second)
    # It was there, so nobody is called to it again.
    assert await world.status(first) == "arrived"
    assert world.phones.heard("incident_new", first) == rung
    # Another station can't end it, theirs can.
    refused = await world.post("bfp-pasay.coordinator1", f"/incidents/{first}/resolve")
    assert (refused.status_code, refused.json()["error"]) == (409, "not_going")
    for act, said in (
        ("fire-type", {"fire_type": "structural", "fire_subtype": "residential"}), ("resolve", {}),
    ):
        answer = await world.post("fv-pasay.coordinator1", f"/incidents/{first}/{act}", **said)
        assert answer.status_code == 200, answer.text
    assert await world.status(first) == "post_incident_report"


async def test_somebody_who_presses_at_two_fires_goes_to_one(world: World) -> None:
    first = await _acknowledged(world)
    second = await _acknowledged(world, "citizen2", ELSEWHERE)
    answers = await asyncio.gather(
        world.going("fv-pasay.responder1", first), world.going("fv-pasay.responder1", second)
    )
    await world.quiet()
    assert ok(answers) == [200, 200]
    assert len(await _going(world, first) + await _going(world, second)) == 1
    stages = {await world.status(first), await world.status(second)}
    assert stages == {"verified", "en_route"}


async def test_two_crews_that_change_places_do_not_wait_for_each_other(world: World) -> None:
    first = await _acknowledged(world)
    second = await _acknowledged(world, "citizen2", ELSEWHERE)
    crews = ["fv-pasay.responder1", "bfp-pasay.responder1"]
    fires = [first, second]
    for who, fire in zip(crews, fires, strict=True):
        await _sent(world, who, to=fire)
    for _ in range(4):
        fires.reverse()
        answers = await asyncio.wait_for(
            asyncio.gather(*(world.going(w, f) for w, f in zip(crews, fires, strict=True))), 10
        )
        await world.quiet()
        assert ok(answers) == [200, 200]
        for who, fire in zip(crews, fires, strict=True):
            assert (await _going(world, fire), await world.status(fire)) == ([who], "en_route")


async def test_they_go_as_their_own_organization(world: World) -> None:
    """A request could name any other, whose report was then waited for."""
    fire = await _acknowledged(world)
    answer = await world.going(
        "fv-pasay.responder1", fire, organization_id=str(uid("bfp-valenzuela"))
    )
    assert answer.status_code == 200
    assert await world.db.fetchval("select organization_id from public.dispatch_logs") == uid(
        "fv-pasay"
    )


# --------------------------------------------------------------------------- #
# Switched off
# --------------------------------------------------------------------------- #
async def test_an_account_that_is_switched_off_leaves_its_fire(world: World) -> None:
    fire = await _acknowledged(world)
    await _sent(world, "fv-pasay.responder1", to=fire)
    answer = await world.post(
        "fv-pasay.coordinator1", f"/team/responders/{uid('fv-pasay.responder1')}/deactivate"
    )
    await world.quiet()
    assert answer.status_code == 200, answer.text
    assert await _open_again(world, fire)
    assert "nobody else is going" in world.phones.sent[-1].body


@pytest.mark.parametrize("there", [False, True])
@pytest.mark.parametrize("act", ["suspend", "revoke"])
async def test_a_frozen_organization_leaves_its_fires(world: World, act: str, there: bool) -> None:
    fire = await _acknowledged(world)
    await _sent(world, "fv-pasay.responder1", "fv-pasay.coordinator1", to=fire)
    if there:
        await world.post("fv-pasay.responder1", f"/incidents/{fire}/arrived")
    station = f"/affiliates/organizations/{uid('fv-pasay')}"
    # The console says so before.
    [shown] = (await world.get("hub.admin1", f"{station}/at-fires")).json()
    assert (shown["area_id"], shown["people"], shown["on_scene"]) == (fire, 2, there)

    before = world.phones.heard()
    answer = await world.post("hub.admin1", f"{station}/{act}", reason="misconduct")
    await world.quiet()
    assert answer.status_code == 200, answer.text
    assert await _open_again(world, fire)
    # Only the station that can still come hears of it.
    assert {name.split(".")[0] for name in world.phones.heard() - before} == {"bfp-pasay"}
    assert (await world.get("hub.admin1", f"{station}/at-fires")).json() == []


async def test_another_stations_crew_goes_on_when_one_is_frozen(world: World) -> None:
    fire = await _acknowledged(world)
    await _sent(world, "fv-pasay.responder1", "bfp-pasay.responder1", to=fire)
    await world.post(
        "hub.admin1", f"/affiliates/organizations/{uid('fv-pasay')}/suspend", reason="misconduct"
    )
    await world.quiet()
    assert await world.status(fire) == "en_route"
    assert await _going(world, fire) == ["bfp-pasay.responder1"]


async def test_nobody_sets_out_for_a_station_as_it_is_frozen(world: World) -> None:
    station = f"/affiliates/organizations/{uid('fv-pasay')}"
    fire = await _acknowledged(world)
    for _ in range(4):
        frozen, going, accepted = await asyncio.wait_for(
            asyncio.gather(
                world.post("hub.admin1", f"{station}/suspend", reason="misconduct"),
                world.going("fv-pasay.responder1", fire),
                world.post("fv-pasay.coordinator1", f"/incidents/{fire}/accept"),
            ),
            10,
        )
        await world.quiet()
        assert frozen.status_code == 200, frozen.text
        assert going.status_code in (200, 403) and accepted.status_code in (200, 403, 409)
        # Whichever came first, nobody of it is on the way.
        assert await _going(world, fire) == [] and await _open_again(world, fire)
        await world.post("hub.admin1", f"{station}/restore")


# --------------------------------------------------------------------------- #
# And the clock runs on
# --------------------------------------------------------------------------- #
async def test_the_neighbours_are_asked_even_when_a_crew_gives_up_late(world: World) -> None:
    fire = await _acknowledged(world)
    await _sent(world, "fv-pasay.responder1", to=fire)
    await world.later(fire, 90)
    assert await run_station_alerts(database) == 0
    await world.post("fv-pasay.responder1", f"/incidents/{fire}/withdraw")
    await world.quiet()
    await run_station_alerts(database)
    await world.quiet()
    heard = world.phones.stations("incident_new") | world.phones.stations("incident_help")
    assert {"fv-makati", "bfp-makati"} <= heard


async def test_a_crew_whose_account_is_off_is_nobody_going(world: World) -> None:
    """As it was before v1.12.74: the row still says active."""
    fire = await _acknowledged(world)
    await _sent(world, "fv-pasay.responder1", to=fire)
    await world.db.execute(
        "update public.users set is_active = false where id = $1", uid("fv-pasay.responder1")
    )
    await world.later(fire, 10)
    await run_station_alerts(database)
    await world.quiet()
    heard = world.phones.stations("incident_new") | world.phones.stations("incident_help")
    assert "fv-makati" in heard
