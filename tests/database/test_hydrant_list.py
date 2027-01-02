"""BFP's list of hydrants goes in whole, or not at all (v1.12.75), on a real database."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from tests.database.world import World

BFP = "bfp-pasay.admin1"
HEAD = "code,latitude,longitude,address,bfp_status\n"


async def _import(world: World, text: str | bytes, who: str = BFP) -> httpx.Response:
    content = text if isinstance(text, bytes) else text.encode()
    return await world.client.post(
        "/map/hydrants/import", headers=world.signed_in(who),
        files={"file": ("hydrants.csv", content, "text/csv")},
    )


async def _hydrants(world: World) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in await world.db.fetch(
        "select code, latitude, longitude, address, bfp_status::text, source "
        "from public.hydrants order by latitude, code"
    )]


async def test_the_same_file_twice_is_the_same_hydrants(world: World) -> None:
    text = (
        HEAD
        + "P-1,14.5400,121.0000,Taft Avenue,operational\n"
        + ",14.5410,121.0000,,\n"
        + "\n"
        + 'P-2,14.5420,121.0000,"Gil Puyat Avenue, corner Taft",non_operational\n'
    )
    first = await _import(world, text)
    assert (first.status_code, first.json()) == (200, {"created": 3, "updated": 0, "errors": []})
    kept = await _hydrants(world)
    assert kept == [
        ("P-1", 14.54, 121.0, "Taft Avenue", "operational", "bfp_csv"),
        (None, 14.541, 121.0, None, "unknown", "bfp_csv"),
        ("P-2", 14.542, 121.0, "Gil Puyat Avenue, corner Taft", "non_operational", "bfp_csv"),
    ]
    again = await _import(world, text)
    assert again.json() == {"created": 0, "updated": 3, "errors": []}
    assert await _hydrants(world) == kept

    # Pressed twice, or by two Admins at once.
    both = await asyncio.gather(*(
        _import(world, text.replace("14.54", "14.53").replace("P-", "Q-"), who)
        for who in (BFP, "hub.admin1")
    ))
    assert sorted(a.json()["created"] for a in both) == [0, 3]
    assert len(await _hydrants(world)) == 6


async def test_one_wrong_line_and_nothing_goes_in(world: World) -> None:
    good = "P-1,14.5400,121.0000,,operational\n"
    for line, says in {
        "P-2,999,121,,": "Row 3: no such latitude or longitude.",
        "P-2,nan,121,,": "Row 3: no such latitude or longitude.",
        "P-2,121.0,14.54,,": "Row 3: no such latitude or longitude.",  # swapped
        "P-2,,,,": "Row 3: no such latitude or longitude.",
        "P-2,14.54": "Row 3: no such latitude or longitude.",
        "P-2,14.541,121,,broken": "Row 3: no such bfp_status.",
        "P-2,41.54,121,,": "Row 3: outside Metro Manila.",
        "P-1,14.55,121,,": "Row 3: the same code as row 2.",
        ",14.54002,121,,": "Row 3: the same place as row 2.",
    }.items():
        answer = await _import(world, HEAD + good + line + "\n")
        assert answer.status_code == 400, line
        assert answer.json()["error"] == "nothing_imported"
        assert answer.json()["message"] == f"Nothing was imported. {says}"
        assert answer.json()["details"] == {"errors": [says]}
        assert await _hydrants(world) == [], line

    several = await _import(world, HEAD + good + "a,x,y,,\nb,x,y,,\nc,x,y,,\n")
    assert several.json()["message"].endswith("Row 3: no such latitude or longitude. 2 more to "
                                              "correct.")


async def test_a_file_that_is_none(world: World) -> None:
    nameless = "The first row names no column latitude and no longitude."
    windows = "code,latitude,longitude\nÑ,14.5,121\n".encode("latin-1")
    for content, says in {
        b"": nameless,
        b"code,lat,lng\nP-1,14.5,121\n": nameless,
        HEAD.encode(): "The file has no hydrants.",
        windows: "The file must be UTF-8 encoded.",
    }.items():
        answer = await _import(world, content)
        assert (answer.status_code, answer.json()["message"]) == (
            400, f"Nothing was imported. {says}",
        )
    # As Excel saves it, with the column names as people write them.
    excel = "\ufeffCode, Latitude ,LONGITUDE\r\nP-1,14.54,121\r\n"
    assert (await _import(world, excel)).json()["created"] == 1


async def test_a_hydrant_on_the_map_is_found_by_its_place(world: World) -> None:
    await world.db.execute(
        "insert into public.hydrants (code, latitude, longitude, source) values "
        "(null, 14.54000, 121, 'openstreetmap:node/1'), ('P-9', 14.54500, 121, 'manual')"
    )
    answer = await _import(
        world,
        HEAD
        + "P-1,14.54003,121,,operational\n"  # 3 m from the first, which has no code
        + "P-2,14.54503,121,,operational\n"  # 3 m from P-9, and another
        + "P-9,14.54600,121,Moved,operational\n",
    )
    assert answer.json() == {"created": 1, "updated": 2, "errors": []}, answer.text
    assert await _hydrants(world) == [
        ("P-1", 14.54003, 121.0, None, "operational", "openstreetmap:node/1"),
        ("P-2", 14.54503, 121.0, None, "operational", "bfp_csv"),
        ("P-9", 14.546, 121.0, "Moved", "operational", "bfp_csv"),
    ]

    # Two lines for one hydrant: by its code, and by where it stands today.
    answer = await _import(world, HEAD + "P-9,14.55,121,,\n,14.546,121,,\n")
    assert answer.json()["message"].endswith("Row 3: the same hydrant on the map as row 2.")
    assert ("P-9", 14.546, 121.0, "Moved", "operational", "bfp_csv") in await _hydrants(world)
