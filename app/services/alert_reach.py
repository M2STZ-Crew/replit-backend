"""Which stations a fire alerts, and when others join in (v1.12.69).

RepLiT grows from Pasay to all 17 cities, and a new fire rang every station of
the asked agencies, wherever in Metro Manila. 27 December 2026, answered:

- **first** (:data:`OWN_CITY`): the stations of the fire's own city and of any
  city whose border is less than 1 km away. Where none of those has such a
  station on RepLiT, the nearest city that has one, at once;
- **when help is needed** (:data:`NEIGHBOURS`): the cities that touch the fire's
  own. No fire station acknowledged it after 3 minutes, no fire crew is on the
  way after 8, the alarm is 2nd or higher, or someone asks for more units;
- **still nobody** 3 minutes later, or a 4th alarm (:data:`EVERYONE`): all of
  Metro Manila;
- until then the others see the fire in their list and on their map without a
  sound, and may go and help;
- a station without a city, and the central hub: every fire at once, as before.

An agency that only a later report asks for, or the reporter with "Need more
help?", is alerted by the same rules from then on (v1.12.71). It heard nothing
before: only a fire's first report sounded an alarm.

What was alerted is kept in public.area_alerts, a row for each agency and step
(migration 20261229090000). Whoever adds the row sends the alert, so a step goes
out once. A fire without a row alerted everyone: one from before v1.12.69, or
one whose steps could not be written. A fire up to 2 km outside Metro Manila is
the nearest city's (v1.12.74); only a practice fire can be farther out, and
alerts everyone. Practice fires and stations follow the same rules among
themselves.

A step is written down before it rings, and confirmed when the phones have it
(v1.12.74, migration 20261231120000): one that is not confirmed is rung again
(incident_notify.ring_unsent), because something stopped it on the way. It says
how many phones and open consoles took it, so that nobody waits for a station
that no alarm has reached.

The rules are plain functions here; app/services/incident_notify.py sends, and
app/workers/station_alerts.py watches the clock.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, get_args
from uuid import UUID

from app.core.logging import get_logger
from app.db.session import Database
from app.schemas.auth import AuthenticatedUser
from app.schemas.common import City
from app.services.access import acting_agency
from app.services.incident import COORDINATING_AGENCIES
from app.services.org_standing import not_frozen_sql
from app.services.place_names import EDGE_M
from app.services.practice import org_kind_sql, recipients_sql

log = get_logger(__name__)

# How far a fire's alert has gone (area_alerts.reach).
OWN_CITY = 1
NEIGHBOURS = 2
EVERYONE = 3

# A city whose border is closer than this is alerted with the fire's own. The
# answer's own number ("from 200m to 1km"): at 1 km, 60% of Metro Manila's
# barangays and 97% of Pasay's are close to another city.
BORDER_M = 1000.0
# An inexact place alerts the cities as far as the fire may really be, and no
# farther than this.
INEXACT_M = 5000.0

# Seconds from a fire's first alert until its neighbours are alerted because
# nobody answered, and from theirs until everyone is.
UNACKNOWLEDGED_S = 180
NOBODY_GOING_S = 480
STILL_NOBODY_S = 180
# The clock widens no alert older than this: a server that slept through it
# would ring for a fire long looked after.
CLOCK_STOPS_S = 3600
# How often a step that does not go out is rung, the first time included.
MOST_TRIES = 6

CITIES: tuple[str, ...] = get_args(City)

# The cities whose outlines touch (public.barangays, within 100 m).
TOUCHING: dict[str, frozenset[str]] = {
    "Caloocan": frozenset({"Malabon", "Manila", "Navotas", "Quezon City", "Valenzuela"}),
    "Las Piñas": frozenset({"Muntinlupa", "Parañaque"}),
    "Makati": frozenset({"Mandaluyong", "Manila", "Pasay", "Taguig"}),
    "Malabon": frozenset({"Caloocan", "Navotas", "Valenzuela"}),
    "Mandaluyong": frozenset(
        {"Makati", "Manila", "Pasig", "Quezon City", "San Juan", "Taguig"}
    ),
    "Manila": frozenset(
        {"Caloocan", "Makati", "Mandaluyong", "Navotas", "Pasay", "Quezon City", "San Juan"}
    ),
    "Marikina": frozenset({"Pasig", "Quezon City"}),
    "Muntinlupa": frozenset({"Las Piñas", "Parañaque", "Taguig"}),
    "Navotas": frozenset({"Caloocan", "Malabon", "Manila"}),
    "Parañaque": frozenset({"Las Piñas", "Muntinlupa", "Pasay", "Taguig"}),
    "Pasay": frozenset({"Makati", "Manila", "Parañaque", "Taguig"}),
    "Pasig": frozenset({"Mandaluyong", "Marikina", "Pateros", "Quezon City", "Taguig"}),
    "Pateros": frozenset({"Pasig", "Taguig"}),
    "Quezon City": frozenset(
        {"Caloocan", "Mandaluyong", "Manila", "Marikina", "Pasig", "San Juan", "Valenzuela"}
    ),
    "San Juan": frozenset({"Mandaluyong", "Manila", "Quezon City"}),
    "Taguig": frozenset(
        {"Makati", "Mandaluyong", "Muntinlupa", "Parañaque", "Pasay", "Pasig", "Pateros"}
    ),
    "Valenzuela": frozenset({"Caloocan", "Malabon", "Quezon City"}),
}

# BFP sets these; positive fire alarm and 1st alarm stay with the city.
_REACH_OF_ALARM = {
    "second_alarm": NEIGHBOURS,
    "third_alarm": NEIGHBOURS,
    "fourth_alarm": EVERYONE,
    "fifth_alarm": EVERYONE,
    "general_alarm": EVERYONE,
}


# --------------------------------------------------------------------------- #
# What the rules work on
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Place:
    """Where a fire is among the cities."""

    city: str
    # Every city and how many metres away it is, the nearest first.
    distances: tuple[tuple[str, float], ...] = ()
    # How exact its place is, in metres; None: not known. A phone that gives
    # only an approximate location is up to 2 km off, in another city.
    accuracy: float | None = None

    @property
    def close(self) -> frozenset[str]:
        """Its own city, and any whose border is less than BORDER_M away, or as
        far as the fire may really be."""
        around = max(BORDER_M, min(self.accuracy or 0.0, INEXACT_M))
        return frozenset({self.city, *(c for c, metres in self.distances if metres < around)})

    def nearest(self, among: Collection[str]) -> frozenset[str]:
        """The nearest of these cities, or none if there are none."""
        found = next((c for c, _ in self.distances if c in among), None)
        return frozenset() if found is None else frozenset({found})


@dataclass(frozen=True)
class Person:
    """A Coordinator, Responder or Admin, as a fire's alerts see them."""

    id: UUID
    agency: str
    # Their station's city. None: it has none, or is the central hub, and hears
    # every fire.
    city: str | None = None
    role: str = ""
    # They or their organization acknowledged this fire, or are going to it.
    on_it: bool = False

    @classmethod
    def of(cls, row: Any) -> Person:
        return cls(
            id=row["id"],
            agency=row["agency_type"],
            city=row.get("city"),
            role=row.get("role") or "",
            on_it=bool(row.get("on_it")),
        )


