"""How often something may be asked for (hermetic, v1.12.74): app/core/limits.py, and
the address a sign-in is counted for at Supabase."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from starlette.requests import Request

from app.core import limits
from app.core.config import get_settings
from app.integrations.supabase_auth import SupabaseAuthClient

THREE = limits.Limit("three", 3, limits.HOUR, "Enough for now.")


def _from(ip: str, **headers: str) -> Request:
    named = [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": named, "client": (ip, 1)})


def test_so_many_and_then_a_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr(limits, "_clock", lambda: now)
    for _ in range(3):
        limits.allow(THREE, "one")
        now += 600
    with pytest.raises(limits.LimitReachedError) as refused:
        limits.allow(THREE, "one")
    assert (refused.value.status_code, refused.value.message) == (429, "Enough for now.")
    assert refused.value.details == {"retry_after_seconds": 1800}
    limits.allow(THREE, "another")
    now += 1800
    limits.allow(THREE, "one")


def test_a_stream_of_made_up_names_is_forgotten(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 0.0
    monkeypatch.setattr(limits, "_clock", lambda: now)
    monkeypatch.setattr(limits, "_SWEEP_AT", 100)
    for n in range(100):
        limits.count(THREE, str(n))
    now = limits.HOUR + 1
    limits.count(THREE, "today")
    assert list(limits._asked) == [(THREE, "today")]


@pytest.mark.parametrize(
    ("request_", "who"),
    [
        # Cloudflare's word, not what the sender put into X-Forwarded-For.
        (_from("6.6.6.6", cf_connecting_ip="203.0.113.7"), "203.0.113.7"),
        (_from("203.0.113.7"), "203.0.113.7"),
        (_from("::1", cf_connecting_ip="2001:db8:1:2:3:4:5:6"), "2001:db8:1:2::/64"),
        (_from("testclient"), "testclient"),
    ],
)
def test_whom_a_request_counts_for(request_: Request, who: str) -> None:
    assert limits.customer(request_) == who


@pytest.mark.parametrize("secret", ["", "sb_secret_made_up"])
async def test_supabase_hears_whose_sign_in_it_is(
    monkeypatch: pytest.MonkeyPatch, secret: str
) -> None:
    """Only with a secret key: it believes nobody else, and the server's one address
    stands for everyone until there is one."""
    monkeypatch.setattr(get_settings(), "supabase_anon_key", "anon")
    monkeypatch.setattr(get_settings(), "supabase_secret_key", secret)
    asked: list[httpx.Headers] = []

    def supabase(request: httpx.Request) -> httpx.Response:
        asked.append(request.headers)
        return httpx.Response(200, json={})

    client: Any = httpx.AsyncClient(transport=httpx.MockTransport(supabase))
    auth = SupabaseAuthClient(client, "203.0.113.7")
    await auth.sign_in_with_password(email="a@example.com", password="made-up")
    await auth.refresh_session(refresh_token="made-up")
    for headers in asked:
        assert headers["apikey"] == (secret or "anon")
        assert headers.get("sb-forwarded-for") == ("203.0.113.7" if secret else None)
