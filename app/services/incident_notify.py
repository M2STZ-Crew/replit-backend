"""Citizen-facing FCM pushes for incident lifecycle changes.

When staff act on an incident (verify / dispatch / on route / arrived / resolve /
reject), the citizens who reported it get a push — delivered even when the app is
closed (FCM notification payload). Complements the 100 m neighborhood worker,
which notifies *neighbors* (and excludes the reporter).

v1.12.6: staff hear about a new fire. Under v10 a responder learnt of an
incident from the dispatch push; v11 removed dispatch, and with it the only push
staff ever got for a new fire. Now every active responder and coordinator whose
agency can see the incident gets one, with the fire alarm, the moment the first
report makes it.

v1.12.9: each hears their own agency's recording, and a coordinator who does
not open it is reminded (app/workers/coordinator_pings.py).

v1.12.65: a recording plays only for what it was made for
(``fcm.recordings_for``): a new fire, a report's stages, a request to BFP and
its yes. A call for help on scene, a request for water, equipment or backup and
BFP's no have none, so they only vibrate.

v1.12.69: a new fire alerts its own city's stations first, and others when help
is needed (:func:`alert_more_stations`). Which ones, and when, is
app/services/alert_reach.py's to say.

v1.12.71: an agency that only a later report asks for, or its reporter with
"Need more help?", is alerted then (:func:`alert_agencies_asked_later`).

v1.12.74: the alarm rings before anything is written beside it, and is rung again
if something stopped it on the way (:func:`ring_unsent`). It counts the phones and
consoles it reached: with none, the next stations are asked at once, and whoever
reported the fire is told to call 911 (:func:`ring_stations`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Collection, Mapping
from typing import Any
from uuid import UUID

from app.core.logging import get_logger
from app.db.session import Database
from app.integrations.fcm import (
    STAGE_SOUNDS,
    PushResult,
    PushService,
    sound_for_agency,
    staff_voice,
    token_versions,
)
from app.realtime.manager import manager
from app.schemas.alarm import AlarmRequestResponse, alarm_label
from app.services import staff_copy
from app.services.access import acting_agency
from app.services.alert_reach import (
    CLOCK_STOPS_S,
    EVERYONE,
    NEIGHBOURS,
    OWN_CITY,
    Person,
    alerted_by,
    city_sql,
    claim_unsent,
    confirm,
    consoles_of,
    place_of,
    record,
    stations_reached,
    step_cities,
    who_hears,
)
from app.services.citizen_copy import (
    DEFAULT_LANGUAGE,
    REPORTER_MESSAGES,
    Language,
    by_language,
    language_of,
    languages_of,
    verified_by,
)
from app.services.fire_broadcast import spawn
from app.services.incident import (
    COORDINATING_AGENCIES,
    OBSERVER_AGENCIES,
    active_area_sql,
)
from app.services.map_feed import publish_area_change
from app.services.notification_inbox import record_inbox
from app.services.org_standing import not_frozen_sql
from app.services.practice import (
    is_practice,
    recipients_sql,
    same_kind_as_user_sql,
)
from app.services.push_tokens import retire_tokens
from app.services.verifier import fetch_verifier
from app.workers.coordinator_pings import start_pings

log = get_logger(__name__)


def staff_agencies_for(asked: list[str]) -> list[str]:
    """The staff agencies that can see an incident whose reports asked ``asked``.

    Incident visibility (``visible_agencies``) read the other way round: each
    agency sees what was asked of it, and the two fire agencies see each other's
    — so a fire asked of the Fire Volunteers reaches BFP too.
    """
    wanted = set(asked)
    fire = bool(wanted & set(COORDINATING_AGENCIES))
    return [
        agency
        for agency in (*COORDINATING_AGENCIES, *OBSERVER_AGENCIES)
        if agency in wanted or (fire and agency in COORDINATING_AGENCIES)
    ]


# A fire (a), its kind, and the agencies its reports ask for.
_ASKED_COLS = """
        a.designation, a.is_practice,
        array(select distinct unnest(r.selected_agencies)::text
              from public.area_reports ar
              join public.reports r on r.id = ar.report_id
              where ar.area_id = a.id) as asked
"""

# Who is on the fire already: whoever reported or acknowledged it, or is going.
_ON_IT_SQL = """
select aa.user_id from public.area_acceptances aa where aa.area_id = $1
union
select d.responder_id from public.dispatch_logs d
 where d.area_id = $1 and d.status <> 'withdrawn'
union
select r.reporter_id
  from public.area_reports ar join public.reports r on r.id = ar.report_id
 where ar.area_id = $1 and r.reporter_id is not null
"""


async def _stations(db: Database, agencies: list[str], practice: bool) -> list[Person]:
    """Every active coordinator and responder of these agencies, of one kind
    (practice or real), with their station's city."""
    rows = await db.fetch(
        f"""
        select u.id, u.role::text as role, u.agency_type::text as agency_type,
               {city_sql()} as city
        from public.users u
        left join public.organizations o on o.id = u.primary_org_id
        where u.role in ('sub_admin', 'response_team')
          and u.is_active
          and {not_frozen_sql()}
          and u.agency_type = any($1::public.agency_type[])
          -- Practice fires reach practice staff only (v1.12.54).
          and {recipients_sql(practice, "u")}
        """,
        agencies,
    )
    return [Person.of(r) for r in rows]