@dataclass(frozen=True)
class Step:
    """One row of public.area_alerts."""

    agency: str
    reach: int
    # The cities alerted then; None: all of Metro Manila.
    cities: frozenset[str] | None
    reason: str = "new"
    alerted_at: datetime | None = None


@dataclass(frozen=True)
class Alerted:
    """The stations a fire has alerted so far. Without a step: everyone."""

    steps: tuple[Step, ...] = ()

    @property
    def agencies(self) -> list[str]:
        return sorted({step.agency for step in self.steps})

    def reach_of(self, agency: str) -> int:
        return max((s.reach for s in self.steps if s.agency == agency), default=0)

    @property
    def later(self) -> frozenset[str]:
        """The agencies that were asked for only after the fire's first alert."""
        first: dict[str, datetime] = {}
        for s in self.steps:
            if s.alerted_at is not None:
                first[s.agency] = min(s.alerted_at, first.get(s.agency, s.alerted_at))
        start = min(first.values(), default=None)
        return frozenset(agency for agency, at in first.items() if at != start)

    def cities_of(self, agency: str) -> frozenset[str]:
        """The cities where this agency was alerted, by name."""
        return frozenset(c for s in self.steps if s.agency == agency for c in s.cities or ())

    def steps_for(self, agency: str | None, city: str | None) -> list[Step]:
        """The steps that alerted this agency's stations in this city; without a
        city, all of the agency's.

        An agency that nobody asked for has no step of its own, but an Admin's
        console lists every fire: for it, whether the first alert went there.
        """
        steps = [s for s in self.steps if s.agency == agency]
        if not steps:
            first = min((s.reach for s in self.steps), default=0)
            steps = [s for s in self.steps if s.reach == first]
        return [s for s in steps if city is None or s.cities is None or city in s.cities]

    def includes(self, agency: str | None, city: str | None) -> bool:
        """Whether this agency's stations in this city were alerted."""
        return city is None or not self.steps or bool(self.steps_for(agency, city))


