"""An Admin console that is asleep rings for nobody, and isn't counted (v1.12.76).

Edge puts a page to sleep that nobody has looked at for 15 minutes, and keeps its
line open meanwhile: the alarm counted such a console as a station reached, so nobody
else was asked at once and the reporter wasn't told to call 911.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.routes import ws as ws_route
from app.main import app
from app.realtime.manager import ConnectionManager, manager
from app.schemas.auth import AuthenticatedUser
from app.services import incident_notify


def _admin(**more: Any) -> AuthenticatedUser:
    return AuthenticatedUser(id=uuid4(), role="admin", **more)


def _opened(live: ConnectionManager, user: AuthenticatedUser) -> str:
    return live.connect(object(), user)  # type: ignore[arg-type]


def _pings(live: ConnectionManager, line: str, times: int) -> None:
    for _ in range(times):
        live.pinged(line)


def test_a_console_that_stops_answering_is_asleep_until_it_answers_again() -> None:
    live, boss = ConnectionManager(), _admin()
    line = _opened(live, boss)
    live.answered(line)
    for _ in range(5):
        _pings(live, line, 1)
        assert live.admins() == [boss], "one may get lost"
        live.answered(line)
    _pings(live, line, 2)
    assert live.admins() == [] and live.is_open(line)
    _pings(live, line, 200)
    assert live.admins() == []
    live.answered(line)
    assert live.admins() == [boss]


def test_a_page_from_before_this_version_answers_nothing_and_counts() -> None:
    live, boss = ConnectionManager(), _admin()
    _pings(live, _opened(live, boss), 200)
    assert live.admins() == [boss]


def test_one_awake_console_is_enough() -> None:
    live, boss = ConnectionManager(), _admin()
    asleep, awake = _opened(live, boss), _opened(live, boss)
    for line in (asleep, awake):
        live.answered(line)
        _pings(live, line, 2)
    live.answered(awake)
    assert live.admins() == [boss]
    live.disconnect(awake)
    assert live.admins() == []


def test_a_closed_line_leaves_nothing_behind() -> None:
    live = ConnectionManager()
    line = _opened(live, _admin())
    live.answered(line)
    live.disconnect(line)
    live.answered(line)
    live.pinged(line)
    assert live._unanswered == {}


def test_the_hub_asleep_is_no_station_reached(monkeypatch: pytest.MonkeyPatch) -> None:
    """It rings for every fire in Metro Manila: asleep, it made each one count."""
    live = ConnectionManager()
    monkeypatch.setattr(incident_notify, "manager", live)
    line = _opened(live, _admin(org_is_central_hub=True))
    live.answered(line)

    def reached() -> int:
        return incident_notify._open_consoles("bfp", frozenset({"Pasay"}), False)

    assert reached() == 1
    _pings(live, line, 2)
    assert reached() == 0


def test_the_live_channel_asks_and_hears_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    boss = _admin()

    async def sign_in(_: Any) -> AuthenticatedUser:
        return boss

    monkeypatch.setattr(ws_route, "authenticate_websocket", sign_in)
    monkeypatch.setattr(ws_route, "_HEARTBEAT_SECONDS", 0.05)

    with TestClient(app) as client, client.websocket_connect("/ws") as console:

        def hears(what: str) -> None:
            while console.receive_json()["type"] != what:
                pass

        def until(done: Callable[[], bool]) -> None:
            for _ in range(100):
                if done():
                    return
                hears("ping")
            raise AssertionError("never")

        hears("connected")
        console.send_json({"action": "ping"})
        hears("pong")
        assert manager.admins() == [boss]
        until(lambda: manager.admins() == [])  # it says nothing more
        console.send_json({"action": "ping"})
        hears("pong")
        assert manager.admins() == [boss]
    assert manager.admins() == []