def _in_step(cities: Mapping[str, frozenset[str] | None], person: Person) -> bool:
    """Whether a step that alerts these cities alerts this person's station."""
    names = cities.get(person.agency)
    return person.city is None or names is None or person.city in names


async def _first_step(
    db: Database, area_id: UUID, agencies: list[str], people: list[Person], practice: bool
) -> tuple[int, dict[str, frozenset[str] | None], list[Person]]:
    """Write down a fire's first alert to these agencies, in its own city and
    those close to it, or everywhere if it is outside Metro Manila. Its reach,
    the cities of those agencies this call is the one to alert, and whom of these
    people: of two reports at once, each agency is alerted by one."""
    place = await place_of(db, area_id)
    cities = step_cities(
        OWN_CITY, agencies, people, await consoles_of(db, practice) if place else (), place
    )
    reach, reason = (OWN_CITY, "new") if place else (EVERYONE, "no_place")
    ours = await record(db, area_id, reach, reason, cities)
    mine = {agency: names for agency, names in cities.items() if agency in ours}
    return reach, mine, [p for p in people if p.agency in mine and _in_step(mine, p)]


async def _write_everyone(db: Database, area_id: UUID, agencies: list[str]) -> None:
    """Write down that a fire alerted everyone, or its next report would alert
    them all again."""
    try:
        await record(db, area_id, EVERYONE, "no_place", dict.fromkeys(agencies))
    except Exception:
        log.error("everyone_alerted_unwritten", area_id=str(area_id), exc_info=True)


def _open_consoles(agency: str, cities: frozenset[str] | None, practice: bool) -> int:
    """The Admins whose open console rings for this agency's stations in these
    cities (None: everywhere). The central hub's rings for every fire."""
    return sum(
        1
        for admin in manager.admins()
        if admin.is_practice is practice
        and (
            admin.org_is_central_hub
            or (
                acting_agency(admin) == agency
                and (cities is None or admin.org_city is None or admin.org_city in cities)
            )
        )
    )


async def _alert_stations(
    db: Database,
    area_id: UUID,
    people: list[Person],
    words: Callable[[Language], tuple[str, str]],
    *,
    cities: Mapping[str, frozenset[str] | None],
    practice: bool,
    reach: int = OWN_CITY,
) -> int:
    """Push, with their agency's alarm, a fire that is new to these people; then
    put it in their inbox and remind its coordinators until they open it. Returns
    the phones that took it.

    ``cities`` are the agencies this step alerts, and where. Each counts as
    alerted once its phones have it (alert_reach.confirm), or if it has none; one
    whose phones could all not be reached is rung again (:func:`ring_unsent`). A
    phone whose settings keep RepLiT quiet gets it too, but is not reached by it.
    """
    staff_ids = [p.id for p in people]
    agency_of = {p.id: p.agency for p in people}
    data = {"area_id": str(area_id), "event": "incident_new"}
    # In each one's language (staff_copy); the sound is still their agency's.
    languages = await languages_of(db, staff_ids) if staff_ids else {}
    token_rows = (
        await db.fetch(
            "select d.user_id, d.fcm_token, d.app_version, "
            "(to_jsonb(d) ->> 'alerts_on')::boolean as alerts_on "
            "from public.device_tokens d where d.user_id = any($1::uuid[]) and d.is_active",
            staff_ids,
        )
        if staff_ids
        else []
    )
    versions = token_versions(token_rows)
    groups: dict[tuple[str, bool, Language], list[str]] = {}
    for t in token_rows:
        key = (
            agency_of[t["user_id"]],
            t.get("alerts_on") is not False,
            languages.get(t["user_id"], DEFAULT_LANGUAGE),
        )
        groups.setdefault(key, []).append(t["fcm_token"])
    # The open consoles ring from this, while the phones are being told.
    spawn(publish_area_change(db, area_id))
    push = PushService()
    sent = {agency: PushResult() for agency in cities}
    reached = dict.fromkeys(cities, 0)
    # The fire service first, and in it the phones that ring.
    for group in sorted(groups, key=lambda g: (g[0] not in COORDINATING_AGENCIES, not g[1], g)):
        agency, rings, language = group
        title, body = words(language)
        result = await push.send_to_tokens(
            tokens=groups[group],
            title=title,
            body=body,
            data={"type": "incident_new", **data},
            sound=sound_for_agency(agency),
            tag=f"incident-{area_id}",
            versions=versions,
        )
        sent[agency].add(result)
        reached[agency] += result.success_count if rings else 0
    await confirm(
        db,
        area_id,
        reach,
        {
            agency: reached[agency] + _open_consoles(agency, names, practice)
            for agency, names in cities.items()
            if not sent[agency].undelivered
        },
    )

    # Everything beside the alarm, now that it is out.
    await retire_tokens(db, [t for result in sent.values() for t in result.invalid_tokens])
    for language, ids in by_language(languages).items():
        title, body = words(language)
        await record_inbox(db, ids, "incident_new", title, body, data)
    coordinators = [p.id for p in people if p.role == "sub_admin"]
    if coordinators:
        try:
            await start_pings(db, area_id, coordinators, reach)
        except Exception:
            log.error("coordinator_pings_start_failed", area_id=str(area_id), exc_info=True)
    return sum(result.success_count for result in sent.values())


