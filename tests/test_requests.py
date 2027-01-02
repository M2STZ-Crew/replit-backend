"""What comes in, and what goes back when something breaks (v1.12.74, hermetic):

- a body over its route's limit is a 413 before it is in memory, also without a
  length or with a wrong one, and the routes that take files still take them;
- an error nobody expected is answered inside CORS, so a browser can read it;
- a question with a value the database can't read is a 422, a change never is;
- the log holds nobody's sign-in.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_auth_client, get_database
from app.core.body_limit import BodyLimit, limit_for
from app.core.config import get_settings
from app.core.logging import _without_sign_ins
from app.main import app

MB = 1024 * 1024


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


async def _send(path: str, chunks: list[bytes], length: int | None = None) -> tuple[Any, int]:
    """What the limit does with this body: the status it answers, and how much of it
    was read."""
    read: list[int] = []
    sent: list[dict[str, Any]] = []
    left = list(chunks)

    async def receive() -> dict[str, Any]:
        body = left.pop(0)
        read.append(len(body))
        return {"type": "http.request", "body": body, "more_body": bool(left)}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    async def reads_it_whole(_scope: Any, receive: Any, send: Any) -> None:
        while (message := await receive()).get("more_body"):
            pass
        came = message["type"] == "http.request"
        await send({"type": "http.response.start", "status": 200 if came else 400, "headers": []})

    headers = [] if length is None else [(b"content-length", str(length).encode())]
    scope = {"type": "http", "path": path, "method": "POST", "headers": headers}
    await BodyLimit(reads_it_whole)(scope, receive, send)
    assert [m["type"] for m in sent].count("http.response.start") == 1
    return sent[0]["status"], sum(read)


@pytest.mark.parametrize("length", [None, 200], ids=["no length", "a wrong length"])
async def test_a_large_body_is_stopped_as_it_comes(length: int | None) -> None:
    status, read = await _send("/auth/login", [b"x" * 65536] * 1000, length)
    assert status == 413 and read <= MB + 65536


async def test_a_large_body_is_refused_unread_when_it_says_so() -> None:
    assert await _send("/auth/login", [b"x"] * 9, 60 * MB) == (413, 0)


async def test_a_body_within_the_limit_goes_through() -> None:
    assert await _send("/auth/login", [b"x" * 65536] * 16, MB) == (200, MB)


def test_the_routes_that_take_files_still_take_them() -> None:
    settings = get_settings()
    report = settings.report_max_photo_bytes + settings.report_max_video_bytes
    assert limit_for("/reports/submit") > report
    assert limit_for("/incidents/0a1b/decline") > settings.report_max_photo_bytes
    assert limit_for("/verification/national-id/manual") > 3 * 10 * MB
    files = {
        "/reports/submit", "/incidents/1/decline", "/verification/national-id/manual",
        "/map/hydrants/import", "/affiliates/register/1/certificate",
    }
    taking = {
        re.sub(r"{\w+}", "1", path)
        for path, item in app.openapi()["paths"].items()
        for call in item.values()
        if "multipart/form-data" in call.get("requestBody", {}).get("content", {})
    }
    assert taking == files, "a new route with files needs its limit in app/core/body_limit.py"
    assert all(limit_for(path) > MB for path in files)


@pytest.mark.parametrize("says", [True, False], ids=["says its length", "gives none"])
def test_the_client_reads_a_413_like_any_other_error(client: TestClient, says: bool) -> None:
    body = b"x" * (MB + 1)
    refused = client.post(
        "/auth/login", content=body if says else iter([body[:MB], body[MB:]]),
        headers={"Origin": "http://localhost:5173", "Content-Type": "application/json"},
    )
    assert refused.status_code == 413
    assert refused.json()["error"] == "too_large" and refused.json()["message"]
    assert refused.headers["access-control-allow-origin"] == "http://localhost:5173"


class _Breaks:
    """Anything asked of it fails like this."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    async def fetchrow(self, *_: Any) -> None:
        raise self.error

    fetch = fetchval = execute = fetchrow

    async def refresh_session(self, **_: Any) -> None:
        raise self.error


def test_a_browser_can_read_an_unexpected_error(client: TestClient) -> None:
    app.dependency_overrides[get_auth_client] = lambda: _Breaks(RuntimeError("secret detail"))
    broken = client.post(
        "/auth/refresh", json={"refresh_token": "x" * 20},
        headers={"Origin": "http://localhost:5173", "X-Request-ID": "abc"},
    )
    assert broken.status_code == 500 and "secret" not in broken.text
    assert broken.json()["error"] == "internal_error" and broken.json()["request_id"] == "abc"
    assert broken.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_a_value_the_database_cannot_read_is_the_askers_mistake_in_a_question_only(
    client: TestClient,
) -> None:
    odd = asyncpg.InvalidTextRepresentationError('invalid input value for enum: "abc"')
    app.dependency_overrides[get_database] = lambda: _Breaks(odd)
    asked = client.get("/verification/email/confirm?token=abc")
    assert (asked.status_code, asked.json()["error"]) == (422, "invalid_value")
    app.dependency_overrides[get_auth_client] = lambda: _Breaks(odd)
    changed = client.post("/auth/refresh", json={"refresh_token": "x" * 20})
    assert changed.status_code == 500, "a 4xx would make the app give up a saved report"


@pytest.mark.parametrize(
    "line",
    [
        '"WebSocket /ws?token=eyJhbGciOi.JIUzI1.NiJ9 [accepted]',
        "GET /ws?channel=map&access_token=eyJhbGciOi.JIUzI1.NiJ9&x=1",
    ],
)
def test_the_log_holds_no_sign_in(line: str) -> None:
    written = _without_sign_ins(None, "info", {"event": line, "count": 3})
    assert "eyJ" not in str(written) and "token=…" in str(written["event"])
