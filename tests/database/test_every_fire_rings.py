"""Every fire rings, once, in the right city (v1.12.74), on a real database."""

from __future__ import annotations

import asyncio
from uuid import UUID

import pytest

from app.db.session import database
from app.realtime.manager import manager
from app.workers.station_alerts import ring_what_was_not, tell_waiting
from tests.database.world import CITIES, HERE, World, add_person, ok, uid

PASAY = {"bfp-pasay", "fv-pasay"}


async def test_a_fire_rings_its_own_citys_stations_once(world: World) -> None:
    fire = await world.fire()
    assert world.phones.stations() == PASAY
    assert set(world.phones.heard().values()) == {1}
    assert await world.status(fire) == "reported"


# --------------------------------------------------------------------------- #
# One fire, however many report it, and whenever
# --------------------------------------------------------------------------- #
async def test_six_reports_in_the_same_moment_are_one_fire(world: World) -> None:
    answers = await asyncio.gather(*(world.report(f"citizen{n}") for n in range(1, 7)))
    await world.quiet()
    assert ok(answers) == [201] * 6
    assert await world.fires() == ["reported"]
    assert await world.db.fetchval("select report_count from public.areas") == 6
    assert world.phones.stations() == PASAY and set(world.phones.heard().values()) == {1}


async def test_a_phone_that_sends_twice_has_one_report(world: World) -> None:
    answers = await asyncio.gather(*(world.report("citizen1") for _ in range(3)))
    assert ok(answers) == [201, 409, 409]
    refused = next(a for a in answers if a.status_code == 409).json()
    assert refused["error"] == "report_in_progress"
    assert await world.db.fetchval("select count(*) from public.reports") == 1


@pytest.mark.parametrize(("minutes", "joined"), [(6, True), (90, True), (200, False)])
async def test_a_fire_the_crews_are_at_takes_in_a_late_report(
    world: World, minutes: int, joined: bool
) -> None:
    fire = await world.fire()
    await world.post("bfp-pasay.coordinator1", f"/incidents/{fire}/accept")
    await world.quiet()
    rung = world.phones.heard()
    await world.later(fire, minutes)
    answer = await world.report("citizen2")
    await world.quiet()
    # One that everybody forgot to close takes in none: nobody would hear of it.
    assert (answer.json()["area_id"] == fire) is joined
    assert (world.phones.heard() == rung) is joined


async def test_a_crew_that_is_still_there_keeps_its_fire_open(world: World) -> None:
    fire = await world.fire()
    await world.post("bfp-pasay.coordinator1", f"/incidents/{fire}/accept")
    await world.later(fire, 200)
    await world.db.execute(
        "insert into public.responder_locations (responder_id, area_id, lat, lng, captured_at) "
        "values ($1, $2, $3, $4, now())",
        uid("bfp-pasay.responder1"), UUID(fire), *HERE,
    )
    assert (await world.report("citizen2")).json()["area_id"] == fire


async def test_a_second_report_of_a_fire_nobody_answered_rings_again(world: World) -> None:
    fire = await world.fire()
    await world.later(fire, 6)
    assert (await world.report("citizen2")).json()["area_id"] == fire
    await world.quiet()
    assert world.phones.stations() == PASAY and set(world.phones.heard().values()) == {2}


# --------------------------------------------------------------------------- #
# Whatever stumbles on the way
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("table", ["notifications", "area_alerts", "coordinator_pings", "users"])
async def test_a_statement_that_fails_keeps_no_station_from_ringing(
    world: World, table: str
) -> None:
    await world.refuse(table)
    fire = await world.fire()
    assert PASAY <= world.phones.stations()
    assert set(world.phones.heard(area=fire).values()) == {1}


async def test_an_alarm_the_server_never_rang_is_rung_by_the_clock(world: World) -> None:
    fire = await world.fire()
    world.phones.sent.clear()
    # As if the server had stopped between saving the fire and ringing for it.
    await world.db.execute("delete from public.area_alerts")
    await world.later(fire, 1)
    assert await ring_what_was_not(database) == 1
    assert world.phones.stations() == PASAY
    assert "citizen1" not in world.phones.heard()
    assert await ring_what_was_not(database) == 0, "once"