# Seconds before an alarm that stumbled is tried once more.
_AGAIN_S = 0.5


async def ring_stations(
    db: Database, area_id: UUID, *, reported_by: UUID | None = None, answered: bool = False
) -> int | None:
    """Ring the stations of a new fire (v1.12.74). Never raises: what stumbles is
    tried again at once, and then by the clock (app/workers/station_alerts.py).

    Returns how many phones and open consoles of the fire service were reached;
    None: not known. ``answered``: whoever reported it is of the fire service, so
    nobody else is asked in their place if there are none.
    """
    try:
        await notify_staff_new_incident(db, area_id, reported_by=reported_by)
    except Exception:
        log.error("station_alarm_stumbled", area_id=str(area_id), exc_info=True)
        await asyncio.sleep(_AGAIN_S)
        try:
            await ring_unsent(db, area_id, after=0, reported_by=reported_by)
        except Exception:
            log.error("station_alarm_failed", area_id=str(area_id), exc_info=True)
            return None
    if answered:
        return (await stations_reached(db, [area_id])).get(area_id)
    return await ask_further(db, area_id)


async def ask_further(db: Database, area_id: UUID) -> int | None:
    """Where no phone and no console of the fire service was reached, nobody can
    answer: the next stations are asked at once, in place of after three minutes,
    and then all of them (v1.12.74). Never raises. Returns how many are reached
    now, as :func:`ring_stations`."""
    reached = (await stations_reached(db, [area_id])).get(area_id)
    for reach in (NEIGHBOURS, EVERYONE):
        if reached != 0:
            return reached
        try:
            await alert_more_stations(
                db, area_id, reach, "unacknowledged", agencies=COORDINATING_AGENCIES
            )
        except Exception:
            log.error("station_alert_failed", area_id=str(area_id), reach=reach, exc_info=True)
            return reached
        reached = (await stations_reached(db, [area_id])).get(area_id)
    if reached == 0:
        log.error("no_station_reached", area_id=str(area_id))
    return reached


async def ring_unsent(
    db: Database, area_id: UUID, *, after: float, reported_by: UUID | None = None
) -> int:
    """Ring what a live fire's alarm has not rung: a step written down ``after``
    seconds ago that never went out, or all of it if none was written. Returns
    how many people were alerted."""
    if (await alerted_by(db, [area_id])).get(area_id) is None:
        return await notify_staff_new_incident(db, area_id, reported_by=reported_by)
    area = await db.fetchrow(
        f"""
        select a.designation, a.is_practice, a.alarm_level::text as alarm_level
        from public.areas a
        where a.id = $1 and {active_area_sql("a")}
        """,
        area_id,
    )
    steps = await claim_unsent(db, area_id, after) if area is not None else []
    if area is None or not steps:
        return 0
    practice = is_practice(area)
    people = await _stations(db, sorted({s.agency for s in steps}), practice)
    on_it = {r["user_id"] for r in await db.fetch(_ON_IT_SQL, area_id)}
    told = 0
    for reach, reason in sorted({(s.reach, s.reason) for s in steps}):
        cities = {s.agency: s.cities for s in steps if (s.reach, s.reason) == (reach, reason)}
        team = [
            p for p in people if p.agency in cities and _in_step(cities, p) and p.id not in on_it
        ]

        def words(language: Language, reason: str = reason) -> tuple[str, str]:
            if reason in ("new", "no_place"):
                return staff_copy.new_fire(language, area["designation"])
            level = alarm_label(area["alarm_level"])
            return staff_copy.help_needed(language, area["designation"], reason, level)

        await _alert_stations(
            db, area_id, team, words, cities=cities, practice=practice, reach=reach
        )
        told += len(team)
    log.warning("station_alarm_rung_again", area_id=str(area_id), steps=len(steps), staff=told)
    return told


async def ring_again(
    db: Database, area_id: UUID, *, skip: UUID | None = None, reason: str | None = None
) -> int | None:
    """Ring the stations of a fire once more (v1.12.74): somebody else reports it,
    it had gone quiet, and nobody has acknowledged it yet; or, with a ``reason``
    (staff_copy.help_needed), nobody is going to it any more. Then those who had
    acknowledged it hear it too. Not ``skip``, who knows. Never raises. Returns how
    many phones and consoles were reached, as :func:`ring_stations`.
    """

    def words(language: Language) -> tuple[str, str]:
        if reason is None:
            return staff_copy.new_fire(language, designation)
        return staff_copy.help_needed(language, designation, reason, "")

    try:
        alerted = (await alerted_by(db, [area_id])).get(area_id)
        area = await db.fetchrow(
            "select a.designation, a.is_practice from public.areas a where a.id = $1", area_id
        )
        if alerted is None or area is None:
            return await ring_stations(db, area_id, reported_by=skip)
        designation, practice = area["designation"], is_practice(area)
        spared = {skip}
        if reason is None:
            spared |= {r["user_id"] for r in await db.fetch(_ON_IT_SQL, area_id)}
        people = [
            p
            for p in await _stations(db, alerted.agencies, practice)
            if alerted.includes(p.agency, p.city) and p.id not in spared
        ]
        # Counted with the step that alerted each agency first.
        first: dict[int, dict[str, frozenset[str] | None]] = {}
        for agency in alerted.agencies:
            step = min((s for s in alerted.steps if s.agency == agency), key=lambda s: s.reach)
            first.setdefault(step.reach, {})[agency] = step.cities
        for reach, cities in sorted(first.items()):
            await _alert_stations(
                db,
                area_id,
                [p for p in people if p.agency in cities],
                words,
                cities=cities,
                practice=practice,
                reach=reach,
            )
        log.info("fire_rung_again", area_id=str(area_id), reason=reason, staff=len(people))
    except Exception:
        log.error("fire_not_rung_again", area_id=str(area_id), reason=reason, exc_info=True)
    return await ask_further(db, area_id)


