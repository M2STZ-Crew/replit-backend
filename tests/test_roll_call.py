"""The safety roll call and "Fire looks out?" (v1.12.55, 16 Dec 2026).

The 100 m alert asks "Are you safe?" with three answers (Figma CIT-10B-D):
I am safe, I need help, Not in the area. "I need help" keeps where the phone
was and tells the team going to the fire, whose Coordinator and units see who
asked, where and their number (answered "Coordinator and units on scene").
Once responders are on scene, residents within 100 m can say the fire looks
out (CIT-22); the team sees how many said so in the last 10 minutes, and the
Captain still decides.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.api.routes import areas, incidents, notifications
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.schemas.auth import AuthenticatedUser
from app.schemas.notification import ROLL_CALL_ANSWERS, NotificationRespondRequest
from app.schemas.roll_call import (
    FIRE_OUT_RADIUS_M,
    FIRE_OUT_WINDOW_MINUTES,
    FireOutVoteRequest,
)
from app.services import incident_notify, staff_copy
from app.workers.neighborhood import NEIGHBORHOOD_RADIUS_M

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase/migrations/20261216090000_roll_call_and_fire_out_votes.sql"
AREA = UUID("22222222-2222-4222-8222-222222222222")
# The fire's centre, and a point 80 m north and one 150 m north of it.
FIRE = (14.5394, 121.0014)
NEAR = (14.5394 + 80 / 111_320, 121.0014)
FAR = (14.5394 + 150 / 111_320, 121.0014)


def _citizen() -> AuthenticatedUser:
    return AuthenticatedUser(id=uuid4(), role="general_user", phone_verified=True)


def _staff(role: str = "sub_admin") -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(), role=role, agency_type="fire_volunteer", primary_org_id=uuid4()
    )


class _Db:
    """A database that answers from scripted queues and records every statement."""

    def __init__(
        self,
        *,
        rows: list[Any] | None = None,
        lists: list[list[dict[str, Any]]] | None = None,
    ) -> None:
        self.rows = list(rows or [])
        self.lists = list(lists or [])
        self.queries: list[tuple[str, tuple[Any, ...]]] = []
        self.writes: list[tuple[str, tuple[Any, ...]]] = []

    async def fetchrow(self, query: str, *args: Any) -> Any:
        self.queries.append((" ".join(query.split()), args))
        return self.rows.pop(0) if self.rows else None

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        self.queries.append((" ".join(query.split()), args))
        return self.lists.pop(0) if self.lists else []

    async def fetchval(self, query: str, *args: Any) -> Any:
        self.queries.append((" ".join(query.split()), args))
        return None

    async def execute(self, query: str, *args: Any) -> str:
        self.writes.append((" ".join(query.split()), args))
        return "INSERT 0 1"


def _alert(status: str = "en_route", alerts_sent: int = 1, response: str | None = None):
    return {
        "status": status, "alerts_sent": alerts_sent, "response": response,
        "responded_at": None,
    }


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[UUID]]:
    """Record the team's push and the screens' refresh instead of sending them."""
    seen: dict[str, list[UUID]] = {"help": [], "refresh": []}

    async def help_(_db: Any, area_id: UUID) -> int:
        seen["help"].append(area_id)
        return 1

    async def refresh(area_id: UUID) -> None:
        seen["refresh"].append(area_id)

    monkeypatch.setattr(notifications, "notify_help_requested", help_)
    monkeypatch.setattr(notifications, "broadcast_roll_call", refresh)
    monkeypatch.setattr(areas, "broadcast_roll_call", refresh)
    return seen


async def _answer(db: _Db, response: str, **where: float) -> None:
    await notifications.respond_to_alert(
        NotificationRespondRequest(area_id=AREA, response=response, **where),  # type: ignore[arg-type]
        _citizen(),
        db,  # type: ignore[arg-type]
    )


# --------------------------------------------------------------------------- #
# The database
# --------------------------------------------------------------------------- #
def test_the_migration_adds_the_answers_and_two_server_only_tables() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    for answer in ("need_help", "not_in_area"):
        assert (
            f"alter type public.neighborhood_response add value if not exists '{answer}'"
            in sql
        )
    for table in ("help_requests", "fire_out_votes"):
        assert f"create table if not exists public.{table}" in sql
        # Row-level security on and no policy: only the server reads them.
        assert f"alter table public.{table} enable row level security" in sql
    assert "create policy" not in sql
    # Where someone asked for help is not kept on neighborhood_notifications,
    # which every staff account can read through the database's own API.
    assert "alter table public.neighborhood_notifications" not in sql


# --------------------------------------------------------------------------- #
# The answers
# --------------------------------------------------------------------------- #
def test_the_roll_call_has_three_answers() -> None:
    assert ROLL_CALL_ANSWERS == ("safe", "need_help", "not_in_area")
    for response in ("report", "ignore", *ROLL_CALL_ANSWERS):
        assert NotificationRespondRequest(area_id=AREA, response=response).response == response  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        NotificationRespondRequest(area_id=AREA, response="maybe")  # type: ignore[arg-type]


def test_a_location_must_be_on_the_earth() -> None:
    with pytest.raises(ValidationError):
        NotificationRespondRequest(area_id=AREA, response="need_help", lat=91, lng=121)
    with pytest.raises(ValidationError):
        NotificationRespondRequest(area_id=AREA, response="need_help", lat=14, lng=181)


@pytest.mark.parametrize(
    ("state", "choices"),
    [
        (_alert(), list(ROLL_CALL_ANSWERS)),
        (_alert(response="report"), list(ROLL_CALL_ANSWERS)),
        (_alert(response="ignore"), list(ROLL_CALL_ANSWERS)),
        (_alert(response="safe"), []),
        (_alert(response="need_help"), []),
        (_alert(response="not_in_area"), []),
        (_alert(alerts_sent=0), []),
        (_alert(status="fire_out"), []),
        (_alert(status="closed"), []),
    ],
)
async def test_the_screen_is_told_which_answers_it_may_offer(
    state: dict[str, Any], choices: list[str]
) -> None:
    got = await notifications.my_alert_answer(AREA, _citizen(), _Db(rows=[state]))  # type: ignore[arg-type]
    assert got.choices == choices
    # An app before the roll call reads only this.
    assert got.can_say_safe is bool(choices)


async def test_i_need_help_keeps_where_the_phone_is_and_tells_the_team(
    told: dict[str, list[UUID]],
) -> None:
    db = _Db(rows=[_alert()])
    await _answer(db, "need_help", lat=NEAR[0], lng=NEAR[1], accuracy_m=12)
    (answer, answer_args), (help_, help_args) = db.writes
    assert answer.startswith("insert into public.neighborhood_notifications")
    assert answer_args[2] == "need_help"
    assert help_.startswith("insert into public.help_requests")
    assert help_args == (AREA, help_args[1], NEAR[0], NEAR[1], 12)
    assert told["help"] == [AREA]
    assert told["refresh"] == [AREA]


async def test_without_a_fix_the_last_recent_location_is_used(
    told: dict[str, list[UUID]],
) -> None:
    db = _Db(rows=[_alert(), {"lat": 14.5, "lng": 121.0}])
    await _answer(db, "need_help")
    where = db.queries[-1]
    assert "u.location_updated_at > now() - make_interval" in where[0]
    help_args = db.writes[1][1]
    assert help_args[2:] == (14.5, 121.0, None)


async def test_with_no_recent_location_the_place_is_unknown(
    told: dict[str, list[UUID]],
) -> None:
    db = _Db(rows=[_alert(), None])
    await _answer(db, "need_help")
    assert db.writes[1][1][2:] == (None, None, None)
    assert told["help"] == [AREA], "the team is still told someone asked"


async def test_safe_and_not_in_the_area_tell_no_one_but_refresh_the_counts(
    told: dict[str, list[UUID]],
) -> None:
    for response in ("safe", "not_in_area"):
        db = _Db(rows=[_alert()])
        await _answer(db, response)
        assert len(db.writes) == 1, "no help request"
    assert told["help"] == []
    assert told["refresh"] == [AREA, AREA]


async def test_report_and_ignore_change_no_counts(told: dict[str, list[UUID]]) -> None:
    for response in ("report", "ignore"):
        await _answer(_Db(rows=[_alert()]), response)
    assert told == {"help": [], "refresh": []}


async def test_an_answer_stands_against_report_and_ignore(
    told: dict[str, list[UUID]],
) -> None:
    db = _Db(rows=[_alert()])
    await _answer(db, "report")
    query, args = db.writes[0]
    assert args[3] == list(ROLL_CALL_ANSWERS)
    # Kept when the old answer is a roll-call one and the new one is not.
    assert (
        "when public.neighborhood_notifications.response::text = any($4::text[]) "
        "and not excluded.response::text = any($4::text[]) "
        "then public.neighborhood_notifications.response"
    ) in query
    assert "then public.neighborhood_notifications.responded_at" in query


@pytest.mark.parametrize("response", list(ROLL_CALL_ANSWERS))
async def test_only_residents_the_alert_reached_answer_the_roll_call(
    response: str, told: dict[str, list[UUID]]
) -> None:
    db = _Db(rows=[_alert(alerts_sent=0)])
    with pytest.raises(ForbiddenError):
        await _answer(db, response)
    db = _Db(rows=[_alert(status="post_incident_report")])
    with pytest.raises(ConflictError):
        await _answer(db, response)
    assert db.writes == []
    assert told == {"help": [], "refresh": []}


async def test_a_failed_push_does_not_lose_the_call_for_help(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def down(*_: Any) -> int:
        raise RuntimeError("FCM is down")

    async def refresh(_: UUID) -> None:
        return None

    monkeypatch.setattr(notifications, "notify_help_requested", down)
    monkeypatch.setattr(notifications, "broadcast_roll_call", refresh)
    db = _Db(rows=[_alert()])
    await _answer(db, "need_help", lat=NEAR[0], lng=NEAR[1])
    assert len(db.writes) == 2


# --------------------------------------------------------------------------- #
# Who hears "I need help"
# --------------------------------------------------------------------------- #
def test_the_push_says_who_asked_and_what_to_do() -> None:
    title, body = staff_copy.help_requested("en", "Near F. Victor Street", going=True)
    assert title == "A citizen needs help"
    assert "within 100 m of the fire near F. Victor Street" in body
    assert body.endswith("Open it to see where.")
    _, before = staff_copy.help_requested("en", "Near F. Victor Street", going=False)
    assert before.endswith("Tap I am going to see where.")
    title, body = staff_copy.help_requested("tl", "Near F. Victor Street", going=True)
    assert title == "May mamamayang humihingi ng tulong"
    assert "sunog malapit sa F. Victor Street" in body
    _, before = staff_copy.help_requested("tl", None, going=False)
    # The app's own button, as its Tagalog names it.
    assert "I-tap ang Papunta na ako" in before


class _Push:
    sent: list[dict[str, Any]] = []

    async def send_to_tokens(self, **kw: Any) -> Any:
        _Push.sent.append(kw)
        return type("R", (), {"invalid_tokens": []})()


@pytest.fixture
def pushes(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    inbox: list[Any] = []
    _Push.sent = []

    async def record(
        _db: Any, ids: list[UUID], type_: str, title: str, body: str, data: Any
    ) -> int:
        inbox.append((list(ids), type_, title, body, data))
        return len(ids)

    async def english(_db: Any, ids: list[UUID]) -> dict[UUID, str]:
        return {i: "en" for i in ids}

    monkeypatch.setattr(incident_notify, "PushService", _Push)
    monkeypatch.setattr(incident_notify, "record_inbox", record)
    monkeypatch.setattr(incident_notify, "languages_of", english)
    return {"inbox": inbox, "push": _Push.sent}


_FIRE_ROW = {
    "designation": "Near F. Victor Street",
    "is_practice": False,
    "asked": ["fire_volunteer"],
}


async def test_the_team_going_hears_it(pushes: dict[str, list[Any]]) -> None:
    captain, unit = uuid4(), uuid4()
    db = _Db(
        rows=[_FIRE_ROW],
        lists=[
            [{"id": captain, "agency_type": "fire_volunteer"},
             {"id": unit, "agency_type": "fire_volunteer"}],
            [{"user_id": captain, "fcm_token": "a", "app_version": "1.12.70"},
             {"user_id": unit, "fcm_token": "b", "app_version": "1.12.70"}],
        ],
    )
    told = await incident_notify.notify_help_requested(db, AREA)  # type: ignore[arg-type]
    assert told == 2
    going = db.queries[1][0]
    assert "d.status = 'active'" in going and "d.responder_id = u.id" in going
    assert "d.organization_id = u.primary_org_id" in going
    assert "is_practice is false" in going
    [(ids, type_, _, body, data)] = pushes["inbox"]
    assert set(ids) == {captain, unit} and type_ == "help_requested"
    assert body.endswith("Open it to see where.")
    assert data == {"area_id": str(AREA), "event": "help_requested"}
    [push] = pushes["push"]
    assert sorted(push["tokens"]) == ["a", "b"]
    assert push["data"]["type"] == "help_requested"


async def test_before_anyone_goes_the_fire_coordinators_hear_it(
    pushes: dict[str, list[Any]],
) -> None:
    captain = uuid4()
    db = _Db(
        rows=[_FIRE_ROW],
        lists=[[], [{"id": captain, "agency_type": "bfp"}], []],
    )
    assert await incident_notify.notify_help_requested(db, AREA) == 1  # type: ignore[arg-type]
    coordinators, args = db.queries[2]
    assert "u.role = 'sub_admin'" in coordinators
    assert sorted(args[0]) == ["bfp", "fire_volunteer"]
    [(_, _, _, body, _)] = pushes["inbox"]
    assert body.endswith("Tap I am going to see where.")


async def test_a_fire_only_police_were_asked_about_has_no_one_to_tell(
    pushes: dict[str, list[Any]],
) -> None:
    db = _Db(rows=[{**_FIRE_ROW, "asked": ["police"]}], lists=[[]])
    assert await incident_notify.notify_help_requested(db, AREA) == 0  # type: ignore[arg-type]
    assert pushes == {"inbox": [], "push": []}


async def test_a_practice_fire_tells_practice_staff_only(
    pushes: dict[str, list[Any]],
) -> None:
    db = _Db(rows=[{**_FIRE_ROW, "is_practice": True}], lists=[[], []])
    await incident_notify.notify_help_requested(db, AREA)  # type: ignore[arg-type]
    assert "is_practice is true" in db.queries[1][0]
    assert "is_practice is true" in db.queries[2][0]


# --------------------------------------------------------------------------- #
# What the team reads
# --------------------------------------------------------------------------- #
@pytest.fixture
def visible(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    state = {"going": True}

    async def ok(*_: Any) -> str:
        return "arrived"

    async def going(*_: Any) -> bool:
        return state["going"]

    monkeypatch.setattr(incidents, "_load_status", ok)
    monkeypatch.setattr(incidents, "_assert_visible", ok)
    monkeypatch.setattr(incidents, "org_is_going", going)
    return state


def _roll_call_db() -> _Db:
    now = datetime.now(UTC)
    return _Db(
        rows=[
            {"safe": 12, "need_help": 1, "not_in_area": 4, "updated_at": now},
            {"recent": 3, "last_at": now},
        ],
        lists=[[{
            "user_id": uuid4(), "name": "Ana Cruz", "phone": "09170000000",
            "lat": NEAR[0], "lng": NEAR[1], "accuracy_m": 12.0, "raised_at": now,
        }]],
    )


async def test_the_team_going_sees_who_asked_where_and_their_number(
    visible: dict[str, bool],
) -> None:
    got = await incidents.get_roll_call(AREA, _staff("response_team"), _roll_call_db())  # type: ignore[arg-type]
    assert (got.safe, got.need_help, got.not_in_area) == (12, 1, 4)
    assert got.help_visible is True
    [person] = got.help
    assert person.name == "Ana Cruz" and person.phone == "09170000000"
    assert (person.lat, person.lng) == NEAR
    assert got.fire_out_votes == 3
    assert got.fire_out_window_minutes == FIRE_OUT_WINDOW_MINUTES == 10


async def test_anyone_else_sees_the_counts_only(visible: dict[str, bool]) -> None:
    visible["going"] = False
    db = _roll_call_db()
    got = await incidents.get_roll_call(AREA, _staff(), db)  # type: ignore[arg-type]
    assert (got.safe, got.need_help, got.not_in_area) == (12, 1, 4)
    assert got.help_visible is False and got.help == []
    assert not any("help_requests" in q for q, _ in db.queries), "not even read"


async def test_an_admin_sees_the_count_never_the_person(visible: dict[str, bool]) -> None:
    # Their own team is going, and still: "You see the count, not the person."
    db = _roll_call_db()
    got = await incidents.get_roll_call(AREA, _staff("admin"), db)  # type: ignore[arg-type]
    assert got.need_help == 1
    assert got.help_visible is False and got.help == []
    assert not any("help_requests" in q for q, _ in db.queries), "not even read"


async def test_someone_who_asked_then_said_otherwise_is_not_listed(
    visible: dict[str, bool],
) -> None:
    db = _roll_call_db()
    await incidents.get_roll_call(AREA, _staff(), db)  # type: ignore[arg-type]
    listed = next(q for q, _ in db.queries if "from public.help_requests" in q)
    assert "n.response::text = 'need_help'" in listed


# --------------------------------------------------------------------------- #
# "Fire looks out?"
# --------------------------------------------------------------------------- #
def test_the_vote_uses_the_alerts_own_radius() -> None:
    assert FIRE_OUT_RADIUS_M == NEIGHBORHOOD_RADIUS_M == 100


def _fire(status: str = "arrived", voted_at: datetime | None = None, votes: int = 2):
    return {
        "status": status, "centroid_lat": FIRE[0], "centroid_lng": FIRE[1],
        "arrived_at": datetime(2026, 12, 16, 13, 49, tzinfo=UTC),
        "voted_at": voted_at, "votes": votes,
    }


async def _vote(db: _Db, at: tuple[float, float], user: AuthenticatedUser | None = None):
    return await areas.vote_fire_out(
        AREA, FireOutVoteRequest(lat=at[0], lng=at[1], accuracy_m=10),
        user or _citizen(), db,  # type: ignore[arg-type]
    )


async def test_a_resident_within_100_m_says_it_once_responders_are_on_scene(
    told: dict[str, list[UUID]],
) -> None:
    now = datetime.now(UTC)
    db = _Db(rows=[_fire(), _fire(voted_at=now, votes=3)])
    got = await _vote(db, NEAR)
    [(query, args)] = db.writes
    assert query.startswith("insert into public.fire_out_votes")
    assert "on conflict (area_id, user_id) do nothing" in query, "one vote each"
    assert args[2:] == (NEAR[0], NEAR[1], 10)
    assert got.voted_at == now and got.votes == 3 and got.open is True
    assert told["refresh"] == [AREA]


async def test_not_before_responders_are_on_scene(told: dict[str, list[UUID]]) -> None:
    for status in ("reported", "en_route", "fire_out"):
        db = _Db(rows=[_fire(status=status)])
        with pytest.raises(ConflictError) as err:
            await _vote(db, NEAR)
        assert err.value.error_code == "not_on_scene"
        assert db.writes == []


async def test_not_from_further_than_100_m(told: dict[str, list[UUID]]) -> None:
    db = _Db(rows=[_fire()])
    with pytest.raises(ForbiddenError) as err:
        await _vote(db, FAR)
    assert err.value.error_code == "too_far"
    assert db.writes == [] and told["refresh"] == []


async def test_the_team_marks_fire_out_itself(told: dict[str, list[UUID]]) -> None:
    for role in ("response_team", "sub_admin"):
        with pytest.raises(ForbiddenError) as err:
            await _vote(_Db(rows=[_fire()]), NEAR, _staff(role))
        assert err.value.error_code == "not_a_resident"


async def test_a_fire_of_the_other_kind_is_not_found(told: dict[str, list[UUID]]) -> None:
    with pytest.raises(NotFoundError):
        await _vote(_Db(rows=[None]), NEAR)


@pytest.mark.parametrize(
    ("status", "role", "open_"),
    [
        ("arrived", "general_user", True),
        ("en_route", "general_user", False),
        ("fire_out", "general_user", False),
        ("arrived", "response_team", False),
    ],
)
async def test_the_screen_is_told_when_to_offer_it(
    status: str, role: str, open_: bool
) -> None:
    user = _citizen() if role == "general_user" else _staff(role)
    db = _Db(rows=[_fire(status=status)])
    got = await areas.my_fire_out_vote(AREA, user, db)  # type: ignore[arg-type]
    assert got.open is open_
    assert got.radius_m == 100 and got.window_minutes == 10
    assert got.arrived_at == datetime(2026, 12, 16, 13, 49, tzinfo=UTC)
    # The window counts only the last 10 minutes.
    query, args = db.queries[0]
    assert "v.voted_at > now() - make_interval(mins => $3::int)" in query
    assert args[2] == FIRE_OUT_WINDOW_MINUTES
