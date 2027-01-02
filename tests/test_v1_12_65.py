"""v1.12.65: each recording only for what it was made for, and every one heard.

27 Dec 2026: "the sound isn't responsive to every cycle (especially in
notification and in the app itself). and make the notification strictly on the
lifecycle only (please hear the voices to match their sound specifically on that
function only)". What was wrong:

- a second truck on its way played "Nearby incident" to whoever had reported the
  fire, and staff near a new fire heard it on top of their own alarm;
- a call for help, a request for water and a "no" from BFP rang as a new fire;
- Acknowledged, On route and On scene seconds apart cut each other off;
- whoever heard "Nearby incident" never heard that the fire was out.

Every alert the server sends is sent here, through the real PushService, and
what the phone would play is read from the message FCM gets.
"""

from __future__ import annotations

import ast
import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest

from app.api.routes import incidents
from app.integrations import fcm
from app.integrations.fcm import (
    SILENT_CHANNEL,
    STAGE_SOUNDS,
    PushService,
    SoundCategory,
    recordings_for,
)
from app.services import (
    alarm_notify,
    fire_broadcast,
    fire_code_notify,
    incident_notify,
    national_id,
    report_strikes,
)
from app.services.citizen_copy import REPORTER_MESSAGES, Language, nearby_fire_out
from app.services.incident import active_area_sql
from app.workers import coordinator_pings, neighborhood

ROOT = Path(__file__).resolve().parents[1]
AREA, PERSON, OTHER = uuid4(), uuid4(), uuid4()