async def notify_staff_new_incident(
    db: Database, area_id: UUID, *, reported_by: UUID | None = None
) -> int:
    """Inbox + push, with their agency's alarm, the staff of a new fire's city.

    Responders and coordinators (sub-admins) of each agency that can see it,
    active accounts only, at the stations its first alert reaches (v1.12.69);
    coordinators are then reminded until they open it. Not ``reported_by``: it
    is no news to whoever reported it (v1.12.65). Returns the number of staff
    notified.
    """
    area = await db.fetchrow(
        f"select {_ASKED_COLS} from public.areas a where a.id = $1", area_id
    )
    if area is None:
        return 0
    agencies = staff_agencies_for(list(area["asked"] or []))
    if not agencies:
        return 0
    practice = is_practice(area)
    people = await _stations(db, agencies, practice)
    try:
        reach, cities, first = await _first_step(db, area_id, agencies, people, practice)
    except Exception:
        # Everyone: better one station too many than none.
        log.error("first_alert_reach_failed", area_id=str(area_id), exc_info=True)
        await _write_everyone(db, area_id, agencies)
        reach, cities, first = EVERYONE, dict.fromkeys(agencies), people
    if not cities:
        return 0
    first = [p for p in first if p.id != reported_by]
    devices = await _alert_stations(
        db,
        area_id,
        first,
        lambda language: staff_copy.new_fire(language, area["designation"]),
        cities=cities,
        practice=practice,
        reach=reach,
    )
    log.info(
        "staff_new_incident_notified",
        area_id=str(area_id),
        staff=len(first),
        elsewhere=len(people) - len(first),
        devices=devices,
    )
    return len(first)


async def alert_agencies_asked_later(
    db: Database, area_id: UUID, *, reported_by: UUID | None = None
) -> int:
    """Alert the agencies a live fire asks for and has not alerted (v1.12.71).

    Only a fire's first report alerted anyone: medical, police or a barangay
    that a later one asked for, or its reporter with "Need more help?", had the
    fire in their list and heard nothing. To them it is a new incident, by the
    rule of any other (:func:`_first_step`); the cities around follow if it needs
    more help (app/workers/station_alerts.py). An agency is alerted once, whoever
    asks for it next, and nobody who is on the fire already. Returns how many
    people were alerted.
    """
    area = await db.fetchrow(
        f"""
        select {_ASKED_COLS},
               a.reported_at > now() - interval '{CLOCK_STOPS_S} seconds' as recent
        from public.areas a
        where a.id = $1 and {active_area_sql("a")}
        """,
        area_id,
    )
    if area is None:
        return 0
    alerted = (await alerted_by(db, [area_id])).get(area_id)
    if alerted is None:
        # Two reports made this fire at the same moment, and each took the other
        # for the first: nobody was alerted. An older fire alerted everyone.
        if not area["recent"]:
            return 0
        return await notify_staff_new_incident(db, area_id, reported_by=reported_by)
    agencies = [
        agency
        for agency in staff_agencies_for(list(area["asked"] or []))
        if not alerted.reach_of(agency)
    ]
    if not agencies:
        return 0
    practice = is_practice(area)
    people = await _stations(db, agencies, practice)
    reach, cities, first = await _first_step(db, area_id, agencies, people, practice)
    if not cities:
        return 0
    on_it = {r["user_id"] for r in await db.fetch(_ON_IT_SQL, area_id)}
    fresh = [p for p in first if p.id not in on_it]
    devices = await _alert_stations(
        db,
        area_id,
        fresh,
        lambda language: staff_copy.help_needed(language, area["designation"], "asked", ""),
        cities=cities,
        practice=practice,
        reach=reach,
    )
    await _show_alerted(db, area_id)
    log.info(
        "agencies_asked_later_alerted",
        area_id=str(area_id),
        agencies=sorted(cities),
        staff=len(fresh),
        elsewhere=len(people) - len(first),
        devices=devices,
    )
    return len(fresh)


