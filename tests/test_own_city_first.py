"""v1.12.69: a fire alerts its own city's stations first, others when it needs help.

27 Dec 2026: RepLiT grows from Pasay to all 17 cities, and a new fire rang every
station of the asked agencies, wherever in Metro Manila. Answered:

- its own city and any city less than 1 km away first; the nearest station if
  they have none;
- the neighbouring cities when help is needed: nobody acknowledged after 3
  minutes, nobody on the way after 8, a 2nd alarm, more units asked for; still
  nobody 3 minutes later, or a 4th alarm, all of Metro Manila;
- until then the others see it without a sound;
- a station without a city, and the central hub, hear every fire.

v1.12.71: an agency that only a later report asks for, or its reporter with
"Need more help?", heard nothing. It is alerted then, by the same rules.

What these pin runs on a small Metro Manila that answers the server's own
questions. The questions themselves were asked of the real database, in a
transaction that was rolled back.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api import deps
from app.api.routes import (
    alarm_requests,
    areas,
    auth,
    field_requests,
    fire_codes,
    incidents,
    organizations,
)
from app.core.exceptions import ForbiddenError, NotFoundError
from app.integrations.fcm import PushResult
from app.main import app
from app.schemas.alarm import AlarmLevel
from app.schemas.area import RequestAgenciesRequest
from app.schemas.auth import AuthenticatedUser
from app.schemas.field_request import OrganizationRequestCreate
from app.schemas.organization import CityUpdate
from app.services import alarm_notify, alert_reach, fire_code_notify, incident_notify
from app.services.access import admin_access
from app.services.alert_reach import (
    BORDER_M,
    CITIES,
    EVERYONE,
    NEIGHBOURS,
    OWN_CITY,
    TOUCHING,
    Alerted,
    Person,
    Place,
    Step,
    answers_alarm,
    first_cities,
    near_enough,
    next_cities,
    reach_by_alarm,
    reach_by_clock,
    seen_by,
    who_hears,
)
from app.services.citizen_copy import REPORTER_MESSAGES
from app.services.incident import active_area_sql
from app.services.staff_copy import help_needed
from app.workers import coordinator_pings, station_alerts
from tests import test_affiliation as application

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase/migrations/20261229090000_own_city_first.sql"
AREA = uuid4()
NOW = datetime(2026, 12, 29, 9, 0, tzinfo=UTC)

# A fire in the middle of Pasay, 400 m from Makati; the other cities further.
FROM_PASAY = {
    "Pasay": 0.0, "Makati": 400.0, "Manila": 1800.0, "Parañaque": 2100.0,
    "Taguig": 2600.0, "Mandaluyong": 5200.0, "San Juan": 6900.0, "Las Piñas": 7000.0,
    "Pateros": 7200.0, "Pasig": 7900.0, "Quezon City": 9000.0, "Navotas": 11000.0,
    "Caloocan": 12000.0, "Malabon": 13000.0, "Muntinlupa": 13500.0, "Marikina": 14000.0,
    "Valenzuela": 17000.0,
}
PASAY = Place("Pasay", tuple(sorted(FROM_PASAY.items(), key=lambda c: c[1])))


def someone(
    city: str | None, agency: str = "fire_volunteer", role: str = "response_team"
) -> Person:
    return Person(uuid4(), agency, city, role)


class _World:
    """One fire, the stations around it, and what it has alerted so far."""

    def __init__(
        self,
        *people: Person,
        metres: dict[str, float] | None = None,
        consoles: Iterable[tuple[str, str]] = (),
        alerted: Iterable[Step] = (),
        on_it: Iterable[Person] = (),
        level: str | None = None,
        live: bool = True,
        asked: Iterable[str] = ("fire_volunteer", "police"),
        recent: bool = True,
        broken: str | None = None,
    ) -> None:
        self.people = list(people)
        self.asked = list(asked)
        self.recent = recent
        self.now = NOW
        self.metres = FROM_PASAY if metres is None else metres
        self.consoles = list(consoles)
        self.steps = {(s.agency, s.reach): s for s in alerted}
        self.on_it = {p.id for p in on_it}
        self.level = level
        self.live = live
        self.broken = broken
        self.pings: list[tuple[Any, ...]] = []

    def _row(self, person: Person) -> dict[str, Any]:
        return {
            "id": person.id, "role": person.role, "agency_type": person.agency,
            "city": person.city, "on_it": person.id in self.on_it,
        }

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        if self.broken and self.broken in query:
            raise RuntimeError("the database did not answer")
        if "cross join fire" in query:
            near = sorted(self.metres.items(), key=lambda c: c[1])
            return [{"own": near[0][0], "city": c, "metres": m} for c, m in near]
        if "insert into public.area_alerts" in query:
            _, reach, reason, rows = args
            added = []
            for row in json.loads(rows):
                if (row["agency"], reach) not in self.steps:
                    cities = None if row["cities"] is None else frozenset(row["cities"])
                    self.steps[row["agency"], reach] = Step(
                        row["agency"], reach, cities, reason, self.now
                    )
                    added.append({"agency": row["agency"]})
            return added
        if "from public.area_alerts al" in query:
            return [
                {
                    "area_id": AREA, "agency": s.agency, "reach": s.reach, "reason": s.reason,
                    "cities": None if s.cities is None else sorted(s.cities),
                    "alerted_at": s.alerted_at or NOW,
                }
                for s in self.steps.values()
            ]
        if "select distinct o.agency_type" in query:
            return [{"agency_type": a, "city": c} for a, c in self.consoles]
        if "u.role in ('sub_admin', 'response_team')" in query:
            return [self._row(p) for p in self.people if p.agency in args[0]]
        if "coalesce(u.agency_type, o.agency_type)::text = 'bfp'" in query:
            return [{"id": p.id} for p in self.people if p.agency == "bfp"]
        if "where u.id = any($1::uuid[])" in query:
            return [self._row(p) for p in self.people if p.id in args[0]]
        if "left join public.barangays b" in query:
            own = min(self.metres, key=self.metres.__getitem__) if self.metres else None
            return [{"id": a, "city": own, "on_it": args[1] in self.on_it} for a in args[0]]
        if "select aa.user_id" in query:
            return [{"user_id": i} for i in self.on_it]
        if "select id, language" in query:
            return [{"id": i, "language": "en"} for i in args[0]]
        if "device_tokens" in query:
            return [
                {"user_id": i, "fcm_token": str(i), "app_version": "2.0.12"} for i in args[0]
            ]
        raise AssertionError(f"not expected: {query}")

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        if "from public.areas a" in query:
            return {
                "designation": "Near F. Victor Street", "is_practice": False,
                "asked": self.asked, "alarm_level": self.level, "recent": self.recent,
            } if self.live or active_area_sql("a") not in query else None
        raise AssertionError(f"not expected: {query}")

    async def execute(self, query: str, *args: Any) -> str:
        assert "insert into public.coordinator_pings" in query, query
        self.pings.append(args)
        return "OK"


@pytest.fixture
def rung(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Every push that goes out."""
    sent: list[dict[str, Any]] = []

    class _Push:
        async def send_to_tokens(self, **kwargs: Any) -> PushResult:
            sent.append(kwargs)
            return PushResult(success_count=len(kwargs["tokens"]))

    async def nothing(*_: Any, **__: Any) -> None:
        return None

    for module in (incident_notify, alarm_notify, fire_code_notify):
        monkeypatch.setattr(module, "PushService", _Push)
        monkeypatch.setattr(module, "record_inbox", nothing)
    return sent


