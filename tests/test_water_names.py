"""What a record calls the water a fire was fought with (v1.12.61; hermetic).

1,254 of the 1,274 hydrants have only a city for an address, so a CIAR said
"Water used: Pasig City". The queries themselves were run against the live map
before this shipped; here they are held to one rule.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from app.api.routes import field_requests
from app.schemas.post_incident_report import WaterUsed
from app.services import ciar_parts, incident_records, water_names

_AREA = uuid4()


def test_every_record_names_a_source_by_the_same_rule() -> None:
    names = water_names.source_name_sql("l")
    assert names in incident_records.water_used_sql("true")
    assert water_names.source_joins_sql("l") in incident_records.water_used_sql("true")
    assert water_names.source_name_sql("s") in water_names._ON_THE_MAP_SQL
    # The console's nearest water has its distance beside the name already.
    nearest = field_requests._NEAREST_WATER_SQL
    for part in (water_names.hydrant_code_sql("h"), water_names.hydrant_place_sql("h")):
        assert part in names and part in nearest
    assert "nullif(btrim(h.address), '')" not in nearest


class _Map:
    """The map, by a source's place in the list it was asked about."""

    def __init__(self, names: dict[int, str]) -> None:
        self.names = names
        self.asked = 0

    async def fetch(self, _query: str, *_args: Any) -> list[dict[str, Any]]:
        self.asked += 1
        return [{"n": n, "name": name} for n, name in self.names.items()]


def _used(name: str, **more: Any) -> WaterUsed:
    return WaterUsed(source_type="hydrant", name=name, **more)


async def test_what_the_map_has_gets_its_name_and_the_rest_keeps_its_own() -> None:
    used = [_used("Pasig City", source_id=uuid4(), worked=False), _used("By the chapel")]
    named = await water_names.named_by_the_map(
        _Map({1: "Fire hydrant, 225 m from the fire"}), _AREA, used  # type: ignore[arg-type]
    )
    assert [w.name for w in named] == ["Fire hydrant, 225 m from the fire", "By the chapel"]
    assert named[0].source_id == used[0].source_id and named[0].worked is False


async def test_a_report_with_no_source_from_the_map_asks_it_nothing() -> None:
    nothing = _Map({})
    for used in ([], [_used("By the chapel")]):
        assert await water_names.named_by_the_map(nothing, _AREA, used) == used  # type: ignore[arg-type]
    assert nothing.asked == 0


def test_two_teams_that_used_one_hydrant_used_one_hydrant() -> None:
    """By which hydrant it is: two can be as far from the fire as each other."""
    here, there = str(uuid4()), str(uuid4())
    name = "Fire hydrant, 225 m from the fire"

    def report(*sources: str) -> dict[str, Any]:
        return {
            "water_used": [
                {"source_type": "hydrant", "source_id": s, "name": name, "worked": True}
                for s in sources
            ]
        }

    merged = ciar_parts._merged_water([report(here), report(here, there)])
    assert [w["source_id"] for w in merged] == [here, there]
    # A source written down without the map is told apart by its words.
    by_hand = {"water_used": [{"source_type": "hydrant", "name": "By the chapel"}]}
    assert len(ciar_parts._merged_water([by_hand, by_hand])) == 1