async def alert_more_stations(
    db: Database,
    area_id: UUID,
    reach: int,
    reason: str,
    *,
    agencies: Collection[str] | None = None,
    leave_out: Collection[str] = (),
) -> int:
    """Alert the next stations to a fire that needs help (v1.12.69): the
    neighbouring cities', or all of Metro Manila's.

    To them it is a new incident, so it rings as one and says why they are
    asked, and their coordinators are reminded like the first ones. A step goes
    out once, whoever asks for it first (public.area_alerts). Nobody the fire
    alerted before, or who is on it already, hears it again. ``agencies`` keeps
    it to some of the fire's, ``leave_out`` spares some. Returns how many people
    were alerted.
    """
    alerted = (await alerted_by(db, [area_id])).get(area_id)
    if alerted is None:
        return 0  # Everyone was alerted when it was reported.
    wanted = [
        agency
        for agency in alerted.agencies
        if (agencies is None or agency in agencies)
        and agency not in leave_out
        and alerted.reach_of(agency) < reach
    ]
    area = await db.fetchrow(
        f"""
        select a.designation, a.is_practice, a.alarm_level::text as alarm_level
        from public.areas a
        where a.id = $1 and {active_area_sql("a")}
        """,
        area_id,
    )
    if not wanted or area is None:
        return 0
    practice = is_practice(area)
    people = await _stations(db, wanted, practice)
    cities = step_cities(
        reach, wanted, people, await consoles_of(db, practice), await place_of(db, area_id), alerted
    )
    ours = await record(db, area_id, reach, reason, cities)
    if not ours:
        return 0
    on_it = {r["user_id"] for r in await db.fetch(_ON_IT_SQL, area_id)}
    fresh = [
        p
        for p in people
        if p.agency in ours
        and p.id not in on_it
        and not alerted.includes(p.agency, p.city)
        and _in_step(cities, p)
    ]
    level = alarm_label(area["alarm_level"])
    devices = await _alert_stations(
        db,
        area_id,
        fresh,
        lambda language: staff_copy.help_needed(language, area["designation"], reason, level),
        cities={agency: names for agency, names in cities.items() if agency in ours},
        practice=practice,
        reach=reach,
    )
    if any(cities[agency] is None or cities[agency] for agency in ours):
        await _show_alerted(db, area_id)
    log.info(
        "more_stations_alerted",
        area_id=str(area_id),
        reach=reach,
        reason=reason,
        agencies=sorted(ours),
        staff=len(fresh),
        devices=devices,
    )
    return len(fresh)


async def _show_alerted(db: Database, area_id: UUID) -> None:
    """Every open screen reads the fire again: the consoles of the stations just
    alerted ring from it."""
    # Imported here: the incident routes import this module.
    from app.api.routes.incidents import finish_incident_change

    try:
        await finish_incident_change(db, area_id, "stations_alerted")
    except Exception:
        log.error("stations_alerted_broadcast_failed", area_id=str(area_id), exc_info=True)


async def notify_help_requested(db: Database, area_id: UUID) -> int:
    """Inbox + push the team going to a fire that a resident near it said
    "I need help" (the alert's roll call, v1.12.55; answered "Coordinator and
    units on scene").

    The team going is everyone with an active dispatch to the fire and the
    fire agencies' coordinators of their organizations: they see who asked,
    where and their number on the incident. Before anybody is going, the fire
    agencies' coordinators who can see the fire hear that someone asked, and
    see who once their team taps I am going. It vibrates: it is not a new
    incident, whose recording it played (v1.12.65). Best-effort; returns the
    number of staff told.
    """
    area = await db.fetchrow(
        """
        select a.designation, a.is_practice,
               array(select distinct unnest(r.selected_agencies)::text
                     from public.area_reports ar
                     join public.reports r on r.id = ar.report_id
                     where ar.area_id = a.id) as asked
        from public.areas a
        where a.id = $1
        """,
        area_id,
    )
    if area is None:
        return 0
    staff_rows = await db.fetch(
        f"""
        select u.id
        from public.users u
        where u.is_active
          and {not_frozen_sql()}
          and {recipients_sql(is_practice(area), "u")}
          and (exists (select 1 from public.dispatch_logs d
                        where d.area_id = $1 and d.status = 'active'
                          and d.responder_id = u.id)
               or (u.role = 'sub_admin'
                   and u.agency_type = any($2::public.agency_type[])
                   and u.primary_org_id is not null
                   and exists (select 1 from public.dispatch_logs d
                                where d.area_id = $1 and d.status = 'active'
                                  and d.organization_id = u.primary_org_id)))
        """,
        area_id,
        list(COORDINATING_AGENCIES),
    )
    going = bool(staff_rows)
    if not going:
        fire_agencies = [
            agency
            for agency in staff_agencies_for(list(area["asked"] or []))
            if agency in COORDINATING_AGENCIES
        ]
        if not fire_agencies:
            return 0
        staff_rows = await db.fetch(
            f"""
            select u.id
            from public.users u
            where u.role = 'sub_admin'
              and u.is_active
              and {not_frozen_sql()}
              and u.agency_type = any($1::public.agency_type[])
              and {recipients_sql(is_practice(area), "u")}
            """,
            fire_agencies,
        )
        # Of the stations the fire alerted (v1.12.69).
        hears = await who_hears(db, area_id, [r["id"] for r in staff_rows])
        staff_rows = [r for r in staff_rows if r["id"] in hears]
    staff_ids = [r["id"] for r in staff_rows]
    if not staff_ids:
        return 0

    data = {"area_id": str(area_id), "event": "help_requested"}
    languages = await languages_of(db, staff_ids)
    for language, ids in by_language(languages).items():
        title, body = staff_copy.help_requested(language, area["designation"], going=going)
        await record_inbox(db, ids, "help_requested", title, body, data)

    token_rows = await db.fetch(
        "select user_id, fcm_token, app_version from public.device_tokens "
        "where user_id = any($1::uuid[]) and is_active",
        staff_ids,
    )
    push = PushService()
    for language, tokens in _tokens_by_language(token_rows, languages).items():
        title, body = staff_copy.help_requested(language, area["designation"], going=going)
        result = await push.send_to_tokens(
            tokens=tokens,
            title=title,
            body=body,
            data={"type": "help_requested", **data},
            silent=True,
            versions=token_versions(token_rows),
        )
        await retire_tokens(db, result.invalid_tokens)
    log.info(
        "help_request_notified",
        area_id=str(area_id),
        going=going,
        staff=len(staff_ids),
        devices=len(token_rows),
    )
    return len(staff_ids)