@pytest.fixture(autouse=True)
def shown(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What open screens are told."""
    events: list[str] = []

    async def finish(_db: Any, area_id: UUID, event: str) -> None:
        assert area_id == AREA
        events.append(event)

    monkeypatch.setattr(incidents, "finish_incident_change", finish)
    return events


def heard(rung: list[dict[str, Any]]) -> set[str]:
    return {token for push in rung for token in push["tokens"]}


def ids(*people: Person) -> set[str]:
    return {str(p.id) for p in people}


# --------------------------------------------------------------------------- #
# The rules
# --------------------------------------------------------------------------- #
def test_the_cities_that_touch_say_so_both_ways() -> None:
    assert set(TOUCHING) == set(CITIES) and len(CITIES) == 17
    for city, around in TOUCHING.items():
        assert city not in around
        assert around <= set(CITIES)
        for other in around:
            assert city in TOUCHING[other], f"{other} does not name {city}"


def test_the_17_names_are_the_same_everywhere() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    check = sql.split("organizations_city_check check (")[1].split(");")[0]
    assert tuple(re.findall(r"'([^']+)'", check)) == CITIES
    fill = sql.split("with places (city, pattern) as (")[1].split("named as (")[0]
    assert tuple(re.findall(r"\('([^']+)', '", fill)) == CITIES
    console = (ROOT / "admin-web/src/lib/cities.js").read_text(encoding="utf-8")
    listed = console.split("export const CITIES = [")[1].split("]")[0]
    assert tuple(re.findall(r"'([^']+)'", listed)) == CITIES


def test_first_the_fires_own_city_and_any_within_a_kilometre() -> None:
    assert BORDER_M == 1000
    everywhere = set(CITIES)
    assert first_cities(PASAY, everywhere) == {"Pasay", "Makati"}
    at_the_line = Place("Pasay", (("Pasay", 0.0), ("Makati", 999.9), ("Manila", 1000.0)))
    assert first_cities(at_the_line, everywhere) == {"Pasay", "Makati"}


def test_without_a_station_there_the_nearest_is_alerted_at_once() -> None:
    assert first_cities(PASAY, {"Quezon City", "Taguig"}) == {"Pasay", "Makati", "Taguig"}
    # One of the close ones is enough: nobody further is woken.
    assert first_cities(PASAY, {"Makati", "Taguig"}) == {"Pasay", "Makati"}
    assert first_cities(PASAY, set()) == {"Pasay", "Makati"}


def test_the_neighbours_are_the_cities_that_touch_or_the_nearest_left() -> None:
    told = {"Pasay", "Makati"}
    assert next_cities(PASAY, set(CITIES), told) == {"Manila", "Parañaque", "Taguig"}
    # None of them has a station: the nearest that was not told.
    assert "Mandaluyong" in next_cities(PASAY, {"Pasay", "Mandaluyong", "Marikina"}, told)
    assert "Marikina" not in next_cities(PASAY, {"Pasay", "Mandaluyong", "Marikina"}, told)


@pytest.mark.parametrize(
    ("age", "since", "acknowledged", "going", "reach", "reason"),
    [
        (179, None, False, False, OWN_CITY, "new"),
        # Nobody acknowledged it: 3 minutes, and 3 more after the neighbours.
        (180, None, False, False, NEIGHBOURS, "unacknowledged"),
        (359, 179, False, False, NEIGHBOURS, "unacknowledged"),
        (360, 180, False, False, EVERYONE, "unacknowledged"),
        # Acknowledged, and nobody on the way: 8 minutes, and 3 more.
        (479, None, True, False, OWN_CITY, "new"),
        (480, None, True, False, NEIGHBOURS, "nobody_going"),
        (659, 179, True, False, NEIGHBOURS, "nobody_going"),
        (660, 180, True, False, EVERYONE, "nobody_going"),
        # The neighbours always get their three minutes, however late it is.
        (2000, None, False, False, NEIGHBOURS, "unacknowledged"),
        (2000, 60, False, False, NEIGHBOURS, "unacknowledged"),
        # Asked at 1 minute for more units: that does not hurry the next step.
        (240, 180, False, False, NEIGHBOURS, "unacknowledged"),
        # Someone is going, or went.
        (3000, None, True, True, OWN_CITY, "new"),
        (3000, 2000, False, True, OWN_CITY, "new"),
    ],
)
def test_the_clock(
    age: float, since: float | None, acknowledged: bool, going: bool, reach: int, reason: str
) -> None:
    told = reach_by_clock(age, since, acknowledged=acknowledged, going=going)
    assert told == (reach, reason)


def test_a_second_alarm_calls_the_neighbours_and_a_fourth_everyone() -> None:
    by_level = {level: reach_by_alarm(level) for level in get_args(AlarmLevel)}
    assert by_level == {
        "positive_fire_alarm": OWN_CITY, "first_alarm": OWN_CITY,
        "second_alarm": NEIGHBOURS, "third_alarm": NEIGHBOURS,
        "fourth_alarm": EVERYONE, "fifth_alarm": EVERYONE, "general_alarm": EVERYONE,
    }
    assert reach_by_alarm(None) == OWN_CITY


# --------------------------------------------------------------------------- #
# A new fire
# --------------------------------------------------------------------------- #
async def test_a_new_fire_rings_its_own_city_and_the_one_across_the_street(
    rung: list[dict[str, Any]],
) -> None:
    pasay, makati = someone("Pasay", role="sub_admin"), someone("Makati")
    taguig, qc = someone("Taguig", role="sub_admin"), someone("Quezon City")
    db = _World(pasay, makati, taguig, qc)
    assert await incident_notify.notify_staff_new_incident(db, AREA) == 2  # type: ignore[arg-type]
    assert heard(rung) == ids(pasay, makati)
    assert all(push["data"]["type"] == "incident_new" for push in rung)
    # Only the coordinators it rang are reminded.
    assert db.pings == [(AREA, [pasay.id])]
    # Written down with the cities where somebody hears it, and no other.
    assert db.steps["fire_volunteer", OWN_CITY].cities == {"Pasay", "Makati"}
    assert db.steps["fire_volunteer", OWN_CITY].reason == "new"


async def test_a_station_without_a_city_and_the_hub_hear_every_fire(
    rung: list[dict[str, Any]],
) -> None:
    # The hub's people have no city here either: app/services/alert_reach.city_sql.
    pasay, unplaced = someone("Pasay"), someone(None, role="sub_admin")
    db = _World(pasay, unplaced, someone("Valenzuela"))
    await incident_notify.notify_staff_new_incident(db, AREA)  # type: ignore[arg-type]
    assert heard(rung) == ids(pasay, unplaced)
    assert "when o.is_central_hub then null" in alert_reach.city_sql()


async def test_each_service_finds_its_own_nearest_station(rung: list[dict[str, Any]]) -> None:
    fire, bfp = someone("Pasay"), someone("Taguig", "bfp")
    near, far = someone("Taguig", "police"), someone("Quezon City", "police")
    db = _World(fire, bfp, near, far)
    await incident_notify.notify_staff_new_incident(db, AREA)  # type: ignore[arg-type]
    # Volunteers and BFP are one service, and it stands in Pasay; police don't.
    assert heard(rung) == ids(fire, near)
    assert db.steps["police", OWN_CITY].cities == {"Taguig"}


async def test_a_console_there_is_named_but_does_not_stand_for_a_crew(
    rung: list[dict[str, Any]],
) -> None:
    taguig = someone("Taguig")
    db = _World(taguig, consoles=[("bfp", "Pasay")])
    await incident_notify.notify_staff_new_incident(db, AREA)  # type: ignore[arg-type]
    assert heard(rung) == ids(taguig)
    assert db.steps["bfp", OWN_CITY].cities == {"Pasay", "Taguig"}


async def test_whoever_reported_it_does_not_hear_their_own(rung: list[dict[str, Any]]) -> None:
    me, other = someone("Pasay"), someone("Pasay")
    db = _World(me, other)
    await incident_notify.notify_staff_new_incident(
        db, AREA, reported_by=me.id  # type: ignore[arg-type]
    )
    assert heard(rung) == ids(other)


async def test_a_fire_outside_metro_manila_rings_everyone(rung: list[dict[str, Any]]) -> None:
    pasay, qc = someone("Pasay"), someone("Quezon City")
    db = _World(pasay, qc, metres={})
    await incident_notify.notify_staff_new_incident(db, AREA)  # type: ignore[arg-type]
    assert heard(rung) == ids(pasay, qc)
    assert db.steps["fire_volunteer", EVERYONE].cities is None
    assert db.steps["fire_volunteer", EVERYONE].reason == "no_place"


@pytest.mark.parametrize(
    "broken", ["cross join fire", "select distinct o.agency_type", "insert into public.area_alerts"]
)
async def test_what_cannot_be_worked_out_rings_everyone(
    broken: str, rung: list[dict[str, Any]]
) -> None:
    """Also a server on the database from before the migration."""
    pasay, qc = someone("Pasay"), someone("Quezon City")
    db = _World(pasay, qc, broken=broken)
    assert await incident_notify.notify_staff_new_incident(db, AREA) == 2  # type: ignore[arg-type]
    assert heard(rung) == ids(pasay, qc)
    # Written down where that works, or its next report would ring them again.
    everyone = {("fire_volunteer", EVERYONE), ("bfp", EVERYONE), ("police", EVERYONE)}
    assert set(db.steps) == (set() if "insert" in broken else everyone)
    if not db.steps:
        return
    assert all(step.cities is None for step in db.steps.values())
    assert await incident_notify.alert_agencies_asked_later(db, AREA) == 0  # type: ignore[arg-type]
    assert heard(rung) == ids(pasay, qc) and len(rung) == 1


async def test_two_reports_at_once_ring_each_agency_once(rung: list[dict[str, Any]]) -> None:
    """Whichever writes a step down first alerts it."""
    db = _World(someone("Pasay"), someone("Pasay", "police"), alerted=FIRST)
    assert await incident_notify.notify_staff_new_incident(db, AREA) == 0  # type: ignore[arg-type]
    assert rung == []


# --------------------------------------------------------------------------- #
# An agency asked for later (v1.12.71)
# --------------------------------------------------------------------------- #
WITH_MEDICAL = ("fire_volunteer", "medical", "police")


async def test_an_agency_a_later_report_asks_for_rings_then(
    rung: list[dict[str, Any]], shown: list[str]
) -> None:
    fire, police = someone("Pasay"), someone("Pasay", "police")
    captain, makati = someone("Pasay", "medical", "sub_admin"), someone("Makati", "medical")
    taguig = someone("Taguig", "medical")
    db = _World(fire, police, captain, makati, taguig, alerted=FIRST, asked=WITH_MEDICAL)
    later = incident_notify.alert_agencies_asked_later
    assert await later(db, AREA) == 2  # type: ignore[arg-type]
    # Its own city and the one across the street, as at a first alert; nobody
    # who heard of the fire then hears it again.
    assert heard(rung) == ids(captain, makati)
    assert db.steps["medical", OWN_CITY].cities == {"Pasay", "Makati"}
    [push] = rung
    assert push["title"] == "Help needed: Near F. Victor Street"
    assert push["body"] == "Your team is now needed at this fire. Open it to respond."
    # A new incident to them, with their own alarm and reminders.
    assert push["data"]["type"] == "incident_new" and push["sound"] == "medical"
    assert db.pings == [(AREA, [captain.id])]
    # Open screens read it again: medical's consoles ring from it.
    assert shown == ["stations_alerted"]
    # The next report asks for them too: they know.
    assert await later(db, AREA) == 0  # type: ignore[arg-type]
    assert len(rung) == 1 and shown == ["stations_alerted"]


async def test_the_nearest_station_and_those_without_a_city_ring_too(
    rung: list[dict[str, Any]],
) -> None:
    near, far = someone("Manila", "medical"), someone("Quezon City", "medical")
    unplaced = someone(None, "medical")
    db = _World(near, far, unplaced, alerted=FIRST, asked=WITH_MEDICAL)
    await incident_notify.alert_agencies_asked_later(db, AREA)  # type: ignore[arg-type]
    assert heard(rung) == ids(near, unplaced)


async def test_only_who_is_not_on_it_already(rung: list[dict[str, Any]]) -> None:
    """Among them a medic who reported it, and asked for their own team."""
    there, asleep = someone("Pasay", "medical"), someone("Pasay", "medical")
    db = _World(there, asleep, alerted=FIRST, asked=WITH_MEDICAL, on_it=[there])
    await incident_notify.alert_agencies_asked_later(
        db, AREA, reported_by=there.id  # type: ignore[arg-type]
    )
    assert heard(rung) == ids(asleep)


async def test_a_console_without_a_crew_is_told_as_well(
    rung: list[dict[str, Any]], shown: list[str]
) -> None:
    db = _World(alerted=FIRST, asked=WITH_MEDICAL, consoles=[("medical", "Pasay")])
    await incident_notify.alert_agencies_asked_later(db, AREA)  # type: ignore[arg-type]
    assert rung == [] and shown == ["stations_alerted"]
    assert db.steps["medical", OWN_CITY].cities == {"Pasay"}


async def test_of_two_that_ask_at_once_one_alerts(
    rung: list[dict[str, Any]], shown: list[str]
) -> None:
    class _Late(_World):
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            if "insert into public.area_alerts" in query:
                self.steps["medical", OWN_CITY] = Step("medical", OWN_CITY, frozenset({"Pasay"}))
            return await super().fetch(query, *args)

    db = _Late(someone("Pasay", "medical"), alerted=FIRST, asked=WITH_MEDICAL)
    assert await incident_notify.alert_agencies_asked_later(db, AREA) == 0  # type: ignore[arg-type]
    assert rung == [] and shown == []


async def test_a_fire_that_alerted_nobody_yet_rings_as_a_new_one(
    rung: list[dict[str, Any]],
) -> None:
    """Its first two reports came at one moment, and each took the other for the
    first."""
    fire, medic, me = someone("Pasay"), someone("Pasay", "medical"), someone("Pasay")
    db = _World(fire, medic, me, someone("Quezon City"), asked=WITH_MEDICAL)
    for reporter in (me.id, uuid4()):
        await incident_notify.alert_agencies_asked_later(
            db, AREA, reported_by=reporter  # type: ignore[arg-type]
        )
    assert heard(rung) == ids(fire, medic) and len(rung) == 2, "once, by the first of the two"
    assert {push["title"] for push in rung} == {"Fire reported: Near F. Victor Street"}


async def test_a_fire_from_before_the_steps_or_over_rings_nobody(
    rung: list[dict[str, Any]], shown: list[str]
) -> None:
    medic = someone("Pasay", "medical")
    for db in (
        _World(medic, asked=WITH_MEDICAL, recent=False),
        _World(medic, asked=WITH_MEDICAL, alerted=FIRST, live=False),
    ):
        assert await incident_notify.alert_agencies_asked_later(db, AREA) == 0  # type: ignore[arg-type]
    assert rung == [] and shown == []


@pytest.mark.parametrize("broken", ["from public.area_alerts al", "cross join fire", "insert into"])
async def test_a_later_one_that_cannot_be_worked_out_rings_nobody(
    broken: str, rung: list[dict[str, Any]]
) -> None:
    """Unlike a first alert: everyone may have heard of the fire already."""
    db = _World(someone("Pasay", "medical"), alerted=FIRST, asked=WITH_MEDICAL, broken=broken)
    with pytest.raises(RuntimeError):  # the report route logs it
        await incident_notify.alert_agencies_asked_later(db, AREA)  # type: ignore[arg-type]
    assert rung == []


def test_what_they_are_told_in_both_languages() -> None:
    assert help_needed("tl", "Near F. Victor Street", "asked", "") == (
        "Kailangan ng tulong: Malapit sa F. Victor Street",
        "Kailangan na rin ang team mo sa sunog na ito. Buksan ito para tumugon.",
    )


async def test_need_more_help_alerts_the_agency_it_adds(monkeypatch: pytest.MonkeyPatch) -> None:
    """The app said "Added: Medical." and nobody at medical was told."""
    me = AuthenticatedUser(id=uuid4(), role="general_user")
    order: list[str] = []
    calls = _Calls()

    async def alert(_db: Any, area_id: UUID, *, reported_by: UUID) -> int:
        assert (area_id, reported_by) == (AREA, me.id)
        order.append("alerted")
        return 1

    class _Db:
        reports = [{"id": uuid4(), "selected_agencies": ["fire_volunteer"]}]

        async def fetchval(self, *_: Any) -> None:
            return None  # never merged into another

        async def fetch(self, *_: Any) -> list[dict[str, Any]]:
            return self.reports

        async def execute(self, query: str, *args: Any) -> str:
            assert args[1] == ["fire_volunteer", "medical"]
            order.append("asked for")
            return "UPDATE 1"

    monkeypatch.setattr(areas, "alert_agencies_asked_later", alert)
    monkeypatch.setattr(areas.fire_broadcast, "spawn", calls.spawn)
    db: Any = _Db()
    added = RequestAgenciesRequest(agencies=["medical"])
    assert (await areas.request_area_agencies(AREA, added, me, db)).agencies == [
        "fire_volunteer", "medical",
    ]
    await calls.run()
    assert order == ["asked for", "alerted"]
    # Not someone else's fire.
    db.reports = []
    with pytest.raises(NotFoundError):
        await areas.request_area_agencies(AREA, added, me, db)
    assert calls.jobs == []


# --------------------------------------------------------------------------- #
# When it needs help
# --------------------------------------------------------------------------- #
FIRST = [
    Step("fire_volunteer", OWN_CITY, frozenset({"Pasay", "Makati"})),
    Step("bfp", OWN_CITY, frozenset({"Pasay", "Makati"})),
    Step("police", OWN_CITY, frozenset({"Pasay"})),
]


async def test_the_neighbours_ring_once_and_hear_why(
    rung: list[dict[str, Any]], shown: list[str]
) -> None:
    pasay = someone("Pasay")
    captain, police = someone("Taguig", role="sub_admin"), someone("Manila", "police")
    far = someone("Quezon City")
    db = _World(pasay, captain, police, far, alerted=FIRST)
    more = incident_notify.alert_more_stations
    assert await more(db, AREA, NEIGHBOURS, "unacknowledged") == 2  # type: ignore[arg-type]
    assert heard(rung) == ids(captain, police)
    assert {push["sound"] for push in rung} == {"fire", "police"}, "their agency's own alarm"
    assert rung[0]["title"] == "Help needed: Near F. Victor Street"
    assert rung[0]["body"] == (
        "No fire station has acknowledged this fire yet. Open it to respond."
    )
    # A new incident to them: the same alert, and reminders of their own.
    assert all(push["data"]["type"] == "incident_new" for push in rung)
    assert db.pings == [(AREA, [captain.id], NEIGHBOURS)]
    assert db.steps["fire_volunteer", NEIGHBOURS].cities == {"Taguig"}
    # Open screens read the fire again: their consoles ring from it.
    assert shown == ["stations_alerted"]
    # Whoever asks next, for any reason, rings nobody a second time.
    assert await more(db, AREA, NEIGHBOURS, "alarm") == 0  # type: ignore[arg-type]
    assert len(heard(rung)) == 2 and shown == ["stations_alerted"]


async def test_a_step_that_went_out_this_moment_is_not_sent_again(
    rung: list[dict[str, Any]],
) -> None:
    """The clock and a raise, or two servers, at once: whoever adds the row sends."""

    class _Late(_World):
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            if "insert into public.area_alerts" in query:
                self.steps["bfp", NEIGHBOURS] = Step("bfp", NEIGHBOURS, frozenset({"Taguig"}))
            return await super().fetch(query, *args)

    bfp, volunteer = someone("Taguig", "bfp"), someone("Taguig")
    db = _Late(bfp, volunteer, alerted=FIRST)
    await incident_notify.alert_more_stations(
        db, AREA, NEIGHBOURS, "unacknowledged"  # type: ignore[arg-type]
    )
    assert heard(rung) == ids(volunteer)


async def test_then_all_of_metro_manila(rung: list[dict[str, Any]]) -> None:
    pasay, taguig = someone("Pasay"), someone("Taguig")
    qc, marikina = someone("Quezon City"), someone("Marikina", "bfp", "sub_admin")
    second = [Step(a, NEIGHBOURS, frozenset({"Taguig"})) for a in ("fire_volunteer", "bfp")]
    db = _World(pasay, taguig, qc, marikina, alerted=[*FIRST, *second], level="fourth_alarm")
    await incident_notify.alert_more_stations(
        db, AREA, EVERYONE, "alarm"  # type: ignore[arg-type]
    )
    assert heard(rung) == ids(qc, marikina)
    assert rung[0]["body"] == "This fire is at 4th alarm. Open it to respond."
    assert db.steps["fire_volunteer", EVERYONE].cities is None


async def test_a_jump_to_the_fourth_alarm_skips_nobody(rung: list[dict[str, Any]]) -> None:
    taguig, qc = someone("Taguig"), someone("Quezon City")
    db = _World(someone("Pasay"), taguig, qc, alerted=FIRST)
    await incident_notify.alert_more_stations(
        db, AREA, EVERYONE, "alarm"  # type: ignore[arg-type]
    )
    assert heard(rung) == ids(taguig, qc)


async def test_who_is_on_it_already_is_not_called_to_it(rung: list[dict[str, Any]]) -> None:
    """A station of another city that went by itself."""
    helping, asleep = someone("Taguig"), someone("Taguig")
    db = _World(someone("Pasay"), helping, asleep, alerted=FIRST, on_it=[helping])
    await incident_notify.alert_more_stations(
        db, AREA, NEIGHBOURS, "more_units"  # type: ignore[arg-type]
    )
    assert heard(rung) == ids(asleep)


async def test_nobody_new_to_alert_is_no_news(
    rung: list[dict[str, Any]], shown: list[str]
) -> None:
    """Today: every station stands in Pasay."""
    db = _World(someone("Pasay"), someone(None), alerted=FIRST)
    assert await incident_notify.alert_more_stations(
        db, AREA, NEIGHBOURS, "unacknowledged"  # type: ignore[arg-type]
    ) == 0
    assert rung == [] and shown == []
    # The step is still written down, so the clock goes on to the last one.
    assert db.steps["fire_volunteer", NEIGHBOURS].cities == frozenset()
    await incident_notify.alert_more_stations(
        db, AREA, EVERYONE, "unacknowledged"  # type: ignore[arg-type]
    )
    assert rung == [] and shown == []
    assert db.steps["fire_volunteer", EVERYONE].cities == frozenset(), "not: all were alerted"


async def test_a_fire_from_before_or_over_calls_nobody(rung: list[dict[str, Any]]) -> None:
    taguig = someone("Taguig")
    for db in (_World(taguig), _World(taguig, alerted=FIRST, live=False)):
        assert await incident_notify.alert_more_stations(
            db, AREA, EVERYONE, "alarm"  # type: ignore[arg-type]
        ) == 0
    assert rung == []


async def test_backup_calls_the_agency_it_names(rung: list[dict[str, Any]]) -> None:
    fire, police = someone("Taguig", "bfp"), someone("Taguig", "police")
    db = _World(fire, police, alerted=FIRST)
    await incident_notify.alert_more_stations(
        db, AREA, NEIGHBOURS, "backup",  # type: ignore[arg-type]
        agencies=["fire_volunteer", "bfp"],
    )
    assert heard(rung) == ids(fire)
    assert rung[0]["body"] == "More units are needed at this fire. Open it to respond."
    assert ("police", NEIGHBOURS) not in db.steps


async def test_who_has_answered_is_spared(rung: list[dict[str, Any]]) -> None:
    fire, police = someone("Taguig"), someone("Taguig", "police")
    db = _World(fire, police, alerted=FIRST)
    await incident_notify.alert_more_stations(
        db, AREA, NEIGHBOURS, "nobody_going", leave_out={"police"}  # type: ignore[arg-type]
    )
    assert heard(rung) == ids(fire)


def test_why_they_are_called_in_both_languages() -> None:
    reasons = {"unacknowledged", "nobody_going", "alarm", "more_units", "backup"}
    known = set(re.findall(r"'(\w+)'", MIGRATION.read_text("utf-8").split("reason in (")[1]
                           .split(")")[0]))
    assert known == reasons | {"new", "no_place"}
    for reason in reasons:
        title, body = help_needed("en", "Near F. Victor Street", reason, "2nd alarm")
        assert title == "Help needed: Near F. Victor Street" and "{" not in body
        title, body = help_needed("tl", "Near F. Victor Street", reason, "2nd alarm")
        assert title.startswith("Kailangan ng tulong: ") and "{" not in body
        assert body.endswith("Buksan ito para tumugon.")
    assert "2nd alarm" in help_needed("tl", None, "alarm", "2nd alarm")[1]


async def test_reminders_of_the_ones_called_later_run_on_their_own() -> None:
    """What the first stations acknowledged does not answer for them."""
    asked: list[str] = []

    class _Db:
        async def fetch(self, query: str, *args: Any) -> list[Any]:
            asked.append(" ".join(query.split()))
            return []

    await coordinator_pings.run_pings(_Db(), None)  # type: ignore[arg-type]
    assert "to_jsonb(p) ->> 'reach')::int, 1) = 1" in asked[0]
    assert "or aa.accepted_at >= p.started_at" in asked[0]
    assert "or aa.organization_id = u.primary_org_id" in asked[0]


# --------------------------------------------------------------------------- #
# Who hears the rest
# --------------------------------------------------------------------------- #
async def test_later_news_goes_to_the_stations_it_alerted() -> None:
    pasay, unplaced = someone("Pasay"), someone(None)
    helping, taguig = someone("Taguig"), someone("Taguig")
    db = _World(pasay, unplaced, helping, taguig, alerted=FIRST, on_it=[helping])
    everyone = [p.id for p in db.people]
    assert await who_hears(db, AREA, everyone) == {  # type: ignore[arg-type]
        pasay.id, unplaced.id, helping.id
    }
    db.steps["fire_volunteer", NEIGHBOURS] = Step(
        "fire_volunteer", NEIGHBOURS, frozenset({"Taguig"})
    )
    assert taguig.id in await who_hears(db, AREA, everyone)  # type: ignore[arg-type]


async def test_a_service_it_alerted_nobody_of_is_told_at_its_nearest_station() -> None:
    """BFP sets the alarm level: a fire where only volunteers stand still has a
    BFP station that hears it asked for."""
    taguig, qc = someone("Taguig", "bfp"), someone("Quezon City", "bfp")
    medical = someone("Manila", "medical")
    db = _World(someone("Pasay"), taguig, qc, medical, alerted=FIRST)
    assert await who_hears(db, AREA, [taguig.id, qc.id]) == {taguig.id}  # type: ignore[arg-type]
    assert await who_hears(db, AREA, [medical.id]) == {medical.id}  # type: ignore[arg-type]


async def test_a_fire_from_before_or_unread_is_heard_as_before() -> None:
    pasay, qc = someone("Pasay"), someone("Quezon City")
    both = {pasay.id, qc.id}
    assert await who_hears(_World(pasay, qc), AREA, both) == both  # type: ignore[arg-type]
    db = _World(pasay, qc, alerted=FIRST, broken="area_alerts")
    assert await who_hears(db, AREA, both) == both  # type: ignore[arg-type]
    assert await who_hears(db, AREA, []) == set()  # type: ignore[arg-type]


async def test_codes_and_raises_ask_who_hears(monkeypatch: pytest.MonkeyPatch) -> None:
    near, far = uuid4(), uuid4()

    async def only_near(_db: Any, area_id: UUID, asked: Iterable[UUID]) -> set[UUID]:
        assert area_id == AREA
        return set(asked) & {near}

    class _Db:
        async def fetch(self, *_: Any) -> list[dict[str, UUID]]:
            return [{"id": near, "responder_id": far}, {"id": far, "responder_id": far}]

        async def fetchval(self, *_: Any) -> list[str]:
            return ["fire_volunteer"]

    for module in (alarm_notify, fire_code_notify):
        monkeypatch.setattr(module, "who_hears", only_near)
    db: Any = _Db()
    assert await alarm_notify.staff_on(db, AREA) == {near}
    recipients = fire_code_notify.recipients
    assert await recipients(db, AREA, "FC-7", uuid4()) == [near]
    # The crews on it and, for a casualty, the hub are always told.
    assert set(await recipients(db, AREA, "FC-1", uuid4())) == {near, far}
    assert set(await recipients(db, AREA, "FC-8", uuid4())) == {near, far}


# --------------------------------------------------------------------------- #
# The clock, and what else calls the next cities
# --------------------------------------------------------------------------- #
def _waiting(
    reach: int = OWN_CITY, others: dict[str, int] | None = None, **changes: Any
) -> dict[str, Any]:
    """A fire as the clock reads it: the fire service was alerted up to `reach`,
    each of the `others` as far as said."""
    far = {"bfp": reach, "fire_volunteer": reach, **(others or {})}
    steps = [(agency, step) for agency in sorted(far) for step in range(1, far[agency] + 1)]
    return {
        "area_id": AREA, "alarm_level": None, "age": 200.0, "since_neighbours": None,
        "agencies": [agency for agency, _ in steps], "reaches": [step for _, step in steps],
        "acknowledged": [], "going": [], "more_units": False, **changes,
    }


@pytest.mark.parametrize(
    ("fire", "called"),
    [
        (_waiting(age=100.0), None),
        (_waiting(), (NEIGHBOURS, "unacknowledged", set())),
        # Police acknowledged it: still no fire station, but police answered.
        (_waiting(acknowledged=["police"]), (NEIGHBOURS, "unacknowledged", {"police"})),
        (_waiting(acknowledged=["bfp"]), None),
        (_waiting(acknowledged=["bfp"], age=500.0), (NEIGHBOURS, "nobody_going", set())),
        (_waiting(acknowledged=["bfp"], going=["fire_volunteer"], age=900.0), None),
        (_waiting(reach=NEIGHBOURS, age=300.0, since_neighbours=100.0), None),
        (
            _waiting(reach=NEIGHBOURS, age=400.0, since_neighbours=200.0),
            (EVERYONE, "unacknowledged", set()),
        ),
        # A server that slept through it does not ring for an old fire.
        (_waiting(age=3601.0), None),
        # But a level it did not alert for, it does, even with crews there.
        (
            _waiting(age=9000.0, alarm_level="third_alarm", going=["bfp"]),
            (NEIGHBOURS, "alarm", set()),
        ),
        (_waiting(alarm_level="fifth_alarm"), (EVERYONE, "alarm", set())),
        (_waiting(reach=NEIGHBOURS, age=9000.0, alarm_level="second_alarm"), None),
        # Medical was asked for only after the neighbours were called: its own
        # are needed as well, whatever they were called for (v1.12.71).
        (
            _waiting(NEIGHBOURS, {"medical": 1}, age=9000.0, alarm_level="second_alarm"),
            (NEIGHBOURS, "alarm", set()),
        ),
        (
            _waiting(NEIGHBOURS, {"medical": 1}, age=9000.0, more_units=True),
            (NEIGHBOURS, "more_units", set()),
        ),
        (
            _waiting(NEIGHBOURS, {"medical": 1}, age=300.0, since_neighbours=100.0),
            (NEIGHBOURS, "unacknowledged", set()),
        ),
        (
            _waiting(EVERYONE, {"medical": 1}, age=500.0, since_neighbours=300.0),
            (EVERYONE, "unacknowledged", set()),
        ),
        # A crew is there by now, or nobody has asked for more: its own city's.
        (_waiting(NEIGHBOURS, {"medical": 1}, age=900.0, going=["bfp"]), None),
        (_waiting(NEIGHBOURS, {"medical": 1}, age=9000.0), None),
        # Police that have answered are not asked about at every tick.
        (
            _waiting(
                NEIGHBOURS, {"police": 1}, age=300.0, since_neighbours=100.0,
                acknowledged=["police"],
            ),
            None,
        ),
        # An alarm calls their neighbours too.
        (
            _waiting(
                NEIGHBOURS, {"police": 1}, alarm_level="third_alarm", acknowledged=["police"]
            ),
            (NEIGHBOURS, "alarm", set()),
        ),
        # Backup from one agency is no call for the others.
        (_waiting(NEIGHBOURS, {"medical": 1}, age=100.0), None),
    ],
)
async def test_each_tick(
    fire: dict[str, Any],
    called: tuple[int, str, set[str]] | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[int, str, set[str]]] = []

    async def alert(_db: Any, area_id: UUID, reach: int, reason: str, **kw: Any) -> int:
        assert area_id == AREA
        calls.append((reach, reason, set(kw["leave_out"])))
        return 4

    class _Db:
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            assert args == (["bfp", "fire_volunteer"], "FC-7")
            return [fire]

    monkeypatch.setattr(station_alerts, "alert_more_stations", alert)
    told = await station_alerts.run_station_alerts(_Db())  # type: ignore[arg-type]
    assert calls == ([] if called is None else [called])
    assert told == (0 if called is None else 4)


async def test_an_alarm_and_the_clock_each_call_whom_they_concern(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """At a 2nd alarm nobody has acknowledged for long: police, who have, are
    needed from the next cities; the fire service from everywhere."""
    calls: list[tuple[int, str, set[str]]] = []

    async def alert(_db: Any, _area: UUID, reach: int, reason: str, **kw: Any) -> int:
        calls.append((reach, reason, set(kw["leave_out"])))
        return 1

    class _Db:
        async def fetch(self, *_: Any) -> list[dict[str, Any]]:
            return [
                _waiting(
                    NEIGHBOURS, {"police": 1}, age=400.0, since_neighbours=200.0,
                    alarm_level="second_alarm", acknowledged=["police"],
                )
            ]

    monkeypatch.setattr(station_alerts, "alert_more_stations", alert)
    assert await station_alerts.run_station_alerts(_Db()) == 2  # type: ignore[arg-type]
    assert calls == [(NEIGHBOURS, "alarm", set()), (EVERYONE, "unacknowledged", {"police"})]


async def test_one_fire_that_fails_does_not_stop_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other, alerted = uuid4(), []

    async def alert(_db: Any, area_id: UUID, *_: Any, **__: Any) -> int:
        if area_id == AREA:
            raise RuntimeError("no")
        alerted.append(area_id)
        return 1

    class _Db:
        async def fetch(self, *_: Any) -> list[dict[str, Any]]:
            return [_waiting(), _waiting(area_id=other)]

    monkeypatch.setattr(station_alerts, "alert_more_stations", alert)
    assert await station_alerts.run_station_alerts(_Db()) == 1  # type: ignore[arg-type]
    assert alerted == [other]


def test_the_server_starts_and_stops_the_clock() -> None:
    main = (ROOT / "app/main.py").read_text(encoding="utf-8")
    assert "    start_station_alerts_scheduler()" in main
    assert "    shutdown_station_alerts_scheduler()" in main


class _Calls:
    """Stands in for alert_more_stations and the background runner."""

    def __init__(self) -> None:
        self.more: list[tuple[int, str, Any]] = []
        self.jobs: list[Any] = []

    async def alert(self, _db: Any, area_id: UUID, reach: int, reason: str, **kw: Any) -> int:
        assert area_id == AREA
        self.more.append((reach, reason, kw.get("agencies")))
        return 0

    def spawn(self, job: Any) -> None:
        self.jobs.append(job)

    async def run(self) -> None:
        while self.jobs:
            await self.jobs.pop(0)


async def test_a_raise_tells_those_on_it_first_and_then_calls_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls, order = _Calls(), []

    async def raised(*_: Any, **__: Any) -> None:
        order.append(len(calls.more))
        raise RuntimeError("a failed push")

    monkeypatch.setattr(alarm_requests, "notify_alarm_raised", raised)
    monkeypatch.setattr(alarm_requests, "alert_more_stations", calls.alert)
    for level in ("second_alarm", "general_alarm"):
        with pytest.raises(RuntimeError):
            await alarm_requests._alert_for_alarm(
                None, AREA, level, uuid4(), []  # type: ignore[arg-type]
            )
    assert calls.more == [(NEIGHBOURS, "alarm", None), (EVERYONE, "alarm", None)]
    assert order == [0, 1], "each raise was told before its new stations were called"


@pytest.mark.parametrize(("code", "expected"), [("FC-7", [(NEIGHBOURS, "more_units", None)]),
                                                 ("FC-6", [])])
async def test_the_code_for_more_units_calls_the_neighbours(
    code: str, expected: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _Calls()

    async def nothing(*_: Any, **__: Any) -> None:
        return None

    class _Db:
        @asynccontextmanager
        async def acquire(self) -> AsyncIterator[_Db]:
            yield self

        @asynccontextmanager
        async def transaction(self) -> AsyncIterator[None]:
            yield

        async def execute(self, *_: Any) -> None:
            return None

        async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
            if "from public.fire_codes" in query:
                return {
                    "code_number": code, "name": "Additional Units Needed",
                    "target_role": "response_team", "target_agency": None, "is_active": True,
                }
            if "insert into" not in query:
                return None  # not pressed just now
            return {
                "id": uuid4(), "fire_code_id": args[0], "area_id": args[1],
                "pressed_by": args[2], "pressed_at": NOW, "notes": args[3],
            }

        async def fetchval(self, *_: Any) -> int:
            return 1

    for name in ("assert_org_going", "finish_incident_change", "notify_fire_code"):
        monkeypatch.setattr(fire_codes, name, nothing)
    monkeypatch.setattr(fire_codes, "alert_more_stations", calls.alert)
    monkeypatch.setattr(fire_codes.fire_broadcast, "spawn", calls.spawn)
    await fire_codes.press_fire_code(
        uuid4(), fire_codes.FireCodePressRequest(area_id=AREA), None,  # type: ignore[arg-type]
        AuthenticatedUser(id=uuid4(), role="sub_admin", agency_type="bfp"),
        _Db(),  # type: ignore[arg-type]
    )
    await calls.run()
    assert calls.more == expected


async def test_a_request_for_backup_calls_that_agencys_neighbours(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _Calls()
    monkeypatch.setattr(field_requests, "alert_more_stations", calls.alert)
    monkeypatch.setattr(field_requests.fire_broadcast, "spawn", calls.spawn)
    for agency in ("fire_volunteer", "medical"):
        field_requests._alert_backup(None, AREA, agency)  # type: ignore[arg-type]
    await calls.run()
    assert calls.more == [
        (NEIGHBOURS, "backup", ["fire_volunteer", "bfp"]), (NEIGHBOURS, "backup", ["medical"]),
    ]


async def test_backup_is_asked_of_the_organizations_around_the_fire() -> None:
    db: Any = _World(alerted=FIRST)
    asked = {"Makati", "Taguig", "Quezon City", "Valenzuela"}
    assert await near_enough(db, AREA, asked) == {"Makati", "Taguig"}
    # None around it: the nearest one, not nobody.
    assert await near_enough(db, AREA, {"Quezon City", "Valenzuela"}) == {"Quezon City"}
    # Once it alerted everyone, everyone may be asked.
    db.steps["bfp", EVERYONE] = Step("bfp", EVERYONE, None, "alarm")
    assert await near_enough(db, AREA, asked) == asked
    assert await near_enough(_World(metres={}), AREA, asked) == asked  # type: ignore[arg-type]
    broken: Any = _World(alerted=FIRST, broken="cross join fire")
    assert await near_enough(broken, AREA, asked) == asked


async def test_only_those_organizations_get_the_request_for_backup() -> None:
    there = [("BFP Makati", "Makati"), ("BFP Quezon City", "Quezon City"), ("BFP", None)]

    class _Db(_World):
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            if "o.agency_type = any($1::public.agency_type[]) and o.id <> $2" in query:
                return [{"id": uuid4(), "name": name, "city": city} for name, city in there]
            return await super().fetch(query, *args)

    access = admin_access(_admin())
    assert access is not None
    asked = await field_requests._organizations_to_ask(
        _Db(alerted=FIRST),  # type: ignore[arg-type]
        OrganizationRequestCreate(area_id=AREA, kind="backup", backup_agency="bfp"),
        access,
        False,
    )
    assert [o["name"] for o in asked] == ["BFP Makati", "BFP"]


# --------------------------------------------------------------------------- #
# What a screen shows
# --------------------------------------------------------------------------- #
def _account(city: str | None, agency: str = "bfp", **changes: Any) -> AuthenticatedUser:
    return AuthenticatedUser(**{
        "id": uuid4(), "role": "sub_admin", "agency_type": agency,
        "primary_org_id": uuid4(), "org_city": city, "org_agency_type": agency, **changes,
    })


async def test_a_fire_says_whether_it_is_for_the_readers_station() -> None:
    db: Any = _World(alerted=FIRST)

    async def alerted(user: AuthenticatedUser | None) -> bool | None:
        seen = (await seen_by(db, user, [AREA]))[AREA]
        assert seen.city == "Pasay"
        return seen.alerted

    assert await alerted(_account("Pasay")) is True
    assert await alerted(_account("Taguig")) is False
    assert await alerted(_account(None)) is True
    assert await alerted(_account("Taguig", org_is_central_hub=True)) is True
    # An Admin has no agency of its own: its organization's.
    admin = {"role": "admin", "agency_type": None}
    assert await alerted(_account("Makati", **admin)) is True
    assert await alerted(_account("Makati", "police", role="admin", agency_type=None)) is False
    # A live message is for nobody in particular.
    assert await alerted(None) is None
    # Whoever helps by themself sees it as theirs.
    helping = _account("Taguig")
    db.on_it = {helping.id}
    assert await alerted(helping) is True


async def test_a_fire_says_when_it_called_the_readers_station() -> None:
    """A console opened since rings for a recent call, however old the fire is."""
    later = NOW + timedelta(minutes=40)
    db: Any = _World(alerted=[
        *(Step(s.agency, s.reach, s.cities, s.reason, NOW) for s in FIRST),
        Step("bfp", NEIGHBOURS, frozenset({"Taguig"}), "alarm", later),
        Step("bfp", EVERYONE, None, "alarm", later + timedelta(minutes=5)),
    ])

    async def since(user: AuthenticatedUser | None) -> Any:
        return (await seen_by(db, user, [AREA]))[AREA].alerted_at

    assert await since(_account("Pasay")) == NOW, "the first time counts"
    assert await since(_account("Taguig")) == later
    assert await since(_account("Marikina")) == later + timedelta(minutes=5)
    # Not called, or called by no step: its report's time is the one to go by.
    assert await since(_account("Marikina", "fire_volunteer")) is None
    assert await since(None) is None
    assert await since(_account("Taguig", org_is_central_hub=True)) is None
    # One without a city hears every fire, and medical from when it was asked for.
    assert await since(_account(None)) == NOW
    db.steps["medical", OWN_CITY] = Step("medical", OWN_CITY, frozenset({"Pasay"}), "new", later)
    assert await since(_account("Pasay", "medical")) == later
    assert await since(_account(None, "medical")) == later


async def test_the_steps_are_told_as_one_line_each() -> None:
    later = NOW + timedelta(minutes=3)
    db: Any = _World(alerted=[
        *FIRST,
        Step("fire_volunteer", NEIGHBOURS, frozenset({"Taguig"}), "unacknowledged", later),
        Step("bfp", NEIGHBOURS, frozenset({"Manila"}), "unacknowledged", later),
        Step("fire_volunteer", EVERYONE, None, "alarm", later),
    ])
    [first, second, third] = (await seen_by(db, None, [AREA]))[AREA].alerts
    assert first["cities"] == ["Pasay", "Makati"], "the fire's own first"
    assert second["cities"] == ["Manila", "Taguig"] and second["alerted_at"] == later
    assert third["everyone"] is True and third["cities"] == [] and third["reason"] == "alarm"
    # A step that found nobody else to alert is not shown.
    quiet: Any = _World(alerted=[*FIRST, Step("bfp", NEIGHBOURS, frozenset(), "alarm")])
    assert len((await seen_by(quiet, None, [AREA]))[AREA].alerts) == 1


async def test_an_agency_asked_for_later_is_a_step_of_its_own() -> None:
    """Not one more city of the first alert, which it wasn't in."""
    then, after = NOW + timedelta(minutes=6), NOW + timedelta(minutes=7)
    db: Any = _World(alerted=[
        *FIRST,
        Step("fire_volunteer", NEIGHBOURS, frozenset({"Taguig"}), "alarm", NOW),
        Step("barangay", OWN_CITY, frozenset({"Pasay"}), "new", then),
        Step("medical", OWN_CITY, frozenset({"Pasay", "Makati"}), "new", then),
        Step("medical", NEIGHBOURS, frozenset({"Manila"}), "alarm", after),
    ])
    alerts = (await seen_by(db, None, [AREA]))[AREA].alerts
    assert [(a["agencies"], a["cities"], a["reason"], a["alerted_at"]) for a in alerts] == [
        ([], ["Pasay", "Makati"], "new", NOW),
        ([], ["Taguig"], "alarm", NOW),
        (["barangay", "medical"], ["Pasay", "Makati"], "asked", then),
        (["medical"], ["Manila"], "alarm", after),
    ]
    # Everywhere at once, where the fire has no city.
    outside: Any = _World(alerted=[
        Step("fire_volunteer", EVERYONE, None, "no_place", NOW),
        Step("medical", EVERYONE, None, "no_place", then),
    ])
    [first, medical] = (await seen_by(outside, None, [AREA]))[AREA].alerts
    assert (first["reason"], first["agencies"]) == ("no_place", [])
    assert (medical["reason"], medical["agencies"], medical["everyone"]) == (
        "asked", ["medical"], True,
    )


async def test_a_fire_from_before_is_everyones_and_an_unread_one_says_nothing() -> None:
    before: Any = _World()
    seen = (await seen_by(before, _account("Valenzuela"), [AREA]))[AREA]
    assert seen.alerted is True and seen.alerts == []
    broken: Any = _World(alerted=FIRST, broken="left join public.barangays b")
    assert await seen_by(broken, _account("Pasay"), [AREA]) == {}
    assert await seen_by(before, _account("Pasay"), []) == {}


def test_an_agency_nobody_asked_for_follows_the_first_alert() -> None:
    """An Admin's console lists every fire, also those not for its agency."""
    alerted = Alerted((
        *FIRST, Step("fire_volunteer", NEIGHBOURS, frozenset({"Taguig"}), "alarm"),
    ))
    assert alerted.includes("medical", "Pasay") and not alerted.includes("medical", "Taguig")
    assert alerted.includes("fire_volunteer", "Taguig") and not alerted.includes("bfp", "Taguig")


async def test_a_bfp_station_is_asked_for_the_alarm_of_its_own_fires() -> None:
    pasay, taguig = _account("Pasay"), _account("Taguig")
    db: Any = _World(
        Person(pasay.id, "bfp", "Pasay"), Person(taguig.id, "bfp", "Taguig"), alerted=FIRST
    )
    assert await answers_alarm(db, pasay, [AREA]) == {AREA: True}
    assert await answers_alarm(db, taguig, [AREA]) == {AREA: False}
    assert await answers_alarm(db, _account(None), [AREA]) == {AREA: True}
    assert await answers_alarm(db, taguig, []) == {}


async def test_the_alarm_requests_say_whose_they_are() -> None:
    pasay, taguig = _account("Pasay"), _account("Taguig")
    waiting = {
        "id": uuid4(), "area_id": AREA, "requested_by": uuid4(), "status": "pending",
        "requested_alarm_level": "second_alarm", "created_at": NOW, "updated_at": NOW,
    }

    class _Db(_World):
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            if "from public.alarm_requests a" in query:
                return [waiting, {**waiting, "id": uuid4(), "status": "approved"}]
            return await super().fetch(query, *args)

    db = _Db(Person(pasay.id, "bfp", "Pasay"), Person(taguig.id, "bfp", "Taguig"), alerted=FIRST)
    for user, ours in ((pasay, True), (taguig, False)):
        listed = await alarm_requests.list_alarm_requests(
            user, db, None, None, 200  # type: ignore[arg-type]
        )
        # One that was answered waits for nobody.
        assert [r.alerted for r in listed] == [ours, None]


# --------------------------------------------------------------------------- #
# The migration
# --------------------------------------------------------------------------- #
def test_the_migration_only_adds() -> None:
    sql = " ".join(MIGRATION.read_text(encoding="utf-8").lower().split())
    for wanted in (
        "add column if not exists city text",
        "create table if not exists public.area_alerts",
        "add column if not exists reach smallint not null default 1",
        "alter table public.area_alerts enable row level security",
        "revoke all on public.area_alerts from anon, authenticated",
        "where o.city is null",
    ):
        assert wanted in sql, wanted
    for forbidden in ("drop table", "drop column", "delete from", "truncate", "create policy",
                      "grant "):
        assert forbidden not in sql, forbidden


def test_it_finds_the_one_city_a_name_or_address_names() -> None:
    """Tried on the real organizations too, in a transaction that was undone."""
    sql = MIGRATION.read_text(encoding="utf-8")
    pairs = sql.split("with places (city, pattern)")[1].split("named as")[0]
    places = re.findall(r"\('([^']+)', '([^']+)'\)", pairs)
    assert [city for city, _ in places] == list(CITIES)
    [region] = re.findall(r"regexp_replace\(concat_ws\([^)]+\), '([^']+)', ' ', 'gi'\)", sql)
    assert "having count(*) = 1" in sql, "two cities named: its Admin says which"

    def named(text: str) -> list[str]:
        rest = re.sub(region, " ", text, flags=re.I)
        return [city for city, name in places if re.search(rf"\b{name}\b", rest, re.I)]

    assert named("Pasay City, Metro Manila") == ["Pasay"]
    assert named("Tondo, Manila, Metro Manila") == ["Manila"]
    assert named("PARANAQUE Volunteers") == ["Parañaque"]
    assert named("BFP Quezon  City") == ["Quezon City"]
    assert named("Metro Manila") == [] and named("Makatindig Brigade") == []
    assert named("Pasay-Makati Volunteers") == ["Makati", "Pasay"]


# --------------------------------------------------------------------------- #
# What the API says
# --------------------------------------------------------------------------- #
SUMMARY = {
    "id": AREA, "designation": "Near F. Victor Street", "status": "reported",
    "centroid_lat": 14.54, "centroid_lng": 121.0, "report_count": 1, "confidence_score": 40.0,
    "confidence_band": "low", "reported_at": NOW, "updated_at": NOW,
}


async def test_the_list_marks_the_fires_of_other_cities() -> None:
    elsewhere = _account("Quezon City")

    class _Db(_World):
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            if "order by a.reported_at desc" in query:
                return [dict(SUMMARY)]
            return await super().fetch(query, *args)

    async def listed(db: _World, user: AuthenticatedUser) -> Any:
        [item] = await incidents.list_incidents(
            user, db, True, None, 100, 0  # type: ignore[arg-type]
        )
        return item

    # Still listed: it may be followed, and helped.
    item = await listed(_Db(alerted=FIRST), elsewhere)
    assert (item.city, item.alerted) == ("Pasay", False)
    ours = await listed(_Db(alerted=FIRST), _account("Pasay"))
    assert (ours.alerted, ours.alerted_at) == (True, NOW)
    # Read from a database without the migration, or a failed look-up: as before.
    item = await listed(_Db(alerted=FIRST, broken="area_alerts"), elsewhere)
    assert (item.city, item.alerted) == (None, None)


def test_citizens_hear_nothing_of_other_stations() -> None:
    assert "stations_alerted" not in REPORTER_MESSAGES


# --------------------------------------------------------------------------- #
# Where a station stands
# --------------------------------------------------------------------------- #
PASAY_ORG = uuid4()


def _admin(org: UUID | None = PASAY_ORG, *, hub: bool = False) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role="admin", primary_org_id=org, org_name="BFP Pasay",
        org_agency_type="barangay" if hub else "bfp", org_is_active=True, org_is_central_hub=hub,
    )