async def test_when_google_is_back_the_alarm_rings(world: World) -> None:
    world.phones.down = True
    fire = await world.fire()
    world.phones.down = False
    assert world.phones.sent == []
    await world.later(fire, 1)
    await ring_what_was_not(database)
    assert PASAY <= world.phones.stations()
    assert set(world.phones.heard().values()) == {1}


async def test_a_report_is_saved_with_its_fire_or_not_at_all(world: World) -> None:
    await world.refuse("area_reports", times=1)
    # A 5xx: the app keeps the report and sends it again.
    assert (await world.report("citizen1")).status_code == 500
    assert await world.db.fetchval("select count(*) from public.reports") == 0
    assert await world.fires() == []
    # The phone sends it again.
    assert (await world.report("citizen1")).status_code == 201


async def test_without_room_for_the_photo_the_fire_is_reported(world: World) -> None:
    world.storage.refuses = 99
    fire = await world.fire()
    assert world.phones.stations() == PASAY
    assert world.storage.tries == 3
    shown = await world.get("bfp-pasay.coordinator1", f"/incidents/{fire}/reports")
    assert shown.status_code == 200
    assert [r["photo_url"] for r in shown.json()] == [None]


async def test_a_photo_refused_once_is_stored_a_moment_later(world: World) -> None:
    world.storage.refuses = 1
    await world.fire()
    assert len(world.storage.kept) == 1


async def test_a_reject_never_takes_a_report_nobody_has_seen_with_it(world: World) -> None:
    for n in range(4):
        at = (HERE[0] - 0.002 * n, HERE[1])
        fire = await world.fire("citizen1", at)
        rejected, second = await asyncio.gather(
            world.post(
                "bfp-pasay.coordinator1", f"/incidents/{fire}/reject",
                reason="prank", reports_seen=1,
            ),
            world.report("citizen2", at),
        )
        await world.quiet()
        assert second.status_code == 201
        theirs = second.json()["area_id"]
        assert await world.status(theirs) == "reported", "still to be answered"
        if rejected.status_code == 200:
            assert theirs != fire
        else:
            assert rejected.json()["error"] == "new_report" and theirs == fire
        assert PASAY <= {name.split(".")[0] for name in world.phones.heard(area=theirs)}
        await world.db.execute(
            "update public.areas set status = 'rejected' where status = 'reported'"
        )


async def test_a_reject_from_an_old_page_calls_no_crew_off(world: World) -> None:
    """It still said "Reported" while the live line was down (v1.12.75)."""
    fire = await world.fire()
    reject = f"/incidents/{fire}/reject"
    await world.post("fv-pasay.coordinator1", f"/incidents/{fire}/accept")
    await world.going("fv-pasay.responder1", fire)
    for before in ("reported", "verified"):
        old = await world.post(
            "fv-pasay.coordinator1", reject, reason="prank", status_seen=before
        )
        assert (old.status_code, old.json()["error"]) == (409, "moved_on"), before
    assert await world.status(fire) == "en_route"
    now = await world.post(
        "fv-pasay.coordinator1", reject, reason="prank", status_seen="en_route"
    )
    assert now.status_code == 200 and await world.status(fire) == "rejected"


async def test_a_crew_that_turned_back_is_no_news(world: World) -> None:
    """The page knows more than is so by now: nobody is called off."""
    fire = await world.fire()
    await world.post("fv-pasay.coordinator1", f"/incidents/{fire}/accept")
    answer = await world.post(
        "fv-pasay.coordinator1", f"/incidents/{fire}/reject",
        reason="prank", status_seen="en_route",
    )
    assert answer.status_code == 200, answer.text


# --------------------------------------------------------------------------- #
# Where, and how many
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("at", [(0.0, 0.0), (35.68, 139.69), (14.0, 121.0)])
async def test_a_place_outside_metro_manila_rings_nobody(
    world: World, at: tuple[float, float]
) -> None:
    answer = await world.report("citizen1", at)
    assert answer.status_code == 400 and answer.json()["error"] == "outside_metro_manila"
    assert world.phones.sent == [] and await world.fires() == []


async def test_a_boat_in_the_bay_is_the_nearest_citys(world: World) -> None:
    south, west, *_ = CITIES["Pasay"]
    assert (await world.report("citizen1", (south + 0.01, west - 0.01))).status_code == 201
    await world.quiet()
    assert world.phones.stations() == PASAY