# Broadcast event_type -> (title, body) for the citizen who filed the report, in
# English; citizen_copy.REPORTER_MESSAGES has both languages.
_REPORTER_MESSAGES: dict[str, tuple[str, str]] = {
    event: texts["en"] for event, texts in REPORTER_MESSAGES.items()
}


async def notify_incident_reporters(
    db: Database,
    area_id: UUID,
    event_type: str,
    *,
    skip: UUID | None = None,
    only: Collection[UUID] | None = None,
) -> int:
    """Push a stage of their report to the citizens who reported ``area_id``.

    No-op for what is not a stage: another unit on its way is not (v1.12.65),
    the tracker shows it. Each stage has its own recording (STAGE_SOUNDS).
    Deactivates dead tokens. Returns the number of device tokens targeted.
    ``skip`` is a reporter who made the change themself (a coordinator who
    reported the fire they answer, v1.12.44): nobody is told what they just did.
    ``only`` are those whose report joined it a moment ago, with a merge.
    """
    texts = REPORTER_MESSAGES.get(event_type)
    if texts is None:
        return 0

    # Say which team: "...verified by Hercules Fire Brigade." Never the person.
    team: str | None = None
    if event_type == "incident_verified":
        verifier = await fetch_verifier(db, area_id)
        if verifier is not None:
            team = verifier.public_label

    def message(language: Language) -> tuple[str, str]:
        title, body = texts[language]
        return title, (verified_by(language, team) if team else body)

    data = {"area_id": str(area_id), "event": event_type}
    among = None if only is None else list(only)

    # In-app inbox for every reporter (even those without a device token), in
    # the language each reads the app in.
    reporter_rows = await db.fetch(
        """
        select distinct r.reporter_id as user_id, u.language
        from public.area_reports ar
        join public.reports r on r.id = ar.report_id
        left join public.users u on u.id = r.reporter_id
        where ar.area_id = $1 and r.reporter_id is not null
          and r.reporter_id is distinct from $2
          and ($3::uuid[] is null or r.reporter_id = any($3))
        """,
        area_id,
        skip,
        among,
    )
    reporters = {r["user_id"]: language_of(r.get("language")) for r in reporter_rows}
    for language, ids in by_language(reporters).items():
        title, body = message(language)
        await record_inbox(db, ids, "incident_update", title, body, data)

    rows = await db.fetch(
        """
        select distinct dt.fcm_token, dt.app_version, u.language
        from public.area_reports ar
        join public.reports r on r.id = ar.report_id
        join public.device_tokens dt on dt.user_id = r.reporter_id
        left join public.users u on u.id = r.reporter_id
        where ar.area_id = $1 and r.reporter_id is not null and dt.is_active
          and r.reporter_id is distinct from $2
          and ($3::uuid[] is null or r.reporter_id = any($3))
        """,
        area_id,
        skip,
        among,
    )
    tokens = [r["fcm_token"] for r in rows]
    if not tokens:
        return 0
    by_tongue: dict[Language, list[str]] = {}
    for r in rows:
        by_tongue.setdefault(language_of(r.get("language")), []).append(r["fcm_token"])

    push = PushService()
    for language, group in by_tongue.items():
        title, body = message(language)
        result = await push.send_to_tokens(
            tokens=group,
            title=title,
            body=body,
            data={"type": "incident_update", **data},
            sound=STAGE_SOUNDS[event_type],
            # One per incident in the shade: the latest news replaces the last.
            tag=f"report-{area_id}",
            versions=token_versions(rows),
        )
        await retire_tokens(db, result.invalid_tokens)
    log.info(
        "incident_reporters_notified",
        area_id=str(area_id),
        lifecycle_event=event_type,
        devices=len(tokens),
    )
    return len(tokens)


def _tokens_by_language(
    token_rows: list[Any], languages: dict[UUID, Language]
) -> dict[Language, list[str]]:
    """Device tokens (rows of user_id, fcm_token) grouped by their owner's language."""
    groups: dict[Language, list[str]] = {}
    for t in token_rows:
        language = languages.get(t["user_id"], DEFAULT_LANGUAGE)
        groups.setdefault(language, []).append(t["fcm_token"])
    return groups