def service_of(agency: str) -> str:
    """Fire Volunteer and BFP are one service: they answer each other's fires."""
    return "fire" if agency in COORDINATING_AGENCIES else agency


# --------------------------------------------------------------------------- #
# The rules
# --------------------------------------------------------------------------- #
def first_cities(place: Place, staffed: Collection[str]) -> frozenset[str]:
    """The cities a new fire alerts. ``staffed`` have a station whose people can
    go; if none of the fire's own is among them, the nearest that is joins."""
    chosen = place.close
    return chosen if chosen & set(staffed) else chosen | place.nearest(staffed)


def next_cities(place: Place, staffed: Collection[str], told: Collection[str]) -> frozenset[str]:
    """The cities alerted next when help is needed: those that touch the fire's
    own; if none of them has a station that was not told yet, the nearest one."""
    waiting = set(staffed) - set(told)
    chosen = TOUCHING.get(place.city, frozenset()) - set(told)
    return chosen if chosen & waiting else chosen | place.nearest(waiting)


def reach_by_alarm(level: str | None) -> int:
    """How far an alarm level alerts: a 2nd alarm the neighbouring cities, a 4th
    all of Metro Manila."""
    return _REACH_OF_ALARM.get(level or "", OWN_CITY)


def reach_by_clock(
    age: float, since_neighbours: float | None, *, acknowledged: bool, going: bool
) -> tuple[int, str]:
    """How far a fire that waits is alerted by now, and why.

    ``age`` is the seconds since its first alert, ``since_neighbours`` since the
    neighbouring cities were alerted (None: not yet). Only the fire service
    counts: whether one of its stations acknowledged it, and whether one of its
    crews is going or went.
    """
    if going:
        return OWN_CITY, "new"
    wait, reason = (
        (NOBODY_GOING_S, "nobody_going")
        if acknowledged
        else (UNACKNOWLEDGED_S, "unacknowledged")
    )
    if age < wait:
        return OWN_CITY, "new"
    # Everyone only after the neighbours have had their three minutes too.
    if (
        since_neighbours is not None
        and since_neighbours >= STILL_NOBODY_S
        and age >= wait + STILL_NOBODY_S
    ):
        return EVERYONE, reason
    return NEIGHBOURS, reason


def step_cities(
    reach: int,
    agencies: Iterable[str],
    people: Collection[Person],
    consoles: Collection[tuple[str, str]],
    place: Place | None,
    alerted: Alerted | None = None,
) -> dict[str, frozenset[str] | None]:
    """The cities each agency is alerted in at this step (None: everyone).

    ``consoles`` are the (agency, city) pairs with an Admin: their console rings
    there, but it takes people with a phone to count as staffed. Only cities
    where somebody hears it are named, so no screen says a city was alerted
    where nobody is on RepLiT.
    """
    before = alerted or Alerted()
    step: dict[str, frozenset[str] | None] = {}
    for agency in agencies:
        service = service_of(agency)
        staffed = {p.city for p in people if p.city and service_of(p.agency) == service}
        there = staffed | {city for owner, city in consoles if service_of(owner) == service}
        told = before.cities_of(agency)
        if place is None or reach == EVERYONE:
            step[agency] = None if place is None or there - told else frozenset()
        elif reach == NEIGHBOURS:
            step[agency] = next_cities(place, staffed, told) & there
        else:
            step[agency] = first_cities(place, staffed) & there
    return step


