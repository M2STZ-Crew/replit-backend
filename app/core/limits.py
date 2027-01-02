"""How often something may be asked for (v1.12.74).

Some requests cost what everybody shares: the day's emails (Brevo's free plan sends
300), the SMS credit, the room for files. Those a stranger can make are counted, most
of them by the internet address they come from. An address may be a whole carrier's
or an evacuation center's, so these limits stop a script, not a crowd.

Kept in memory, like wrong passwords (services/password_attempts.py): the server runs
one worker, and a restart forgets a day at most.
"""

from __future__ import annotations

import ipaddress
import math
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request, status

from app.core.exceptions import AppError
from app.core.logging import get_logger

log = get_logger(__name__)

HOUR = 60 * 60
DAY = 24 * HOUR
_SWEEP_AT = 10_000


@dataclass(frozen=True)
class Limit:
    """At most ``most`` within so many seconds; ``refusal`` is what anyone past it reads."""

    name: str
    most: int
    within: float
    refusal: str


_YOURS = "Too many requests from this internet connection. Try again later."

SIGN_UPS = Limit("sign_ups", 60, HOUR, _YOURS)
CODES_BY_SMS = Limit("codes_by_sms", 60, DAY, _YOURS)
EMAILS_ASKED_FOR = Limit("emails_asked_for", 100, DAY, _YOURS)
EMAILS_OF_ONE = Limit(
    "emails_of_one", 10, DAY,
    "We've sent as many links for this account as we can today. Try again tomorrow.",
)
RESETS = Limit(
    "resets", 5, DAY,
    "We've sent as many reset links to this address as we can today. Use the newest one, "
    "or try again tomorrow.",
)
# The rest of the day's emails are for new accounts: they can't report a fire before
# they have confirmed their address.
RESETS_IN_ALL = Limit(
    "resets_in_all", 100, DAY, "RepLiT can't send more reset links today. Try again tomorrow."
)
# A city hall may sit its barangays down together to apply.
APPLICATIONS = Limit("applications", 50, DAY, _YOURS)

_clock: Callable[[], float] = time.monotonic
_asked: dict[tuple[Limit, str], deque[float]] = {}


class LimitReachedError(AppError):
    """Asked for too often (HTTP 429)."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    error_code = "limit_reached"


def client_ip(request: Request) -> str:
    """The internet address a request comes from, as Cloudflare in front of the server
    says. X-Forwarded-For begins with whatever the sender put there."""
    peer = request.client.host if request.client else ""
    return request.headers.get("cf-connecting-ip") or peer


def customer(request: Request) -> str:
    """Whom to count: one customer has a whole /64 of IPv6 addresses."""
    ip = client_ip(request)
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if address.version == 4:
        return str(address)
    return str(ipaddress.ip_network((address, 64), strict=False))


def _recent(limit: Limit, who: str) -> deque[float]:
    times = _asked.get((limit, who), deque())
    while times and _clock() - times[0] >= limit.within:
        times.popleft()
    if not times:
        _asked.pop((limit, who), None)
    return times


def check(limit: Limit, who: str = "all") -> None:
    """Raise a 429 ``limit_reached`` with how long to wait, if it was reached."""
    times = _recent(limit, who)
    if len(times) >= limit.most:
        wait = max(1, math.ceil(limit.within - (_clock() - times[0])))
        log.warning("limit_reached", limit=limit.name, retry_after_seconds=wait)
        raise LimitReachedError(limit.refusal, details={"retry_after_seconds": wait})


def count(limit: Limit, who: str = "all") -> None:
    times = _recent(limit, who)
    times.append(_clock())
    _asked[limit, who] = times
    if len(_asked) > _SWEEP_AT:
        for known, name in list(_asked):
            _recent(known, name)


def allow(limit: Limit, who: str = "all") -> None:
    """Count this one, or refuse it."""
    check(limit, who)
    count(limit, who)


def reset() -> None:
    """Forget every count (tests)."""
    _asked.clear()
