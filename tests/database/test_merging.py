"""Two fires that may be one (v1.12.74), on a real database."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import pytest

from app.db.session import database
from app.realtime.manager import manager
from app.services.map_feed import MAP_CHANNEL
from app.workers.station_alerts import run_station_alerts
from tests.database.world import HERE, World, ok, uid

# 67 m further: too far for one fire, near enough to ask.
NEXT_DOOR = (HERE[0] + 0.0006, HERE[1])


async def _two(world: World) -> tuple[str, str, str]:
    """Two fires next to each other, and the question whether they are one."""
    first = await world.fire("citizen1")
    second = await world.fire("citizen2", NEXT_DOOR)
    assert first != second
    asked = await world.db.fetchval("select id from public.area_overlaps where decision is null")
    return first, second, str(asked)


async def _merge(world: World, who: str, overlap: str):  # type: ignore[no-untyped-def]
    answer = await world.post(who, f"/areas/overlaps/{overlap}/merge")
    await world.quiet()
    return answer


@pytest.mark.parametrize("ahead", [0, 1])
@pytest.mark.parametrize("stage", ["reported", "verified", "en_route"])
async def test_the_fire_that_is_further_along_stays(
    world: World, ahead: int, stage: str
) -> None:
    *fires, overlap = await _two(world)
    if stage != "reported":
        await world.post("fv-pasay.coordinator1", f"/incidents/{fires[ahead]}/accept")
    if stage == "en_route":
        await world.going("fv-pasay.responder1", fires[ahead])
    # Where nothing tells them apart, the older one.
    stays, joins = (fires[0], fires[1]) if stage == "reported" else (fires[ahead], fires[1 - ahead])
    [shown] = (await world.get("bfp-pasay.coordinator1", "/areas/overlaps/pending")).json()
    assert (shown["area_a_id"], shown["area_b_id"]) == (stays, joins)

    assert (await _merge(world, "bfp-pasay.coordinator1", overlap)).status_code == 200
    assert (await world.status(stays), await world.status(joins)) == (stage, "merged")
    kept = await world.db.fetchrow(
        "select report_count, merged_into_area_id from public.areas where id = $1", UUID(stays)
    )
    assert (kept["report_count"], kept["merged_into_area_id"]) == (2, None)
    assert (await world.get("bfp-pasay.coordinator1", "/areas/overlaps/pending")).json() == []


async def test_every_map_and_the_audit_log_say_so(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[tuple[str, dict[str, Any]]] = []

    async def broadcast(channel: str, message: dict[str, Any], *_: Any, **__: Any) -> int:
        said.append((channel, message))
        return 0

    first, second, overlap = await _two(world)
    monkeypatch.setattr(manager, "broadcast", broadcast)
    monkeypatch.setattr(manager, "channel_size", lambda _channel: 1)
    assert (await _merge(world, "bfp-pasay.coordinator1", overlap)).status_code == 200
    on_map = {m["area"]["id"]: m["active"] for c, m in said if c == MAP_CHANNEL}
    assert on_map == {first: True, second: False}
    assert {f"incident:{first}", f"incident:{second}"} <= {c for c, _ in said}
    # Under the fire that lives on: the other has no reports left to find it by.
    logged = await world.db.fetchrow(
        "select area_id, entity_id, metadata ->> 'merged_designation' as merged, "
        "metadata ->> 'kept_designation' as kept from public.audit_logs "
        "where action = 'area.merge'"
    )
    assert (str(logged["area_id"]), str(logged["entity_id"])) == (first, second)
    assert logged["merged"] and logged["kept"]


async def test_keeping_them_apart_is_on_record_too(world: World) -> None:
    first, second, overlap = await _two(world)
    kept = await world.post("bfp-pasay.coordinator1", f"/areas/overlaps/{overlap}/keep-separate")
    assert kept.status_code == 200, kept.text
    assert await world.db.fetchval(
        "select array[area_id::text, metadata ->> 'other_area_id'] from public.audit_logs "
        "where action = 'area.keep_separate'"
    ) == [second, first]


async def test_a_fire_that_ended_a_moment_before_takes_no_other_with_it(world: World) -> None:
    first, second, overlap = await _two(world)
    rejected = await world.post(
        "fv-pasay.coordinator1", f"/incidents/{first}/reject", reason="Nothing there"
    )
    assert rejected.status_code == 200, rejected.text
    answer = await _merge(world, "bfp-pasay.coordinator1", overlap)
    assert (answer.status_code, answer.json()["error"]) == (409, "area_ended")
    assert await world.status(second) == "reported"


async def test_a_crew_that_sets_out_meanwhile_is_on_a_fire_that_goes_on(world: World) -> None:
    for n in range(5):
        north = (HERE[0] - 0.004 * n, HERE[1])
        first = await world.fire("citizen1", north)
        second = await world.fire("citizen2", (north[0] + 0.0006, north[1]))
        overlap = await world.db.fetchval(
            "select id from public.area_overlaps where decision is null"
        )
        await world.post("fv-pasay.coordinator1", f"/incidents/{second}/accept")
        merged, going = await asyncio.gather(
            _merge(world, "bfp-pasay.coordinator1", str(overlap)),
            world.going("fv-pasay.responder1", second),
        )
        assert (merged.status_code, going.status_code) == (200, 200), (merged.text, going.text)
        assert (await world.status(first), await world.status(second)) == ("merged", "en_route")
        await world.db.execute("update public.reports set reporter_id = null")


async def test_two_people_decide_and_one_decision_counts(world: World) -> None:
    for n in range(4):
        north = (HERE[0] - 0.004 * n, HERE[1])
        await world.fire("citizen1", north)
        second = await world.fire("citizen2", (north[0] + 0.0006, north[1]))
        overlap = await world.db.fetchval(
            "select id from public.area_overlaps where decision is null"
        )
        answers = await asyncio.gather(
            world.post("bfp-pasay.coordinator1", f"/areas/overlaps/{overlap}/merge"),
            world.post("fv-pasay.coordinator1", f"/areas/overlaps/{overlap}/keep-separate"),
        )
        assert ok(answers) == [200, 400]
        merged = answers[0].status_code == 200
        assert await world.status(second) == ("merged" if merged else "reported")
        assert await world.db.fetchval(
            "select decision::text from public.area_overlaps where id = $1", overlap
        ) == ("merge" if merged else "keep_separate")
        await world.db.execute("update public.reports set reporter_id = null")


async def test_crews_on_the_way_to_both_keep_them_apart(world: World) -> None:
    first, second, overlap = await _two(world)
    for fire, station in ((first, "fv-pasay"), (second, "bfp-pasay")):
        await world.post(f"{station}.coordinator1", f"/incidents/{fire}/accept")
        await world.going(f"{station}.responder1", fire)
    # Nobody is offered what can't be done, and it can't.
    assert (await world.get("bfp-pasay.coordinator1", "/areas/overlaps/pending")).json() == []
    answer = await _merge(world, "bfp-pasay.coordinator1", overlap)
    assert (answer.status_code, answer.json()["error"]) == (409, "crews_on_both")


@pytest.mark.parametrize(
    ("who", "status"),
    [
        ("bfp-pasay.coordinator1", 200),
        ("fv-pasay.admin1", 200),
        ("hub.admin1", 200),
        # Nobody asked for the police, and a Responder decides nothing.
        ("pnp-pasay.coordinator1", 403),
        ("fv-pasay.responder1", 403),
        # Another city's, which these fires haven't alerted.
        ("bfp-valenzuela.coordinator1", 403),
        ("bfp-valenzuela.admin1", 403),
        ("testing.coordinator1", 404),
        ("citizen3", 403),
    ],
)
async def test_who_decides(world: World, who: str, status: int) -> None:
    _, second, overlap = await _two(world)
    offered = await world.get(who, "/areas/overlaps/pending")
    assert (offered.status_code == 200 and len(offered.json()) == 1) is (status == 200)
    assert (await _merge(world, who, overlap)).status_code == status
    assert (await world.status(second) == "merged") is (status == 200)


async def test_what_went_on_around_the_one_goes_over_to_the_other(world: World) -> None:
    """Nobody is alerted or asked twice, and nobody who needs help is forgotten."""
    first, second, overlap = await _two(world)
    for fire, name, response in (
        (first, "citizen3", "ignore"),
        (second, "citizen3", "need_help"),
        (second, "citizen4", None),
    ):
        await world.db.execute(
            "insert into public.neighborhood_notifications "
            "(area_id, user_id, alerts_sent, last_sent_at, response, responded_at) "
            "values ($1, $2, 4, now(), $3::public.neighborhood_response, now())",
            UUID(fire), uid(name), response,
        )
    await world.db.execute(
        "insert into public.help_requests (area_id, user_id, raised_at) values ($1, $2, now())",
        UUID(second), uid("citizen3"),
    )
    # The second is acknowledged, so it stays; the first joins it.
    await world.post("fv-pasay.coordinator1", f"/incidents/{second}/accept")
    await world.post("bfp-pasay.coordinator1", f"/incidents/{first}/accept")
    await world.going("bfp-pasay.responder1", first)
    await world.quiet()
    rung = world.phones.heard()
    assert (await _merge(world, "fv-pasay.coordinator1", overlap)).status_code == 200

    # Somebody is going to the first, so that one stayed.
    kept = UUID(first)
    asked = await world.db.fetch(
        "select u.full_name, n.alerts_sent, n.response::text from "
        "public.neighborhood_notifications n join public.users u on u.id = n.user_id "
        "where n.area_id = $1 and u.full_name in ('citizen3', 'citizen4') order by 1", kept,
    )
    assert [tuple(r) for r in asked] == [("citizen3", 4, "need_help"), ("citizen4", 4, None)]
    assert await world.db.fetchval(
        "select count(*) from public.help_requests where area_id = $1", kept
    ) == 1
    acknowledged = await world.db.fetch(
        "select u.full_name, aa.is_first from public.area_acceptances aa "
        "join public.users u on u.id = aa.user_id where aa.area_id = $1 order by 1", kept,
    )
    assert [tuple(r) for r in acknowledged] == [
        ("bfp-pasay.coordinator1", True), ("fv-pasay.coordinator1", False),
    ]
    assert await run_station_alerts(database) == 0
    assert world.phones.heard() == rung


async def test_a_page_of_the_merged_fire_still_leads_to_help(world: World) -> None:
    first, second, overlap = await _two(world)
    await world.db.execute(
        "insert into public.neighborhood_notifications (area_id, user_id, alerts_sent, "
        "last_sent_at) values ($1, $2, 1, now())", UUID(second), uid("citizen3"),
    )
    await _merge(world, "bfp-pasay.coordinator1", overlap)
    answer = await world.post(
        "citizen3", "/notifications/respond", area_id=second, response="need_help"
    )
    assert answer.status_code == 200, answer.text
    assert await world.db.fetchval("select area_id from public.help_requests") == UUID(first)
    assert world.phones.stations("help_requested") == {"bfp-pasay", "fv-pasay"}
    # And a crew's directions lead on to the other one (v1.12.75).
    joined = (await world.get("fv-pasay.responder1", f"/areas/{second}")).json()
    assert (joined["status"], joined["merged_into_area_id"]) == ("merged", first)


async def test_who_reported_the_one_that_joins_hears_how_far_the_other_is(world: World) -> None:
    first, _, overlap = await _two(world)
    await world.post("fv-pasay.coordinator1", f"/incidents/{first}/accept")
    await world.going("fv-pasay.responder1", first)
    await world.quiet()
    before = world.phones.heard("incident_update")
    assert "citizen2" not in before
    await _merge(world, "bfp-pasay.coordinator1", overlap)
    after = world.phones.heard("incident_update")
    assert (after - before) == {"citizen2": 1}
    [push] = [p for p in world.phones.sent if p.type == "incident_update" and "citizen2" in p.to]
    assert (push.area, push.sound) == (first, "on_route")


async def test_a_report_that_comes_in_meanwhile_is_with_the_one_that_stays(world: World) -> None:
    for n in range(4):
        north = (HERE[0] - 0.004 * n, HERE[1])
        first = await world.fire("citizen1", north)
        await world.fire("citizen2", (north[0] + 0.0006, north[1]))
        overlap = await world.db.fetchval(
            "select id from public.area_overlaps where decision is null"
        )
        merged, third = await asyncio.gather(
            world.post("bfp-pasay.coordinator1", f"/areas/overlaps/{overlap}/merge"),
            world.report("citizen3", (north[0] + 0.0006, north[1])),
        )
        await world.quiet()
        assert ok([merged, third]) == [200, 201]
        # Nobody's report is with a fire that is no more.
        assert await world.db.fetchval(
            "select count(*) from public.area_reports ar join public.areas a on a.id = ar.area_id "
            "where a.status = 'merged'"
        ) == 0
        assert await world.status(first) == "reported"
        await world.db.execute("update public.reports set reporter_id = null")