# --------------------------------------------------------------------------- #
# The database
# --------------------------------------------------------------------------- #
def city_sql(org: str = "o") -> str:
    """The city an organization's people are alerted by (``public.organizations``
    as ``org``): none for the central hub, which hears every fire. Through
    to_jsonb: without migration 20261229090000 no station has one."""
    return f"case when {org}.is_central_hub then null else to_jsonb({org}) ->> 'city' end"


# A fire's own city is its barangay's; just outside Metro Manila it is the nearest
# one's (v1.12.74). It is as exact as its best report.
_PLACE_SQL = f"""
with spot as (
  select a.id, a.barangay_pcode,
         extensions.ST_Transform(
           extensions.ST_SetSRID(
             extensions.ST_MakePoint(a.centroid_lng::float8, a.centroid_lat::float8), 4326),
           32651) as g
    from public.areas a
   where a.id = $1
),
fire as (
  select spot.g, coalesce(own.city, near.city) as city,
         (select min(r.device_gps_accuracy_m)
            from public.area_reports ar join public.reports r on r.id = ar.report_id
           where ar.area_id = spot.id and r.device_gps_accuracy_m >= 0) as accuracy
    from spot
    left join public.barangays own on own.pcode = spot.barangay_pcode
    left join lateral (
      select b.city from public.barangays b
       where own.pcode is null and extensions.ST_DWithin(b.geom, spot.g, {EDGE_M})
       order by extensions.ST_Distance(b.geom, spot.g)
       limit 1
    ) near on true
)
select fire.city as own, fire.accuracy, b.city,
       min(extensions.ST_Distance(b.geom, fire.g)) as metres
  from public.barangays b cross join fire
 where fire.city is not null
 group by fire.city, fire.accuracy, b.city
 order by metres, b.city
"""

_CONSOLES_SQL = """
select distinct o.agency_type::text as agency_type, {city} as city
  from public.organizations o
 where {kind}
   and exists (select 1 from public.users u
                where u.primary_org_id = o.id and u.role = 'admin' and u.is_active
                  and {standing})
"""

_STEPS_SQL = """
select al.area_id, al.agency::text as agency, al.reach, al.cities, al.reason, al.alerted_at
  from public.area_alerts al
 where al.area_id = any($1::uuid[])
 order by al.reach, al.agency
"""

# Written down, and not confirmed yet: sent_at has a default for a server that
# does not know the column (v1.12.73), which rings right after it writes.
_RECORD_SQL = """
insert into public.area_alerts (area_id, agency, reach, cities, reason, sent_at)
select $1, x.agency::public.agency_type, $2, x.cities, $3, null
  from jsonb_to_recordset($4::text::jsonb) as x(agency text, cities text[])
on conflict (area_id, agency, reach) do nothing
returning agency::text as agency
"""

# The phones have it: how many took it. Rung again, the most at any one time.
_CONFIRM_SQL = """
update public.area_alerts al
   set sent_at = now(), reached = greatest(coalesce(al.reached, 0), x.reached)
  from jsonb_to_recordset($3::text::jsonb) as x(agency text, reached integer)
 where al.area_id = $1 and al.reach = $2 and al.agency::text = x.agency
"""

# The steps of a fire that were written down and never confirmed, for the one
# call that takes them on, a few times at most.
_UNSENT_SQL = """
update public.area_alerts al
   set tries = al.tries + 1, tried_at = now()
 where al.area_id = $1 and al.sent_at is null and al.tries < $2
   and coalesce(al.tried_at, al.alerted_at) <= now() - make_interval(secs => $3::float8)
returning al.agency::text as agency, al.reach, al.cities, al.reason
"""

# How many of the fire service's phones and consoles a fire's alarms reached,
# and whether every step says so (one of a server before v1.12.74 does not).
_REACHED_SQL = """
select al.area_id, coalesce(sum(al.reached), 0)::int as reached,
       bool_and(al.reached is not null) as known
  from public.area_alerts al
 where al.area_id = any($1::uuid[]) and al.agency::text = any($2::text[])
 group by al.area_id
"""