async def notify_bfp_alarm_request(
    db: Database,
    area_id: UUID,
    requested_by: UUID,
    requested_alarm_level: str,
    *,
    request_id: UUID | None = None,
    organization: str | None = None,
) -> int:
    """Inbox + push the BFP sub-admins when an alarm escalation is requested.

    Those of the stations the fire alerted; if BFP has none there, of the
    nearest that has one (v1.12.69). Any BFP coordinator may answer it.
    Best-effort. Returns the number of BFP sub-admins notified. The push names
    the request, so a tap opens it; its tag is the Area's, so a newer request
    for the same Area replaces the older one in the shade rather than stacking.
    """
    designation = await db.fetchval(
        "select designation from public.areas where id = $1", area_id
    )
    requester = await db.fetchval(
        "select full_name from public.users where id = $1", requested_by
    )
    level_label = alarm_label(requested_alarm_level)
    # A BFP Coordinator who asked is not alerted by their own request.
    bfp_rows = await db.fetch(
        "select u.id from public.users u "
        "where u.role = 'sub_admin' and u.agency_type = 'bfp' and u.id <> $1 "
        f"and u.is_active and {not_frozen_sql()} and {same_kind_as_user_sql(1)}",
        requested_by,
    )
    hears = await who_hears(db, area_id, [r["id"] for r in bfp_rows])
    bfp_ids = [r["id"] for r in bfp_rows if r["id"] in hears]
    if not bfp_ids:
        return 0

    data = {"type": "alarm_request", "area_id": str(area_id)}
    if request_id is not None:
        data["request_id"] = str(request_id)
    languages = await languages_of(db, bfp_ids)
    for language, ids in by_language(languages).items():
        title, body = staff_copy.alarm_requested(
            language, requester, organization, level_label, designation
        )
        await record_inbox(db, ids, "alarm_request", title, body, dict(data))
    token_rows = await db.fetch(
        "select user_id, fcm_token, app_version from public.device_tokens "
        "where user_id = any($1::uuid[]) and is_active",
        bfp_ids,
    )
    push = PushService()
    for language, tokens in _tokens_by_language(token_rows, languages).items():
        title, body = staff_copy.alarm_requested(
            language, requester, organization, level_label, designation
        )
        result = await push.send_to_tokens(
            tokens=tokens,
            title=title,
            body=body,
            data=data,
            # A fire getting bigger: "Fire escalation request" (v1.12.62).
            sound=staff_voice("alarm_request", language),
            tag=f"alarm-{area_id}",
            versions=token_versions(token_rows),
        )
        await retire_tokens(db, result.invalid_tokens)
    log.info("bfp_alarm_request_notified", area_id=str(area_id), bfp=len(bfp_ids))
    return len(bfp_ids)


async def notify_alarm_request_answered(db: Database, request: AlarmRequestResponse) -> int:
    """Tell whoever asked for the alarm what BFP decided (inbox + push).

    Raised: "Fire escalated", as everyone else on that fire hears it
    (v1.12.62). Declined: it vibrates; it rang as a new fire until v1.12.65.
    The push names the Area, so a tap opens its LIVE screen, and its tag is
    the request's, so a repeat never stacks. Best-effort; returns the devices
    sent to.
    """
    if request.status not in ("approved", "rejected"):
        return 0
    language = (await languages_of(db, [request.requested_by])).get(
        request.requested_by, DEFAULT_LANGUAGE
    )
    title, body = staff_copy.alarm_answered(
        language,
        request.status == "approved",
        alarm_label(request.requested_alarm_level),
        request.area_designation,
        request.review_notes if request.status == "rejected" else None,
    )
    data = {
        "type": "alarm_request_answered",
        "area_id": str(request.area_id),
        "request_id": str(request.id),
        "status": request.status,
    }
    await record_inbox(db, [request.requested_by], "alarm_request_answered", title, body, data)
    token_rows = await db.fetch(
        "select fcm_token, app_version from public.device_tokens "
        "where user_id = $1 and is_active",
        request.requested_by,
    )
    tokens = [t["fcm_token"] for t in token_rows]
    if not tokens:
        return 0
    result = await PushService().send_to_tokens(
        tokens=tokens,
        title=title,
        body=body,
        data=data,
        sound=staff_voice("alarm_raised", language) if request.status == "approved" else None,
        silent=request.status != "approved",
        tag=f"alarm-answer-{request.id}",
        versions=token_versions(token_rows),
    )
    await retire_tokens(db, result.invalid_tokens)
    log.info(
        "alarm_request_answer_notified",
        request_id=str(request.id),
        status=request.status,
        devices=len(tokens),
    )
    return len(tokens)


async def _admins_of(db: Database, organization_id: UUID, practice: bool) -> list[UUID]:
    """An organisation's Admins who can act, of the fire's kind (practice or real)."""
    rows = await db.fetch(
        f"""
        select u.id from public.users u
         where u.role = 'admin' and u.primary_org_id = $1 and u.is_active
           and {not_frozen_sql()} and {recipients_sql(practice, "u")}
        """,
        organization_id,
    )
    return [r["id"] for r in rows]


