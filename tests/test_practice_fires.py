"""Practice fires (v1.12.54, 14 Dec 2026, answered "Practice fires").

Google Play reviews RepLiT's location in the background from short videos and
its own test accounts. Accounts marked users.is_practice see only practice
fires, and everyone else only real ones: a practice account's report makes or
joins only a practice fire, every list and live feed keeps to the viewer's
kind, every alert goes only to accounts of the fire's kind, and a fire of the
other kind, asked for by its id, is not found.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.api import deps
from app.api.routes import alarm_requests, areas, incidents
from app.api.routes import ws as ws_route
from app.core.exceptions import NotFoundError
from app.realtime import events
from app.schemas.alarm import AlarmRequestResponse
from app.schemas.auth import AuthenticatedUser
from app.schemas.incident import IncidentSummary
from app.services import (
    alarm_notify,
    clustering,
    fire_broadcast,
    fire_code_notify,
    incident,
    incident_notify,
    map_feed,
    practice,
)
from app.workers import neighborhood

ROOT = Path(__file__).resolve().parents[1]
AREA = UUID("11111111-1111-4111-8111-111111111111")


def _user(role: str = "general_user", agency: str | None = None, *, practice_: bool = False):
    return AuthenticatedUser(
        id=uuid4(), role=role, agency_type=agency, phone_verified=True, is_practice=practice_
    )


class _Recorder:
    """A database that records every statement and answers emptily."""

    def __init__(self, *, row: dict[str, Any] | None = None, value: Any = None) -> None:
        self.row = row
        self.value = value
        self.queries: list[tuple[str, tuple[Any, ...]]] = []

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        self.queries.append((query, args))
        return []

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        self.queries.append((query, args))
        return self.row

    async def fetchval(self, query: str, *args: Any) -> Any:
        self.queries.append((query, args))
        return self.value

    async def execute(self, query: str, *args: Any) -> str:
        self.queries.append((query, args))
        return "OK"

    def sql(self) -> str:
        return "\n".join(q for q, _ in self.queries)


# --------------------------------------------------------------------------- #
# The database: two columns, both false unless set by hand
# --------------------------------------------------------------------------- #
def test_the_migration_adds_two_columns_that_default_to_real() -> None:
    sql = (ROOT / "supabase/migrations/20261214090000_practice_fires.sql").read_text("utf-8")
    column = "add column if not exists is_practice boolean not null default false"
    assert f"alter table public.users\n  {column}" in sql
    assert f"alter table public.areas\n  {column}" in sql
    assert "create index if not exists areas_is_practice_idx" in sql
    # Nothing else is touched: no data changes, no other table.
    for word in ("update ", "delete ", "drop ", "insert "):
        assert word not in sql.lower()


def test_the_signed_in_account_says_whether_it_is_practice() -> None:
    assert "coalesce((to_jsonb(u) ->> 'is_practice')::boolean, false) as is_practice" in (
        deps.CURRENT_USER_SQL
    )
    assert AuthenticatedUser(id=uuid4(), role="general_user").is_practice is False


def test_the_predicates_are_literals_never_parameters() -> None:
    assert practice.same_world_sql(True) == "a.is_practice is true"
    assert practice.same_world_sql(False, "") == "is_practice is false"
    assert practice.recipients_sql(True) == "u.is_practice is true"
    assert practice.same_kind_as_area_sql(2) == (
        "u.is_practice = coalesce((select pa.is_practice from public.areas pa "
        "where pa.id = $2), false)"
    )
    assert "where pu.id = $1" in practice.same_kind_as_user_sql(1)
    assert practice.world_channel("map:areas", True) == "practice|map:areas"
    assert practice.world_channel("agency:bfp", False) == "agency:bfp"
    assert practice.is_practice({"is_practice": True}) is True
    assert practice.is_practice({}) is False
    assert practice.is_practice(None) is False
    assert practice.is_practice(_user(practice_=True)) is True


# --------------------------------------------------------------------------- #
# A report makes or joins only a fire of its reporter's kind
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("kind", [True, False])
async def test_a_report_clusters_only_with_fires_of_its_kind(
    monkeypatch: pytest.MonkeyPatch, kind: bool
) -> None:
    made: list[bool] = []

    async def create(*_: Any, practice: bool = False) -> UUID:
        made.append(practice)
        return AREA

    async def attach(*_: Any) -> None:
        return None

    monkeypatch.setattr(clustering, "_create_area", create)
    monkeypatch.setattr(clustering, "_attach_and_recompute", attach)
    db = _Recorder(row=None, value=7)
    area_id = await clustering.cluster_report(
        db, report_id=uuid4(), lat=14.55, lng=121.0, practice=kind  # type: ignore[arg-type]
    )
    assert area_id == AREA
    match, version = db.queries[0][0], db.queries[1][0]
    want = f"is_practice is {'true' if kind else 'false'}"
    assert want in match and want in version
    assert made == [kind]


@pytest.mark.parametrize("kind", [True, False])
async def test_only_a_practice_fire_writes_the_column(
    monkeypatch: pytest.MonkeyPatch, kind: bool
) -> None:
    place = SimpleNamespace(street=None, cross=None, number=None, barangay=None)

    async def find(*_: Any) -> Any:
        return place

    monkeypatch.setattr(clustering, "find_place", find)
    monkeypatch.setattr(clustering, "place_name", lambda *_: "Taft Avenue")
    db = _Recorder(value=AREA)
    await clustering._create_area(db, 14.55, 121.0, 7, 1, None, practice=kind)  # type: ignore[arg-type]
    wrote = [q for q, _ in db.queries if "set is_practice = true" in q]
    assert len(wrote) == (1 if kind else 0)


def test_overlaps_pair_fires_of_one_kind() -> None:
    import inspect

    assert "and b.is_practice = a.is_practice" in inspect.getsource(clustering._detect_overlaps)


async def test_the_report_route_passes_the_reporters_kind() -> None:
    import inspect

    from app.api.routes import reports

    assert "practice=user.is_practice" in inspect.getsource(reports.submit_report)


# --------------------------------------------------------------------------- #
# Every list keeps to the viewer's kind
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("kind", [True, False])
async def test_the_map_lists_fires_of_the_viewers_kind(kind: bool) -> None:
    db = _Recorder()
    await areas.list_areas(_user(practice_=kind), db, active_only=True)  # type: ignore[arg-type]
    await areas.list_areas(_user(practice_=kind), db, active_only=False)  # type: ignore[arg-type]
    want = f"is_practice is {'true' if kind else 'false'}"
    assert all(want in q for q, _ in db.queries)


async def test_staff_lists_and_counts_keep_to_their_kind() -> None:
    db = _Recorder(value=0)
    coordinator = _user("sub_admin", "bfp", practice_=True)
    await incidents.list_incidents(
        coordinator, db, active_only=True, status_filter=None, limit=100, offset=0  # type: ignore[arg-type]
    )
    assert "a.is_practice is true" in db.queries[0][0]

    admin = _user("admin")
    db = _Recorder(value=0)
    await incidents.list_incidents(
        admin, db, active_only=False, status_filter=None, limit=100, offset=0  # type: ignore[arg-type]
    )
    assert "where a.is_practice is false" in db.queries[0][0]


async def test_bfps_queue_holds_requests_on_fires_of_its_kind() -> None:
    db = _Recorder()
    await alarm_requests.list_alarm_requests(
        _user("sub_admin", "bfp", practice_=True), db, None, None, 200  # type: ignore[arg-type]
    )
    assert "coalesce(ar.is_practice, false) is true" in db.queries[0][0]
    assert "coalesce(ar.is_practice, false) as is_practice" in alarm_requests._DETAIL_SQL


async def test_overlaps_to_decide_are_of_the_deciders_kind() -> None:
    db = _Recorder()
    await areas.list_pending_overlaps(_user("admin", practice_=True), db)  # type: ignore[arg-type]
    assert "a.is_practice is true" in db.queries[0][0]


# --------------------------------------------------------------------------- #
# A fire of the other kind, asked for by its id, is not there
# --------------------------------------------------------------------------- #
async def test_the_shared_visibility_check_finds_only_fires_of_ones_kind() -> None:
    db = _Recorder(value=None)
    with pytest.raises(NotFoundError):
        await incident.assert_incident_visible(db, AREA, _user("admin"))  # type: ignore[arg-type]
    assert "and is_practice is false" in db.queries[0][0]


async def test_incident_actions_load_the_fire_for_the_caller() -> None:
    db = _Recorder(value="reported")
    await incidents._load_status(db, AREA, _user("sub_admin", "bfp", practice_=True))  # type: ignore[arg-type]
    assert "and is_practice is true" in db.queries[0][0]
    # Every handler passes its caller (13 since the roll call, v1.12.55;
    # 14 with the on-scene decline, v1.12.56).
    import inspect

    source = inspect.getsource(incidents)
    assert source.count("_load_status(db, incident_id, user)") == 14
    assert "_load_status(db, incident_id)\n" not in source


async def test_one_fire_on_the_map_is_one_of_the_callers_kind() -> None:
    db = _Recorder(row=None)
    with pytest.raises(NotFoundError):
        await areas.get_area(AREA, _user(practice_=True), db)  # type: ignore[arg-type]
    assert "a.is_practice is true" in db.queries[0][0]


async def test_following_crews_is_for_a_fire_of_ones_kind() -> None:
    db = _Recorder(value=False)
    with pytest.raises(NotFoundError):
        await areas.get_tracking(AREA, _user("admin"), db)  # type: ignore[arg-type]
    assert "a.is_practice is false" in db.queries[0][0]


# --------------------------------------------------------------------------- #
# Live feeds: the shared ones are one per kind
# --------------------------------------------------------------------------- #
def test_a_practice_account_hears_the_practice_feeds() -> None:
    trainee = _user("sub_admin", "bfp", practice_=True)
    assert ws_route._heard_on(map_feed.MAP_CHANNEL, trainee) == "practice|map:areas"
    assert ws_route._heard_on("agency:bfp", trainee) == "practice|agency:bfp"
    # The Admins' channel carries what organizations ask each other for at a
    # fire (v1.12.57), so it too is one per kind.
    assert ws_route._heard_on("role:admin", _user("admin", practice_=True)) == (
        "practice|role:admin"
    )
    # A fire's own channel is already one fire.
    assert ws_route._heard_on(f"incident:{AREA}", trainee) == f"incident:{AREA}"
    real = _user("sub_admin", "bfp")
    assert ws_route._heard_on(map_feed.MAP_CHANNEL, real) == "map:areas"
    assert ws_route._heard_on("role:admin", _user("admin")) == "role:admin"


async def test_nobody_follows_a_fire_of_the_other_kind_live() -> None:
    other = _Recorder(value=False)
    for channel in (f"incident:{AREA}", f"track:{AREA}"):
        assert not await ws_route.authorize_channel(_user("admin"), channel, other)  # type: ignore[arg-type]
    same = _Recorder(value=True)
    assert await ws_route.authorize_channel(_user("admin"), f"incident:{AREA}", same)  # type: ignore[arg-type]


class _Manager:
    def __init__(self, listening: set[str]) -> None:
        self.listening = listening
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def channel_size(self, channel: str) -> int:
        return 1 if channel in self.listening else 0

    async def broadcast(self, channel: str, message: dict[str, Any]) -> int:
        self.sent.append((channel, message))
        return 1


def _summary_row(kind: bool) -> dict[str, Any]:
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    return {
        "id": AREA, "designation": "Taft Avenue", "status": "reported",
        "centroid_lat": 14.55, "centroid_lng": 121.0, "report_count": 1,
        "confidence_score": 0.5, "confidence_band": "medium", "alarm_level": None,
        "reported_at": now, "updated_at": now, "active": True, "is_practice": kind,
    }


@pytest.mark.parametrize("kind", [True, False])
async def test_a_fire_reaches_only_its_kinds_live_map(
    monkeypatch: pytest.MonkeyPatch, kind: bool
) -> None:
    fake = _Manager({"map:areas", "practice|map:areas"})
    monkeypatch.setattr(map_feed, "manager", fake)
    db = _Recorder(row=_summary_row(kind))
    try:
        sent = await map_feed.publish_area_change(db, AREA)  # type: ignore[arg-type]
    except Exception:  # pragma: no cover - the summary model may want more
        pytest.fail("publish_area_change raised")
    assert sent == 1
    assert [c for c, _ in fake.sent] == ["practice|map:areas" if kind else "map:areas"]
    # The message still names the map channel the app subscribed to.
    assert fake.sent[0][1].get("channel", map_feed.MAP_CHANNEL) == map_feed.MAP_CHANNEL


async def test_a_practice_incident_goes_on_the_practice_agency_feeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _Manager(set())
    monkeypatch.setattr(events, "manager", fake)
    detail = SimpleNamespace(
        id=AREA, designation="Taft Avenue", status="reported", alarm_level=None,
        under_control_at=None, active_dispatch_count=0, is_practice=True,
        reports=[SimpleNamespace(selected_agencies=["bfp"])],
        model_dump=lambda **_: {},
    )
    await events.broadcast_incident_event(detail, "incident_created")  # type: ignore[arg-type]
    channels = [c for c, _ in fake.sent]
    assert f"incident:{AREA}" in channels
    assert "practice|agency:bfp" in channels and "agency:bfp" not in channels


async def test_an_alarm_request_on_a_practice_fire_goes_to_practice_bfp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _Manager(set())
    monkeypatch.setattr(events, "manager", fake)
    await events.broadcast_alarm_request(
        {"id": "r", "area_id": str(AREA), "is_practice": True}, "requested"
    )
    assert [c for c, _ in fake.sent][0] == "practice|agency:bfp"


def test_the_feeds_say_a_fires_kind() -> None:
    assert IncidentSummary.model_fields["is_practice"].default is False
    assert AlarmRequestResponse.model_fields["is_practice"].default is False
    assert "a.is_practice" in incidents._SUMMARY_COLS


# --------------------------------------------------------------------------- #
# Alerts go only to accounts of the fire's kind
# --------------------------------------------------------------------------- #
async def test_do_you_see_it_too_asks_only_accounts_of_the_fires_kind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def not_held(*_: Any) -> bool:
        return False

    monkeypatch.setattr(neighborhood.report_strikes, "held_for_verification", not_held)
    db = _Recorder()
    await neighborhood.notify_area_neighbors(db, object(), AREA, 14.55, 121.0)  # type: ignore[arg-type]
    assert practice.same_kind_as_area_sql(1) in db.queries[0][0]


async def test_residents_told_of_a_verified_fire_are_of_its_kind() -> None:
    db = _Recorder(
        row={
            "designation": "Taft", "centroid_lat": 14.55, "centroid_lng": 121.0,
            "created_at": None,
        }
    )
    await fire_broadcast.notify_residents_of_verified_fire(db, AREA)  # type: ignore[arg-type]
    assert practice.same_kind_as_area_sql(1) in db.sql()


@pytest.mark.parametrize("kind", [True, False])
async def test_staff_told_of_a_new_fire_are_of_its_kind(kind: bool) -> None:
    db = _Recorder(row={"designation": "Taft", "asked": ["bfp"], "is_practice": kind})
    await incident_notify.notify_staff_new_incident(db, AREA)  # type: ignore[arg-type]
    assert "a.is_practice" in db.queries[0][0]
    staff_query, args = db.queries[1]
    assert f"u.is_practice is {'true' if kind else 'false'}" in staff_query
    assert len(args) == 1  # no new parameter


async def test_bfp_asked_for_an_alarm_is_of_the_askers_kind() -> None:
    db = _Recorder(value="Taft")
    asker = uuid4()
    await incident_notify.notify_bfp_alarm_request(db, AREA, asker, "first_alarm")  # type: ignore[arg-type]
    query, args = next((q, a) for q, a in db.queries if "agency_type = 'bfp'" in q)
    assert practice.same_kind_as_user_sql(1) in query and args == (asker,)


async def test_captains_routed_a_fire_are_of_its_kind() -> None:
    db = _Recorder()
    await incident_notify.notify_route_recipients(db, AREA, [("bfp", None)])  # type: ignore[arg-type]
    query, args = db.queries[0]
    assert practice.same_kind_as_area_sql(4) in query and args[-1] == AREA


async def test_a_raised_alarm_reaches_staff_of_the_fires_kind() -> None:
    db = _Recorder()
    await alarm_notify.staff_on(db, AREA)  # type: ignore[arg-type]
    assert practice.same_kind_as_area_sql(1) in db.queries[0][0]


@pytest.mark.parametrize("code", ["FC-2", "FC-7", "FC-8", "FC-3"])
async def test_fire_codes_reach_staff_of_the_fires_kind(code: str) -> None:
    db = _Recorder(value=["bfp"])
    await fire_code_notify.recipients(db, AREA, code, uuid4())  # type: ignore[arg-type]
    for query, args in db.queries:
        if "public.users u" in query and "dispatch_logs" not in query:
            assert "pa.is_practice" in query
            assert AREA in args