class _OrgDb:
    def __init__(self, city: str | None = None) -> None:
        self.row: dict[str, Any] | None = {"name": "BFP Pasay", "city": city}
        self.saved: list[tuple[Any, ...]] = []

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[_OrgDb]:
        yield self

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        yield

    async def fetchval(self, query: str, *args: Any) -> bool:
        assert "is_practice" in query
        return True

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        assert query.endswith("for update")
        return self.row

    async def execute(self, query: str, *args: Any) -> str:
        self.saved.append(args)
        return "UPDATE 1"


@pytest.fixture
def audits(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []

    async def audit(*_: Any, **entry: Any) -> None:
        written.append(entry)

    monkeypatch.setattr(organizations, "record_audit", audit)
    return written


async def _set_city(db: _OrgDb, admin: AuthenticatedUser, city: str = "Pasay") -> Any:
    return await organizations.set_city(
        PASAY_ORG, CityUpdate(city=city), None, admin, db  # type: ignore[arg-type]
    )


async def test_an_admin_says_where_its_station_stands(audits: list[dict[str, Any]]) -> None:
    db = _OrgDb()
    assert (await _set_city(db, _admin())).city == "Pasay"
    assert db.saved == [(PASAY_ORG, "Pasay")]
    assert audits[0]["action"] == "organization.city"
    assert (audits[0]["before_state"], audits[0]["after_state"]) == (
        {"city": None}, {"city": "Pasay"}
    )
    # The same one again changes nothing, and is not written twice.
    db = _OrgDb("Pasay")
    await _set_city(db, _admin())
    assert db.saved == [] and len(audits) == 1


async def test_only_its_own_admin_or_who_governs_all_says_it(audits: list[Any]) -> None:
    with pytest.raises(ForbiddenError):
        await _set_city(_OrgDb(), _admin(uuid4()))
    for who in (_admin(uuid4(), hub=True), _admin(None)):
        assert (await _set_city(_OrgDb(), who)).city == "Pasay"
    gone = _OrgDb()
    gone.row = None
    with pytest.raises(NotFoundError):
        await _set_city(gone, _admin())


def test_only_one_of_the_17_is_a_city() -> None:
    for wrong in ("Metro Manila", "pasay", "", "Quezon"):
        with pytest.raises(ValidationError):
            CityUpdate(city=wrong)  # type: ignore[arg-type]


async def test_the_console_is_told_its_organizations_city() -> None:
    admin = _admin().model_copy(update={"org_city": "Pasay"})
    body = (await auth.me(admin)).model_dump(mode="json")
    assert body["console"]["organization"]["city"] == "Pasay"
    assert "org_city" not in body
    # Read so that a server on the database from before still signs people in.
    assert "to_jsonb(o) ->> 'city' as org_city" in deps.CURRENT_USER_SQL
    assert "to_jsonb(o) ->> 'city' as city" in organizations._ORG_COLS


def test_the_form_asks_for_the_city() -> None:
    form = {**application._FORM, "city": "Pasay"}
    db = application._Form()
    mail = application._serve(db)
    with TestClient(app) as client:
        body = client.post("/affiliates/register", json=form)
        assert body.status_code == 201, body.text
        assert body.json()["details"]["city"] == "Pasay"
        assert "City: Pasay" in body.json()["message"]
        # A page still open from before the release sends none.
        assert client.post("/affiliates/register", json=application._FORM).status_code == 201
        wrong = client.post("/affiliates/register", json={**form, "city": "Cavite"})
        assert wrong.status_code == 422
    app.dependency_overrides.clear()
    assert len(mail.sent) == 2


@pytest.mark.parametrize(
    ("given", "saved"), [("Pasay", "Pasay"), (None, None), ("Cavite", None)]
)
async def test_an_accepted_organization_stands_where_the_form_says(
    given: str | None, saved: str | None
) -> None:
    class _Db(application._Db):
        city: str | None = None

        async def execute(self, query: str, *args: Any) -> str:
            if "update public.organizations set city" in query:
                assert self.inside and args[0] in self.orgs
                self.city = args[1]
                return "UPDATE 1"
            return await super().execute(query, *args)

    db = _Db(details=json.dumps(
        {"contact_first_name": "Ramon", "contact_last_name": "Dizon", "city": given}
    ))
    await application._accept(db)
    assert db.city == saved
