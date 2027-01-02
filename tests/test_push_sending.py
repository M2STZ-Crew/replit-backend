"""How an alert goes out to many phones (v1.12.74, hermetic).

Google's library starts a thread for every phone of a call: 500 at once took this
server's memory and most of its one processor, and more than 500 were refused
outright. Ten at a time, whoever sends; what fails in passing is tried again, and
a service that cannot be reached is not asked thousands of times.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace
from typing import Any

import pytest
from firebase_admin import exceptions, messaging

from app.integrations import fcm
from app.integrations.fcm import PushResult, PushService


class _Google:
    """Takes messages; ``says(token, nth try)`` is what is wrong with a phone."""

    def __init__(self, says: Any = lambda token, tries: None) -> None:
        self.says = says
        self.calls: list[list[str]] = []
        self.threads: set[str] = set()
        self.tries: dict[str, int] = {}

    def __call__(self, message: Any, app: Any = None) -> Any:
        self.calls.append(list(message.tokens))
        self.threads.add(threading.current_thread().name)
        answers = []
        for token in message.tokens:
            self.tries[token] = self.tries.get(token, 0) + 1
            problem = self.says(token, self.tries[token])
            answers.append(SimpleNamespace(success=problem is None, exception=problem))
        return SimpleNamespace(responses=answers)


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> _Google:
    fake = _Google()
    monkeypatch.setattr(fcm, "_fcm_app", object())
    monkeypatch.setattr(fcm, "_AGAIN_S", (0.0, 0.0))
    monkeypatch.setattr(fcm.messaging, "send_each_for_multicast", fake)
    return fake


async def _send(phones: int, type_: str = "incident_new") -> PushResult:
    return await PushService().send_to_tokens(
        tokens=[f"p{n}" for n in range(phones)], title="t", body="b", data={"type": type_}
    )


async def test_every_phone_is_told_ten_at_a_time(google: _Google) -> None:
    result = await _send(1234)
    assert max(map(len, google.calls)) == 10
    assert len(google.tries) == 1234 and set(google.tries.values()) == {1}
    assert (result.success_count, result.failure_count) == (1234, 0)


async def test_a_phone_that_fails_in_passing_is_tried_again(google: _Google) -> None:
    google.says = lambda token, tries: (
        exceptions.UnavailableError("busy") if token == "p3" and tries < 3 else None
    )
    result = await _send(20)
    assert google.tries["p3"] == 3 and google.tries["p4"] == 1, "only that one"
    assert (result.success_count, result.failure_count) == (20, 0)


async def test_a_phone_that_is_gone_is_said_so_and_not_tried_again(google: _Google) -> None:
    google.says = lambda token, tries: (
        messaging.UnregisteredError("gone") if token == "p3" else None
    )
    result = await _send(20)
    assert google.tries["p3"] == 1 and result.invalid_tokens == ["p3"]
    assert not result.undelivered


async def test_google_out_of_reach_is_not_asked_for_every_phone(google: _Google) -> None:
    google.says = lambda token, tries: exceptions.UnavailableError("down")
    result = await _send(1000)
    assert len(google.calls) == 3, "three times without an answer is enough"
    assert result.undelivered and result.failure_count == 1000, "for the clock to ring again"


async def test_phones_that_are_all_gone_are_no_reason_to_ring_again(google: _Google) -> None:
    google.says = lambda token, tries: messaging.UnregisteredError("gone")
    assert not (await _send(2)).undelivered


async def test_news_for_everybody_never_stands_in_front_of_an_alarm(google: _Google) -> None:
    await _send(1)
    alarm = set(google.threads)
    google.threads.clear()
    await _send(1, "incident_outside")
    assert not alarm & google.threads, "threads of their own"
