"""What a record calls the water a fire was fought with (v1.12.61).

Of the 1,274 hydrants 1,254 have only their city for an address, and next to
none a code. "Pasig City" names a city, not a hydrant, and every hydrant in it
alike: a record says how far such a one is from the fire. The app's form says
the same from 2.0.5 (``WaterSource.recordName``).
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from app.db.session import Database
from app.schemas.post_incident_report import WaterUsed

# As long as a report lets a name be.
_LONGEST = 200


def hydrant_code_sql(table: str) -> str:
    """Its code. Two are coded "HYDRANT" on the map, which is no code."""
    return f"case when btrim({table}.code) !~* '^(hydrant)?$' then btrim({table}.code) end"


def hydrant_place_sql(table: str) -> str:
    """The hydrant's address when it says more than the city; else null."""
    return f"case when {table}.address like '%,%' then btrim({table}.address) end"


def source_name_sql(source: str) -> str:
    """Its name in a record: over ``h``, ``c`` and ``b``, which
    ``source_joins_sql`` finds, and the fire ``a``."""
    metres = "round(extensions.ST_Distance(h.location, a.centroid))::int"
    return f"""left(coalesce(
                   case when h.id is not null then
                       coalesce({hydrant_code_sql("h")}, 'Fire hydrant') || coalesce(
                           ' · ' || {hydrant_place_sql("h")},
                           ', ' || case when {metres} < 1000 then {metres} || ' m'
                                        else round({metres} / 1000.0, 1) || ' km' end
                                || ' from the fire')
                   end,
                   nullif(concat_ws(' · ', nullif(btrim(c.code), ''),
                                    nullif(btrim(c.name), '')), ''),
                   nullif(btrim(b.name), ''),
                   case {source}.source_type when 'hydrant' then 'Fire hydrant'
                        when 'cistern' then 'Underground cistern'
                        else 'Body of water' end), {_LONGEST})"""


def source_joins_sql(source: str) -> str:
    """Finds the row that ``{source}.source_type`` and ``source_id`` point to."""
    return f"""left join public.hydrants h
                 on {source}.source_type = 'hydrant' and h.id = {source}.source_id
          left join public.underground_cisterns c
                 on {source}.source_type = 'cistern' and c.id = {source}.source_id
          left join public.bodies_of_water b
                 on {source}.source_type = 'body_of_water' and b.id = {source}.source_id"""


_ON_THE_MAP_SQL = f"""
    select s.n, {source_name_sql("s")} as name
      from unnest($2::text[], $3::uuid[]) with ordinality as s(source_type, source_id, n)
      join public.areas a on a.id = $1
          {source_joins_sql("s")}
     where coalesce(h.id, c.id, b.id) is not null
"""


async def named_by_the_map(
    db: Database, area_id: UUID, used: Sequence[WaterUsed]
) -> list[WaterUsed]:
    """The sources in a team's report, each called what the map calls it: an
    app before 2.0.5 sends a hydrant's city. One the map doesn't have keeps the
    team's words."""
    if not any(source.source_id for source in used):
        return list(used)
    rows = await db.fetch(
        _ON_THE_MAP_SQL,
        area_id,
        [source.source_type for source in used],
        [source.source_id for source in used],
    )
    names = {row["n"]: row["name"] for row in rows}
    return [
        source.model_copy(update={"name": names.get(n, source.name)})
        for n, source in enumerate(used, start=1)
    ]