# --------------------------------------------------------------------------- #
# What FCM is asked to send
# --------------------------------------------------------------------------- #
@pytest.fixture
def messages(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    sent: list[Any] = []

    def multicast(message: Any, app: Any = None) -> Any:
        sent.append(message)
        ok = SimpleNamespace(success=True, exception=None)
        return SimpleNamespace(
            success_count=len(message.tokens),
            failure_count=0,
            responses=[ok] * len(message.tokens),
        )

    monkeypatch.setattr(fcm, "_fcm_app", object())
    monkeypatch.setattr(fcm.messaging, "send_each_for_multicast", multicast)
    return sent


class _Db:
    """Every question is answered with one person, who has one phone."""

    def __init__(self, language: str = "en", agency: str = "fire_volunteer") -> None:
        self.person = {
            "id": PERSON, "user_id": PERSON, "responder_id": PERSON, "language": language,
            "role": "sub_admin", "agency_type": agency,
            "fcm_token": "tok", "app_version": "2.0.12 (107) play",
        }

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        if "insert into public.area_alerts" in query:
            return [{"agency": row["agency"]} for row in json.loads(args[3])]
        if "public.barangays" in query:
            return []  # nowhere: everybody is alerted at once
        if "d.id > $4" in query and args[3] == PERSON:
            return []  # the next phones after the only one
        return [dict(self.person)]

    async def fetchval(self, query: str, *args: Any) -> Any:
        if "selected_agencies" in query:
            return ["fire_volunteer"]
        if "select count(*)" in query:
            return 1
        if "select is_practice" in query:
            return False
        return "Near F. Victor Street"

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
        return {
            "designation": "Near F. Victor Street", "asked": [self.person["agency_type"]],
            "is_practice": False, "centroid_lat": 14.54, "centroid_lng": 121.0,
            "created_at": datetime(2026, 12, 27, tzinfo=UTC),
            "full_name": "Ana Cruz", "org": "BFP Pasay",
            "language": self.person["language"], "phone": None, "phone_verified": False,
        }

    async def execute(self, query: str, *args: Any) -> str:
        return "OK"


@pytest.fixture(autouse=True)
def _only_the_push(monkeypatch: pytest.MonkeyPatch) -> None:
    async def nothing(*_: Any, **__: Any) -> None:
        return None

    async def none_of_them(*_: Any, **__: Any) -> list[Any]:
        return []

    for module in (
        alarm_notify, fire_code_notify, incident_notify,
        national_id, neighborhood, report_strikes,
    ):
        monkeypatch.setattr(module, "record_inbox", nothing)
    monkeypatch.setattr(incident_notify, "start_pings", nothing)
    monkeypatch.setattr(incident_notify, "fetch_verifier", nothing)
    monkeypatch.setattr(report_strikes, "strikes_of", none_of_them)
    monkeypatch.setattr(neighborhood.report_strikes, "held_for_verification", nothing)


# --------------------------------------------------------------------------- #
# Every alert, and the recording it plays
# --------------------------------------------------------------------------- #
Send = Callable[[Any], Awaitable[Any]]


def _reminder(sound: bool) -> Send:
    row = {
        "area_id": AREA, "user_id": PERSON, "designation": "Near F. Victor Street",
        "agency_type": "fire_volunteer", "language": "en",
    }
    return lambda db: coordinator_pings._send_reminder(
        db, PushService(), {**row, "agency_type": db.person["agency_type"]}, sound=sound
    )


def _stage(event: str) -> Send:
    return lambda db: incident_notify.notify_incident_reporters(db, AREA, event)


def _answer(status: str) -> Send:
    request = SimpleNamespace(
        id=uuid4(), status=status, area_id=AREA, area_designation="Near F. Victor Street",
        requested_alarm_level="second_alarm", requested_by=PERSON, review_notes=None,
    )
    return lambda db: incident_notify.notify_alarm_request_answered(db, request)  # type: ignore[arg-type]


def _code(number: str) -> Send:
    return lambda db: fire_code_notify.notify_fire_code(db, AREA, number, "A code", OTHER)


def _field(status: str, to: UUID | None = None) -> Send:
    item = {
        "id": uuid4(), "area_id": AREA, "kind": "water", "status": status,
        "organization_id": uuid4(), "to_organization_id": to, "requested_by": PERSON,
        "area_designation": "Near F. Victor Street", "organization_name": "Hercules",
        "passes_on": None,
    }
    if status == "sent":
        return lambda db: incident_notify.notify_field_request(db, item)
    if status == "passed on":
        return lambda db: incident_notify.notify_field_request_passed_on(db, item, ["BFP"])
    return lambda db: incident_notify.notify_field_request_answered(db, item)


def _strike(event: Any) -> Send:
    strike = report_strikes.Strike(
        id=uuid4(), user_id=PERSON, phone_mac=None, report_id=None, area_id=AREA, step=1,
        status="active", reason="No fire there", serious=False, given_by=OTHER,
        given_at=datetime(2026, 12, 27, tzinfo=UTC),
    )
    return lambda db: report_strikes.tell(db, strike, event)


# The folder NOTIFICATION SOUNDS, function by function: the alert, and its
# recording to an English and to a Tagalog reader. None: it only vibrates.
PLAYS: list[tuple[str, Send, tuple[str | None, str | None]]] = [
    # CITIZEN NOTIFICATION
    ("nearby", lambda db: neighborhood.notify_area_neighbors(
        db, PushService(), AREA, 14.54, 121.0), ("citizen", "citizen")),
    ("nearby, now out", lambda db: neighborhood.notify_neighbors_fire_out(
        db, AREA), ("fire_out", "fire_out")),
    ("a far fire", lambda db: fire_broadcast.notify_residents_of_verified_fire(
        db, AREA, PushService()), ("far_en", "far_tl")),
    ("acknowledged", _stage("incident_verified"), ("verified", "verified")),
    ("on route", _stage("incident_en_route"), ("on_route", "on_route")),
    ("on scene", _stage("incident_arrived"), ("on_scene", "on_scene")),
    ("fire out", _stage("incident_resolved"), ("fire_out", "fire_out")),
    ("rejected", _stage("incident_rejected"), ("rejected", "rejected")),
    ("no fire found", _stage("incident_declined"), ("rejected", "rejected")),
    ("ID verified", lambda db: national_id.notify_review_decided(
        db, PERSON, approved=True), ("id_verified", "id_verified")),
    ("ID not verified", lambda db: national_id.notify_review_decided(
        db, PERSON, approved=False), ("id_rejected", "id_rejected")),
    # ADMIN | COORDINATOR | RESPONDER
    ("a new fire", lambda db: incident_notify.notify_staff_new_incident(
        db, AREA), ("fire", "fire")),
    ("a reminder", _reminder(True), ("fire", "fire")),
    ("a quiet reminder", _reminder(False), (None, None)),
    # ESCALATION NOTIFICATION
    ("a request to BFP", lambda db: incident_notify.notify_bfp_alarm_request(
        db, AREA, OTHER, "second_alarm"), ("alarm_request_en", "alarm_request_tl")),
    ("BFP says yes", _answer("approved"), ("alarm_raised_en", "alarm_raised_tl")),
    ("BFP says no", _answer("rejected"), (None, None)),
    ("a raised alarm, to staff", lambda db: alarm_notify._send(
        db, PushService(), [PERSON], lambda _: ("t", "b"),
        {"type": "alarm_raised", "area_id": str(AREA)}, loud=True, tag="alarm"),
        ("alarm_raised_en", "alarm_raised_tl")),
    ("a raised alarm, to citizens", lambda db: alarm_notify._send(
        db, PushService(), [PERSON], lambda _: ("t", "b"),
        {"type": "alarm_raised", "area_id": str(AREA)}, loud=False, tag="alarm"), (None, None)),
    ("under control withdrawn", lambda db: alarm_notify.notify_under_control_withdrawn(
        db, AREA, OTHER), (None, None)),
    *[(f"FC-{n}", _code(f"FC-{n}"), ("fire_code_en", "fire_code_tl")) for n in (6, 7, 8)],
    *[(f"FC-{n}", _code(f"FC-{n}"), (None, None)) for n in (1, 2, 3, 4, 5)],
    # No recording was made for these
    ("I need help", lambda db: incident_notify.notify_help_requested(db, AREA), (None, None)),
    ("a request for water", _field("sent"), (None, None)),
    ("a request passed on", _field("passed on"), (None, None)),
    ("a request seen", _field("acknowledged"), (None, None)),
    ("a request accepted", _field("accepted", uuid4()), (None, None)),
    ("a request taken back", _field("cancelled", uuid4()), (None, None)),
    ("a prank strike", _strike("given"), (None, None)),
]


@pytest.mark.parametrize(("name", "send", "plays"), PLAYS, ids=[p[0] for p in PLAYS])
@pytest.mark.parametrize("language", ["en", "tl"])
async def test_an_alert_plays_the_recording_of_its_function(
    messages: list[Any], name: str, send: Send, plays: tuple[str | None, str | None], language: str
) -> None:
    await send(_Db(language))
    assert len(messages) == 1, "one alert, so one sound"
    [message] = messages
    expected = plays[0] if language == "en" else plays[1]
    note = message.android.notification
    assert message.data.get("sound_category") == expected
    if expected is None:
        assert message.data["silent"] == "true"
        assert note.channel_id == SILENT_CHANNEL
        assert note.sound is None
    else:
        assert "silent" not in message.data
        assert note.sound == f"sound_{expected}"
    assert note.default_sound is False, "never the phone's own tone"


@pytest.mark.parametrize(
    ("agency", "sound"),
    [
        ("fire_volunteer", "fire"), ("bfp", "fire"), ("medical", "medical"),
        ("police", "police"), ("barangay", "barangay"),
    ],
)
@pytest.mark.parametrize("again", [False, True])
async def test_a_new_incident_sounds_as_ones_own_agency(
    messages: list[Any], agency: str, sound: str, again: bool
) -> None:
    """FIRE, MEDICAL, POLICE and BARANGAY_NEW INCIDENT, and the reminders."""
    db: Any = _Db(agency=agency)
    if again:
        await _reminder(True)(db)
    else:
        await incident_notify.notify_staff_new_incident(db, AREA)
    assert [m.data["sound_category"] for m in messages] == [sound]


def test_every_recording_has_its_function_and_its_length() -> None:
    kinds = {t: {"type": t} for t in fcm._RECORDINGS}
    kinds["alarm_request_answered"] = {"type": "alarm_request_answered", "status": "approved"}
    used = set().union(*(recordings_for(data) for data in kinds.values())) | set(
        STAGE_SOUNDS.values()
    )
    assert used == set(get_args(SoundCategory)) == set(fcm._SECONDS)


def test_a_stage_plays_no_other_stages_recording() -> None:
    for event, sound in STAGE_SOUNDS.items():
        assert recordings_for({"type": "incident_update", "event": event}) == {sound}
    assert recordings_for({"type": "incident_update", "event": "responder_dispatched"}) == set()
    assert recordings_for({"type": "incident_update"}) == set()


async def test_a_recording_that_is_not_the_alerts_own_is_never_played(
    messages: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last gate: whatever a sender asks for, a request for water cannot
    ring as a new fire."""
    logged: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        fcm, "log", SimpleNamespace(error=lambda event, **about: logged.append((event, about)))
    )
    result = await PushService().send_to_tokens(
        tokens=["tok"], title="Water needed", body="b",
        data={"type": "field_request"}, sound="fire", versions={"tok": "2.0.12"},
    )
    assert result.success_count == 1, "it is still told"
    [message] = messages
    assert message.data == {"type": "field_request", "silent": "true"}
    assert message.android.notification.channel_id == SILENT_CHANNEL
    assert logged == [
        ("push_recording_not_its_own", {"type": "field_request", "sound": "fire"})
    ]


# --------------------------------------------------------------------------- #
# The words say what the voice says
# --------------------------------------------------------------------------- #
def test_the_title_of_a_stage_says_what_its_recording_says() -> None:
    assert set(REPORTER_MESSAGES) == set(STAGE_SOUNDS)
    english = {event: texts["en"][0] for event, texts in REPORTER_MESSAGES.items()}
    assert english["incident_verified"] == "Report acknowledged"
    assert english["incident_resolved"] == "Fire out"
    assert english["incident_rejected"] == "Report rejected"


# --------------------------------------------------------------------------- #
# "Nearby incident" has an end
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("language", "name", "title", "body"),
    [
        ("en", "Near F. Victor Street", "Fire out", "The fire near F. Victor Street is out."),
        ("tl", "Near F. Victor Street", "Patay na ang sunog",
         "Naapula na ang sunog malapit sa F. Victor Street."),
        ("en", None, "Fire out", "The fire near you is out."),
        ("tl", None, "Patay na ang sunog", "Naapula na ang sunog na malapit sa iyo."),
    ],
)
def test_the_people_nearby_read_which_fire_is_out(
    language: Language, name: str | None, title: str, body: str
) -> None:
    assert nearby_fire_out(language, name) == (title, body)


async def test_fire_out_takes_the_place_of_the_nearby_alert(
    messages: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    kept: list[tuple[Any, ...]] = []

    async def record(db: Any, ids: Any, type_: str, *text: Any) -> None:
        kept.append((ids, type_, *text))

    monkeypatch.setattr(neighborhood, "record_inbox", record)
    db: Any = _Db()
    assert await neighborhood.notify_area_neighbors(db, PushService(), AREA, 14.54, 121.0) == 1
    fcm.forget_turns()  # "Nearby incident" has been heard
    assert await neighborhood.notify_neighbors_fire_out(db, AREA) == 1
    alert, out = messages
    assert out.android.notification.tag == alert.android.notification.tag
    assert out.data["type"] == "nearby_fire_out"
    assert [k[:3] for k in kept] == [
        ([PERSON], "fire_alert", "Fire alert"), ([PERSON], "nearby_fire_out", "Fire out"),
    ]
    assert kept[1][4] == {"area_id": str(AREA)}


async def test_who_hears_that_a_fire_nearby_is_out(messages: list[Any]) -> None:
    """Whoever was alerted, also to a fire merged into this one. Not who said
    "no more of this", and not who reported it: they hear their report's end."""

    class Nobody(_Db):
        asked = ""

        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            self.asked = " ".join(query.split())
            assert args == (AREA,)
            return []

    db: Any = Nobody()
    assert await neighborhood.notify_neighbors_fire_out(db, AREA) == 0
    assert messages == []
    for part in (
        "a.merged_into_area_id = f.id",
        "nn.alerts_sent > 0",
        "not in ('ignore', 'not_in_area')",
        "u.role::text = 'general_user'",
        "u.id not in ( select r.reporter_id",
    ):
        assert part in db.asked


async def test_no_nearby_alert_after_the_fire_is_out() -> None:
    """The minute's round may be under way as a coordinator marks it out."""

    class Asked(_Db):
        query = ""

        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            self.query = " ".join(query.split())
            return []

    db: Any = Asked()
    assert await neighborhood.notify_area_neighbors(db, PushService(), AREA, 14.54, 121.0) == 0
    assert f"from public.areas f where f.id = $1 and {active_area_sql('f')}" in db.query


async def test_news_of_a_fire_nearby_reaches_more_than_500_phones(messages: list[Any]) -> None:
    """FCM takes 500 at once; more at once, and nobody was alerted. Ten at a time
    since v1.12.74, whoever sends (tests/test_push_sending.py)."""

    class Crowd(_Db):
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            if "device_tokens" in query and "fcm_token" in query:
                return [{"fcm_token": f"t{n}", "app_version": "2.0.12"} for n in range(501)]
            return await super().fetch(query, *args)

    db: Any = Crowd()
    await neighborhood.notify_neighbors_fire_out(db, AREA)
    assert {len(m.tokens) for m in messages} == {10, 1}
    assert len({t for m in messages for t in m.tokens}) == 501


@pytest.mark.parametrize("event", [*STAGE_SOUNDS, "responder_dispatched"])
async def test_who_hears_of_a_stage_besides_the_reporter(
    monkeypatch: pytest.MonkeyPatch, event: str
) -> None:
    async def nothing(*_: Any, **__: Any) -> None:
        return None

    for name in (
        "build_incident_detail", "broadcast_incident_event", "publish_tracking",
        "publish_area_change", "notify_incident_reporters",
    ):
        monkeypatch.setattr(incidents, name, nothing)
    jobs: list[str] = []

    def spawn(job: Any) -> None:
        jobs.append(job.__name__)
        job.close()

    monkeypatch.setattr(incidents.fire_broadcast, "spawn", spawn)
    db: Any = _Db()
    await incidents.finish_incident_change(db, AREA, event)
    told = {
        "incident_verified": ["notify_residents_of_verified_fire"],
        "incident_resolved": ["notify_neighbors_fire_out"],
    }
    assert jobs == told.get(event, [])


# --------------------------------------------------------------------------- #
# Nobody is told what they just did
# --------------------------------------------------------------------------- #
async def test_a_new_fire_is_no_news_to_whoever_reported_it(messages: list[Any]) -> None:
    db: Any = _Db()
    assert await incident_notify.notify_staff_new_incident(db, AREA, reported_by=OTHER) == 1
    assert await incident_notify.notify_staff_new_incident(db, AREA, reported_by=PERSON) == 0
    assert len(messages) == 1


def test_every_stage_leaves_out_whoever_made_it() -> None:
    """Each finish_incident_change that can be a stage names who made it."""
    source = (ROOT / "app" / "api" / "routes" / "incidents.py").read_text(encoding="utf-8")
    seen: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and ast.unparse(node.func) == "finish_incident_change"):
            continue
        events = {
            c.value for c in ast.walk(node) if isinstance(c, ast.Constant)
        } & STAGE_SOUNDS.keys()
        if events:
            names = {k.arg: ast.unparse(k.value) for k in node.keywords}
            assert names.get("skip_reporter") == "user.id", f"line {node.lineno}: {events}"
            seen |= events
    assert seen == set(STAGE_SOUNDS), "every stage is made in this file"


# --------------------------------------------------------------------------- #
# Each is heard to its end
# --------------------------------------------------------------------------- #
class _Clock:
    """The server's clock, set by hand, and the alerts waiting for it."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.waits: list[float] = []
        self.rung = asyncio.Event()

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        if seconds:
            self.waits.append(seconds)
            await self.rung.wait()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    hands = _Clock()
    monkeypatch.setattr(fcm, "time", hands)
    monkeypatch.setattr(asyncio, "sleep", hands.sleep)
    return hands


async def _settled() -> None:
    """The alerts whose time has come are out."""
    for task in list(fcm._waiting):
        await task


def _heard(messages: list[Any]) -> list[str | None]:
    return [m.data.get("sound_category") for m in messages]


async def test_stages_seconds_apart_are_heard_one_after_the_other(
    messages: list[Any], clock: _Clock
) -> None:
    db: Any = _Db()
    for seconds, event in ((0, "incident_verified"), (1, "incident_en_route"),
                           (2, "incident_arrived")):
        clock.now = 1000.0 + seconds
        assert await _stage(event)(db) == 1, "whoever pressed it does not wait"
        for task in list(fcm._waiting):
            await asyncio.wait({task}, timeout=0.01)
    # "Report acknowledged" is out; it plays 1.7 s, "On route" 2.0 s, and each
    # has 1.5 s on its way to the phone.
    assert _heard(messages) == ["verified"]
    assert clock.waits == [2.2, 4.7]
    clock.rung.set()
    await _settled()
    # Both waits end at once here, and two threads send.
    assert _heard(messages)[0] == "verified"
    assert set(_heard(messages)[1:]) == {"on_route", "on_scene"}


async def _alert(
    token: str, sound: SoundCategory | None, type_: str = "incident_new"
) -> fcm.PushResult:
    return await PushService().send_to_tokens(
        tokens=[token], title="t", body="b", data={"type": type_}, sound=sound,
        silent=sound is None, versions={token: "2.0.12"},
    )


async def test_an_alert_waits_for_no_other_phone_and_no_vibration(
    messages: list[Any], clock: _Clock
) -> None:
    await _alert("a", "fire")
    await _alert("b", "fire")
    await _alert("a", None, "help_requested")
    await _alert("c", None, "help_requested")
    await _alert("c", "fire")
    assert len(messages) == 5
    assert not fcm._waiting


async def test_once_the_recording_has_ended_nothing_waits(
    messages: list[Any], clock: _Clock
) -> None:
    await _alert("a", "fire")
    clock.now += 7  # 5.1 s long
    await _alert("a", "fire")
    assert _heard(messages) == ["fire", "fire"]
    assert not fcm._waiting
    assert set(fcm._free_at) == {"a"}, "it keeps no phone it no longer needs"


async def test_no_alert_waits_longer_than_fifteen_seconds(
    messages: list[Any], clock: _Clock
) -> None:
    """Many fires at once: the news is worth more than the end of a recording."""
    for _ in range(6):
        await _alert("a", "fire")
    for task in list(fcm._waiting):
        await asyncio.wait({task}, timeout=0.01)
    assert clock.waits == [6.6, 13.2, 15.0, 15.0, 15.0]
    clock.rung.set()
    await _settled()
    assert len(messages) == 6


async def test_a_push_to_many_waits_only_for_the_phones_still_playing(
    messages: list[Any], clock: _Clock
) -> None:
    await _alert("a", "fire")
    result = await PushService().send_to_tokens(
        tokens=["a", "b", "c"], title="t", body="b", data={"type": "incident_new"},
        sound="fire", versions=dict.fromkeys("abc", "2.0.12"),
    )
    assert result.success_count == 3
    assert [m.tokens for m in messages] == [["a"], ["b", "c"]]
    clock.rung.set()
    await _settled()
    assert messages[-1].tokens == ["a"]


async def test_a_server_that_stops_sends_what_was_waiting(messages: list[Any]) -> None:
    """A deploy in the middle of a fire loses no stage."""
    await _alert("a", "fire")
    await _alert("a", "fire")
    assert len(messages) == 1
    await fcm.send_waiting_alerts()
    assert _heard(messages) == ["fire", "fire"]
    assert not fcm._waiting