# What the fire $2 alerted was alerted for $1, which it was merged into: nobody hears
# it again there, and they hear of it when it needs more help (v1.12.71). A fire that
# has no step alerted everyone, and stays so.
CARRY_OVER_SQL = """
insert into public.area_alerts as kept
       (area_id, agency, reach, cities, reason, alerted_at, sent_at, reached)
select $1, al.agency, al.reach, al.cities, al.reason, al.alerted_at, al.sent_at, al.reached
  from public.area_alerts al
 where al.area_id = $2
   and exists (select 1 from public.area_alerts k where k.area_id = $1)
on conflict (area_id, agency, reach) do update
   set cities = case when kept.cities is null or excluded.cities is null then null
                     else array(select distinct c
                                  from unnest(kept.cities || excluded.cities) as c
                                 order by c) end,
       alerted_at = least(kept.alerted_at, excluded.alerted_at),
       sent_at = coalesce(kept.sent_at, excluded.sent_at),
       reached = greatest(kept.reached, excluded.reached)
"""

# Whether an account ($user), or anyone of its organization ($org), has
# acknowledged the fire ($area) or is going or went to it.
_ON_IT_SQL = """
(exists (select 1 from public.area_acceptances aa
          where aa.area_id = {area}
            and (aa.user_id = {user} or aa.organization_id = {org}))
 or exists (select 1 from public.dispatch_logs d
             where d.area_id = {area} and d.status <> 'withdrawn'
               and (d.responder_id = {user} or d.organization_id = {org})))
"""

_CONCERNED_SQL = f"""
select u.id, u.role::text as role,
       coalesce(u.agency_type::text, o.agency_type::text) as agency_type,
       {city_sql()} as city,
       {_ON_IT_SQL.format(area="$2", user="u.id", org="u.primary_org_id")} as on_it
  from public.users u
  left join public.organizations o on o.id = u.primary_org_id
 where u.id = any($1::uuid[])
"""

_VIEWED_SQL = f"""
select a.id, b.city,
       {_ON_IT_SQL.format(area="a.id", user="$2::uuid", org="$3::uuid")} as on_it
  from public.areas a
  left join public.barangays b on b.pcode = a.barangay_pcode
 where a.id = any($1::uuid[])
"""


async def place_of(db: Database, area_id: UUID) -> Place | None:
    """Where the fire is among the cities; None outside Metro Manila."""
    rows = await db.fetch(_PLACE_SQL, area_id)
    if not rows:
        return None
    accuracy = rows[0].get("accuracy")
    return Place(
        rows[0]["own"],
        tuple((r["city"], float(r["metres"])) for r in rows),
        None if accuracy is None else float(accuracy),
    )


async def consoles_of(db: Database, practice: bool) -> set[tuple[str, str]]:
    """The agencies and cities where an Admin's console rings, of one kind."""
    rows = await db.fetch(
        _CONSOLES_SQL.format(
            city=city_sql(), kind=org_kind_sql(practice), standing=not_frozen_sql("u")
        )
    )
    return {(r["agency_type"], r["city"]) for r in rows if r["city"]}


async def alerted_by(db: Database, area_ids: Collection[UUID]) -> dict[UUID, Alerted]:
    """What each of these fires has alerted; one without a step is left out."""
    if not area_ids:
        return {}
    steps: dict[UUID, list[Step]] = {}
    for r in await db.fetch(_STEPS_SQL, list(area_ids)):
        cities = r["cities"]
        steps.setdefault(r["area_id"], []).append(
            Step(
                agency=r["agency"],
                reach=int(r["reach"]),
                cities=None if cities is None else frozenset(cities),
                reason=r["reason"],
                alerted_at=r["alerted_at"],
            )
        )
    return {area_id: Alerted(tuple(rows)) for area_id, rows in steps.items()}


async def record(
    db: Database,
    area_id: UUID,
    reach: int,
    reason: str,
    cities: Mapping[str, frozenset[str] | None],
) -> set[str]:
    """Write a step down; the agencies whose row this call added, which it is
    therefore the one to alert."""
    rows = await db.fetch(
        _RECORD_SQL,
        area_id,
        reach,
        reason,
        json.dumps(
            [
                {"agency": agency, "cities": None if names is None else sorted(names)}
                for agency, names in cities.items()
            ]
        ),
    )
    return {r["agency"] for r in rows}


