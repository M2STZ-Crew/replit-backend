"""Every closed incident can be found (v1.12.75): the console listed the newest 200 and
searched among those."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest

from tests.database.world import HERE, World

WHO = "bfp-pasay.admin1"
MANY = 230


async def _closed(world: World, who: str = WHO, **query: Any) -> dict[str, Any]:
    asked = "&".join(f"{k}={v}" for k, v in query.items())
    answer = await world.get(who, f"/incidents/closed?{asked}")
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


@pytest.fixture
async def long_ago(world: World) -> str:
    """One fire, closed, and as many older ones: one a day, each of its own street."""
    fire = await world.fire()
    async with world.db.transaction():
        # Past the triggers: what it takes to close one is not at issue here.
        await world.db.execute("set local session_replication_role = replica")
        await world.db.execute(
            "update public.areas set status = 'closed', verified_at = now(), resolved_at = now(), "
            "post_incident_report_at = now(), closed_at = now() where id = $1",
            UUID(fire),
        )
        await world.db.execute(
            """
            insert into public.areas (designation, status, centroid_lat, centroid_lng,
                                      confidence_score, report_count, reported_at, verified_at,
                                      resolved_at, post_incident_report_at, closed_at, place_line)
            select 'Near Street ' || n, 'closed', $1, $2, (n % 3) * 0.4, 1,
                   now() - make_interval(days => n), now(), now(), now(), now(),
                   'Near Street ' || n || ', Barangay 76 Zone 10, '
                     || case when n % 2 = 0 then 'Pasay' else 'Makati' end
              from generate_series(1, $3::int) n
            """,
            *HERE,
            MANY,
        )
        await world.db.execute(
            """
            insert into public.area_reports (area_id, report_id)
            select a.id, (select ar.report_id from public.area_reports ar limit 1)
              from public.areas a where a.id <> $1
            """,
            UUID(fire),
        )
    return fire


async def test_the_oldest_is_found_too(world: World, long_ago: str) -> None:
    first = await _closed(world)
    assert (first["total"], len(first["items"])) == (MANY + 1, 10)
    assert first["items"][0]["id"] == long_ago, "the newest first"
    last = await _closed(world, offset=MANY)
    assert [i["designation"] for i in last["items"]] == [f"Near Street {MANY}"]

    seen = [
        i["id"]
        for page in range(5)
        for i in (await _closed(world, limit=50, offset=50 * page))["items"]
    ]
    assert len(seen) == len(set(seen)) == MANY + 1

    found = await _closed(world, q=f"street {MANY}")
    assert [i["designation"] for i in found["items"]] == [f"Near Street {MANY}"]


async def test_what_it_searches(world: World, long_ago: str) -> None:
    for q, total in {
        "Makati": MANY // 2,
        # As the console says it in Tagalog.
        f"malapit sa street {MANY}": 1,
        "14.5378°": MANY + 1,
        "  Zone   10, makati ": MANY // 2,
        # Nothing in it is a pattern.
        "%": 0,
        "_": 0,
        "Near Street 1'; drop table x": 0,
    }.items():
        assert (await _closed(world, q=q))["total"] == total, q


async def test_how_sure_it_was(world: World, long_ago: str) -> None:
    every = await _closed(world, q="street")
    assert sum(every["bands"].values()) == every["total"] == MANY
    for band, found in every["bands"].items():
        one = await _closed(world, q="street", band=band)
        assert (one["total"], one["bands"]) == (found, every["bands"]), band
        assert {i["confidence_band"] for i in one["items"]} == {band}


async def test_only_what_its_agency_sees(world: World, long_ago: str) -> None:
    assert (await _closed(world, "fv-pasay.coordinator1"))["total"] == MANY + 1
    # Nobody asked for medics, and the testing world has fires of its own.
    assert (await _closed(world, "med-pasay.responder1"))["total"] == 0
    assert (await _closed(world, "testing.coordinator1"))["total"] == 0
    assert (await world.get("citizen1", "/incidents/closed")).status_code == 403