async def test_600_phones_all_ring(world: World) -> None:
    for n in range(600):
        await add_person(world.db, f"bfp-pasay.crew{n}", "response_team", "bfp", "bfp-pasay")
    await world.fire()
    heard = world.phones.heard()
    assert sum(1 for name in heard if ".crew" in name) == 600 and set(heard.values()) == {1}


# --------------------------------------------------------------------------- #
# Nobody there
# --------------------------------------------------------------------------- #
async def _no_phone_signed_in(world: World) -> None:
    await world.db.execute(
        "delete from public.device_tokens d using public.users u "
        "where u.id = d.user_id and u.role in ('sub_admin', 'response_team')"
    )


async def test_with_no_phone_to_ring_the_reporter_is_told_to_call_911(world: World) -> None:
    await _no_phone_signed_in(world)
    answer = await world.report("citizen1")
    await world.quiet()
    assert answer.json()["stations_reached"] == 0
    [told] = [p for p in world.phones.sent if p.type == "report_unanswered"]
    assert told.to == ["citizen1"] and "911" in told.title + told.body
    seen = await world.get("citizen1", f"/areas/{answer.json()['area_id']}")
    assert seen.json()["stations_reached"] == 0


@pytest.mark.parametrize(
    ("unanswered", "told"), [(1, {}), (2, {"citizen1": 1})], ids=["awake", "asleep"]
)
async def test_an_open_console_counts_while_it_is_awake(
    world: World, unanswered: int, told: dict[str, int]
) -> None:
    """The hub's rings for every fire, and here it is all there is (v1.12.76)."""
    await _no_phone_signed_in(world)
    console = await world.line("hub.admin1")
    await console.say(action="ping")
    for _ in range(unanswered):
        manager.pinged(*manager.lines())
    answer = await world.report("citizen1")
    await world.quiet()
    assert (answer.json()["stations_reached"] == 0) is bool(told)
    assert world.phones.heard("report_unanswered") == told


async def test_a_phone_that_keeps_replit_quiet_does_not_count(world: World) -> None:
    await world.db.execute("update public.device_tokens set alerts_on = false")
    answer = await world.report("citizen1")
    await world.quiet()
    assert world.phones.heard()["bfp-pasay.responder1"] == 1
    assert answer.json()["stations_reached"] == 0


async def test_with_a_station_reached_nobody_is_told_so(world: World) -> None:
    answer = await world.report("citizen1")
    await world.quiet()
    assert answer.json()["stations_reached"] == 4
    assert world.phones.heard("report_unanswered") == {}


async def test_after_six_minutes_without_an_answer_the_reporter_is_told(world: World) -> None:
    fire = await world.fire()
    assert await tell_waiting(database) == 0
    await world.later(fire, 7)
    assert [await tell_waiting(database) for _ in range(2)] == [1, 0]
    assert world.phones.heard("report_unanswered") == {"citizen1": 1}


async def test_an_acknowledged_fire_is_no_reason_to_call_911(world: World) -> None:
    fire = await world.fire()
    await world.post("bfp-pasay.coordinator1", f"/incidents/{fire}/accept")
    await world.later(fire, 7)
    assert await tell_waiting(database) == 0


# --------------------------------------------------------------------------- #
# The server itself
# --------------------------------------------------------------------------- #
async def test_a_server_that_started_without_its_database_finds_it(world: World) -> None:
    await database.disconnect()
    database._tried_at = float("-inf")
    assert (await world.client.get("/health/ready")).status_code == 200
    assert (await world.report("citizen1")).status_code == 201


@pytest.mark.parametrize("says", [True, False, None])
async def test_a_phone_says_whether_it_may_alert(world: World, says: bool | None) -> None:
    extra = {} if says is None else {"alerts_on": says}
    answer = await world.post(
        "bfp-pasay.responder1", "/devices",
        fcm_token="tok-bfp-pasay.responder1", platform="android", app_version="2.0.17", **extra,
    )
    assert answer.status_code == 201
    row = await world.db.fetchrow(
        "select alerts_on from public.device_tokens where fcm_token = 'tok-bfp-pasay.responder1'"
    )
    assert row["alerts_on"] is says