async def confirm(db: Database, area_id: UUID, reach: int, reached: Mapping[str, int]) -> None:
    """A step has gone out: how many phones and open consoles of each agency took
    it. Best-effort: unconfirmed, it is only rung once more."""
    if not reached:
        return
    try:
        await db.execute(
            _CONFIRM_SQL,
            area_id,
            reach,
            json.dumps([{"agency": a, "reached": n} for a, n in sorted(reached.items())]),
        )
    except Exception:
        log.error("alert_not_confirmed", area_id=str(area_id), reach=reach, exc_info=True)


async def claim_unsent(db: Database, area_id: UUID, after: float) -> list[Step]:
    """The steps of a fire that were written down ``after`` seconds ago or more
    and never went out. This call is the one to ring them."""
    return [
        Step(
            agency=r["agency"],
            reach=int(r["reach"]),
            cities=None if r["cities"] is None else frozenset(r["cities"]),
            reason=r["reason"],
        )
        for r in await db.fetch(_UNSENT_SQL, area_id, MOST_TRIES, after)
    ]


async def stations_reached(db: Database, area_ids: Collection[UUID]) -> dict[UUID, int | None]:
    """How many phones and open consoles of the fire service the alarms of these
    fires reached; None, or left out, where that is not known. Never raises: a
    screen then says nothing about it."""
    if not area_ids:
        return {}
    try:
        rows = await db.fetch(_REACHED_SQL, list(area_ids), list(COORDINATING_AGENCIES))
    except Exception:
        log.error("stations_reached_unread", areas=len(area_ids), exc_info=True)
        return {}
    return {
        r["area_id"]: int(r["reached"]) if r["reached"] or r["known"] else None for r in rows
    }


async def who_hears(db: Database, area_id: UUID, ids: Iterable[UUID]) -> set[UUID]:
    """Of these staff accounts, who is told what happens on a fire: whoever it
    alerted, and whoever is on it. Of a service it alerted nobody of (BFP where
    only Fire Volunteers stand, medical that no report asked for), whoever it
    would have alerted first. Everyone, if this cannot be read."""
    asked = set(ids)
    if not asked:
        return asked
    try:
        alerted = (await alerted_by(db, [area_id])).get(area_id)
        if alerted is None:
            return asked
        people = [
            Person.of(r) for r in await db.fetch(_CONCERNED_SQL, sorted(asked, key=str), area_id)
        ]
        place: Place | None = None
        hears: set[UUID] = set()
        for service in {service_of(p.agency) for p in people}:
            team = [p for p in people if service_of(p.agency) == service]
            told = [p for p in team if p.on_it or alerted.includes(p.agency, p.city)]
            if not any(p.on_it or p.city for p in told):
                place = place or await place_of(db, area_id)
                staffed = {p.city for p in team if p.city}
                nearest = first_cities(place, staffed) if place else staffed
                told += [p for p in team if p.city in nearest]
            hears.update(p.id for p in told)
        return hears
    except Exception:
        log.error("alert_reach_unread", area_id=str(area_id), exc_info=True)
        return asked


async def answers_alarm(
    db: Database, user: AuthenticatedUser, area_ids: Collection[UUID]
) -> dict[UUID, bool]:
    """Whether a request to raise the alarm on each of these fires is for this
    account to answer: its BFP station hears of the fire (:func:`who_hears`).
    The central hub, and an account without a city, hear of all of them."""
    if not area_ids or user.org_is_central_hub or user.org_city is None:
        return dict.fromkeys(area_ids, True)
    team = await db.fetch(
        f"""
        select u.id from public.users u
          left join public.organizations o on o.id = u.primary_org_id
         where u.role in ('admin', 'sub_admin') and u.is_active and {not_frozen_sql()}
           and coalesce(u.agency_type, o.agency_type)::text = 'bfp'
           and {recipients_sql(user.is_practice)}
        """
    )
    ids = {user.id, *(r["id"] for r in team)}
    return {area_id: user.id in await who_hears(db, area_id, ids) for area_id in area_ids}


