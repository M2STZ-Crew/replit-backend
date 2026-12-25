"""A sign-in is checked with Supabase's keys, and outlasts its bad moments (v1.12.61).

The keys are asked for again every ten minutes. A moment without an answer was
a 401 to everyone who asked just then, and the app and the console end the
sign-in on a 401.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.core import security
from app.core.exceptions import ExternalServiceError


def _key(kid: str) -> dict[str, Any]:
    public = ec.generate_private_key(ec.SECP256R1()).public_key()
    return {**json.loads(jwt.algorithms.ECAlgorithm.to_jwk(public)), "kid": kid, "alg": "ES256"}


class _Supabase:
    """Its page of keys: the ones it has, or what it does instead."""

    def __init__(self, *kids: str) -> None:
        self.keys = [_key(kid) for kid in kids]
        self.instead: httpx.Response | Exception | None = None
        self.asked = 0

    def client(self) -> httpx.AsyncClient:
        def answer(_request: httpx.Request) -> httpx.Response:
            self.asked += 1
            if isinstance(self.instead, Exception):
                raise self.instead
            return self.instead or httpx.Response(200, json={"keys": self.keys})

        return httpx.AsyncClient(transport=httpx.MockTransport(answer))


_BAD_MOMENTS = [
    httpx.ConnectError("no route"),
    httpx.Response(503, text="busy"),
    httpx.Response(200, text="<html>back soon</html>"),
]


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    settings = SimpleNamespace(
        jwks_url="https://auth.example.test/keys",
        supabase_anon_key="anon",
        jwks_cache_ttl_seconds=600,
    )
    monkeypatch.setattr(security, "get_settings", lambda: settings)
    now = [1000.0]
    monkeypatch.setattr(security.time, "monotonic", lambda: now[0])
    return now


@pytest.mark.parametrize("bad", _BAD_MOMENTS, ids=["offline", "busy", "not-keys"])
async def test_the_keys_it_has_are_good_while_supabase_is_not(
    bad: httpx.Response | Exception, clock: list[float]
) -> None:
    supabase, cache = _Supabase("one"), security.JWKSCache()
    async with supabase.client() as client:
        key = await cache.get_key(client, "one")
        assert key is not None

        clock[0] += 601
        supabase.instead = bad
        assert await cache.get_key(client, "one") is key
        # Asked once, not by every request meanwhile.
        assert await cache.get_key(client, "one") is key
        assert supabase.asked == 2

        clock[0] += 31
        supabase.instead, supabase.keys = None, [_key("two")]
        assert await cache.get_key(client, "one") is None  # retired since
        assert await cache.get_key(client, "two") is not None


@pytest.mark.parametrize("bad", _BAD_MOMENTS, ids=["offline", "busy", "not-keys"])
async def test_a_key_it_never_had_is_not_the_caller_s_fault(
    bad: httpx.Response | Exception,
) -> None:
    supabase = _Supabase()
    supabase.instead = bad
    async with supabase.client() as client:
        with pytest.raises(ExternalServiceError) as refused:
            await security.JWKSCache().get_key(client, "one")
    assert refused.value.status_code == 502