async def _tell(
    db: Database,
    user_ids: list[UUID],
    type_: str,
    words: Callable[[Language], tuple[str, str]],
    data: dict[str, str],
    *,
    tag: str,
) -> int:
    """Inbox and push to accounts, each in its own language: a request for water,
    equipment or backup, which has no recording of its own, so it vibrates. A
    later alert with the same ``tag`` replaces the one before it. Returns the
    devices sent to."""
    if not user_ids:
        return 0
    languages = await languages_of(db, user_ids)
    for language, ids in by_language(languages).items():
        title, body = words(language)
        await record_inbox(db, ids, type_, title, body, dict(data))
    token_rows = await db.fetch(
        "select fcm_token, app_version, user_id from public.device_tokens "
        "where user_id = any($1::uuid[]) and is_active",
        user_ids,
    )
    push = PushService()
    for language, tokens in _tokens_by_language(token_rows, languages).items():
        title, body = words(language)
        result = await push.send_to_tokens(
            tokens=tokens,
            title=title,
            body=body,
            data=data,
            silent=True,
            tag=tag,
            versions=token_versions(token_rows),
        )
        await retire_tokens(db, result.invalid_tokens)
    return len(token_rows)


def _request_data(item: dict[str, Any], type_: str) -> dict[str, str]:
    """What a tap on the alert opens: the request, on its fire."""
    return {
        "type": type_,
        "area_id": str(item["area_id"]),
        "request_id": str(item["id"]),
        "kind": str(item["kind"]),
        "status": str(item["status"]),
    }


async def notify_field_request(db: Database, item: dict[str, Any]) -> int:
    """Tell the Admins who are asked for water, equipment or backup: the unit's
    own (v1.12.56), or another organisation's (v1.12.57). Best-effort; returns
    the Admins told.

    The alert names the request and the fire, so a tap opens the console's
    Requests; its tag is the request's, so a repeat never stacks.
    """
    asked = item.get("to_organization_id")
    admin_ids = await _admins_of(
        db, asked or item["organization_id"], bool(item.get("is_practice"))
    )
    await _tell(
        db,
        admin_ids,
        "field_request",
        lambda language: staff_copy.field_request_sent(
            language,
            kind=item["kind"],
            requester=item.get("organization_name" if asked else "requested_by_name"),
            designation=item.get("area_designation"),
            amount=item.get("amount"),
            equipment=item.get("equipment"),
            backup_agency=item.get("backup_agency"),
            urgency=item.get("urgency") or "medium",
        ),
        _request_data(item, "field_request"),
        tag=f"field-request-{item['id']}",
    )
    log.info(
        "field_request_notified",
        request_id=str(item["id"]),
        kind=item["kind"],
        admins=len(admin_ids),
    )
    return len(admin_ids)


async def notify_field_request_passed_on(
    db: Database, item: dict[str, Any], organizations: list[str]
) -> int:
    """Tell whoever asked on scene which organisations their Admin asked
    (v1.12.57). Best-effort; returns the devices sent to."""
    requester = item.get("requested_by")
    if requester is None or not organizations:
        return 0
    return await _tell(
        db,
        [requester],
        "field_request_answered",
        lambda language: staff_copy.field_request_passed_on(
            language,
            kind=item["kind"],
            organizations=organizations,
            designation=item.get("area_designation"),
        ),
        _request_data(item, "field_request_answered"),
        tag=f"field-request-{item['id']}",
    )


async def notify_field_request_answered(db: Database, item: dict[str, Any]) -> int:
    """Tell whoever is waiting what was answered. Best-effort; returns the
    devices sent to.

    On scene (v1.12.56): the asker hears seen, done or declined. Between
    organisations (v1.12.57): the Admins who asked hear every answer, and the
    unit the request came from hears that help is coming or is not; when it is
    taken back, the Admins who were asked hear that.
    """
    status = item.get("status")
    if item.get("to_organization_id") is None:
        requester = item.get("requested_by")
        if requester is None or status not in ("acknowledged", "done", "declined"):
            return 0
        return await _tell(
            db,
            [requester],
            "field_request_answered",
            lambda language: staff_copy.field_request_answered(
                language,
                kind=item["kind"],
                status=str(status),
                designation=item.get("area_designation"),
                note=item.get("answer_note"),
            ),
            _request_data(item, "field_request_answered"),
            tag=f"field-request-{item['id']}",
        )
    practice = bool(item.get("is_practice"))
    if status == "cancelled":
        return await _tell(
            db,
            await _admins_of(db, item["to_organization_id"], practice),
            "field_request",
            lambda language: staff_copy.organization_request_taken_back(
                language,
                kind=item["kind"],
                organization=item.get("organization_name"),
                designation=item.get("area_designation"),
            ),
            _request_data(item, "field_request"),
            tag=f"field-request-{item['id']}",
        )
    waiting = await _admins_of(db, item["organization_id"], practice)
    if status in ("accepted", "declined") and item.get("passes_on") is not None:
        asker = await db.fetchval(
            "select requested_by from public.field_requests where id = $1", item["passes_on"]
        )
        if asker is not None and asker not in waiting:
            waiting.append(asker)
    return await _tell(
        db,
        waiting,
        "field_request_answered",
        lambda language: staff_copy.organization_request_answered(
            language,
            kind=item["kind"],
            status=str(status),
            organization=item.get("to_organization_name"),
            designation=item.get("area_designation"),
            note=item.get("answer_note"),
        ),
        _request_data(item, "field_request_answered"),
        tag=f"field-request-{item['id']}",
    )