async def near_enough(db: Database, area_id: UUID, cities: Collection[str]) -> set[str]:
    """Of the cities that have an organization to ask for backup, which are asked:
    the fire's own, those close to it and those that touch it, or the nearest if
    none of them is among them. All of them outside Metro Manila, once a fire
    has alerted everyone, or if this cannot be read."""
    asked = set(cities)
    try:
        place = await place_of(db, area_id)
        alerted = (await alerted_by(db, [area_id])).get(area_id, Alerted())
        if place is None or any(s.cities is None for s in alerted.steps):
            return asked
        around = place.close | TOUCHING.get(place.city, frozenset())
        return asked & around or set(place.nearest(asked))
    except Exception:
        log.error("alert_reach_unread", area_id=str(area_id), exc_info=True)
        return asked


# --------------------------------------------------------------------------- #
# What a screen shows of it
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Seen:
    """A fire's alerts, as one account sees them."""

    # The city the fire is in; None outside Metro Manila.
    city: str | None
    # False: a fire of another city that has not alerted the account's station.
    # None: read for nobody in particular (a live broadcast).
    alerted: bool | None
    # When it alerted the account's station. None: not by a step, so at its report.
    alerted_at: datetime | None
    alerts: list[dict[str, Any]]


def _for_station(
    alerted: Alerted, user: AuthenticatedUser | None
) -> tuple[bool | None, datetime | None]:
    """Whether a fire has alerted the account's station, and when. The central
    hub's and one without a city hear every fire."""
    if user is None:
        return None, None
    if user.org_is_central_hub:
        return True, None
    agency, city = acting_agency(user), user.org_city
    times = [s.alerted_at for s in alerted.steps_for(agency, city) if s.alerted_at is not None]
    return alerted.includes(agency, city), min(times, default=None)


# Why an agency's first step was: the fire is new to it, or has no city.
_FIRST = ("new", "no_place")


def _by_step(alerted: Alerted, own: str | None) -> list[dict[str, Any]]:
    """Each step once, its agencies' cities together and the fire's own first. A
    step that found nobody else to alert is left out. The agencies asked for
    after the first alert have steps of their own, which name them."""
    later = alerted.later
    together: dict[tuple[int, datetime | None], list[Step]] = {}
    for s in alerted.steps:
        when = s.alerted_at if s.agency in later else None
        together.setdefault((s.reach, when), []).append(s)
    steps = []
    for reach, when in sorted(together, key=lambda k: (k[1] is not None, k[0], k[1])):
        rows = together[reach, when]
        everyone = any(s.cities is None for s in rows)
        cities = sorted({c for s in rows for c in s.cities or ()}, key=lambda c: (c != own, c))
        if not everyone and not cities:
            continue
        times = [s.alerted_at for s in rows if s.alerted_at is not None]
        reason = rows[0].reason
        if when is not None and reason in _FIRST:
            reason = "asked"
        steps.append(
            {
                "reach": reach,
                "everyone": everyone,
                "cities": [] if everyone else cities,
                "agencies": [] if when is None else sorted({s.agency for s in rows}),
                "reason": reason,
                "alerted_at": min(times) if times else None,
            }
        )
    return steps


async def seen_by(
    db: Database, user: AuthenticatedUser | None, area_ids: Collection[UUID]
) -> dict[UUID, Seen]:
    """How these fires' alerts look to an account. Nothing for any of them if
    this cannot be read: a screen then shows each fire as it did before."""
    if not area_ids:
        return {}
    try:
        alerted = await alerted_by(db, area_ids)
        rows = await db.fetch(
            _VIEWED_SQL,
            list(area_ids),
            user.id if user else None,
            user.primary_org_id if user else None,
        )
        seen: dict[UUID, Seen] = {}
        for r in rows:
            told = alerted.get(r["id"], Alerted())
            reached, since = _for_station(told, user)
            seen[r["id"]] = Seen(
                city=r["city"],
                alerted=None if reached is None else reached or bool(r["on_it"]),
                alerted_at=since,
                alerts=_by_step(told, r["city"]),
            )
        return seen
    except Exception:
        log.error("alert_reach_unseen", areas=len(area_ids), exc_info=True)
        return {}
