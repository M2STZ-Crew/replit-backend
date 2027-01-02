"""A limit on wrong passwords (v1.12.36), for whoever types them (v1.12.75).

Every password check here signs in to Supabase from this one server, so
Supabase's own limit, per IP address, is shared by everyone, and nothing
stopped one person from guessing at one account (QA audit, 16 November 2026).

Five wrong passwords for the same account from the same internet connection
within 15 minutes, and its password is not checked again for it, here or at
Supabase, until the first of those five is 15 minutes old: a 429
``too_many_attempts`` that says how long to wait. Fifty from everywhere, and it
is checked for nobody. Until v1.12.75 five from anywhere were enough, so whoever
knew a station's address could keep the station out, during a fire too.

Signing in with the right password clears the connection's own count, and a new
password from a reset link clears them all. Sign-in, the password change, and
deleting or restoring an account share the counts.

The count is the account's email, lower-cased, so an account's email and its
verified mobile number share it. A number no account verified is counted as
itself, so it locks the same way and still says nothing about which numbers are
registered.

Kept in memory: the server runs one worker (Dockerfile ``--workers 1``), and a
restart only forgets a few minutes of counts. No table, no migration.
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable

from fastapi import status

from app.core.exceptions import AppError
from app.core.logging import get_logger

log = get_logger(__name__)

MAX_WRONG = 5
MAX_IN_ALL = 50
WINDOW_SECONDS = 15 * 60
# A sweep of expired counts once this many accounts are being counted, so a
# stream of made-up emails cannot grow the table without end.
_SWEEP_AT = 10_000

_clock: Callable[[], float] = time.monotonic
# By account and internet connection (limits.customer), and by account alone.
_Key = tuple[str, str]
_wrong: dict[_Key, deque[float]] = {}
_EVERYWHERE = ""


class TooManyWrongPasswordsError(AppError):
    """Too many wrong passwords just now (HTTP 429)."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    error_code = "too_many_attempts"


def _keys(account: str, who: str) -> tuple[tuple[_Key, int], tuple[_Key, int]]:
    """What a wrong password counts for, and how many each takes."""
    name = account.strip().lower()
    return (((name, who), MAX_WRONG), ((name, _EVERYWHERE), MAX_IN_ALL))


def _recent(key: _Key, now: float) -> deque[float]:
    """The wrong passwords still inside the window, oldest first."""
    tries = _wrong.get(key)
    if tries is None:
        return deque(maxlen=MAX_IN_ALL)
    while tries and now - tries[0] >= WINDOW_SECONDS:
        tries.popleft()
    if not tries:
        del _wrong[key]
    return tries


def check(account: str, who: str) -> None:
    """Raise a 429 ``too_many_attempts`` while ``who``, an internet connection
    (:func:`app.core.limits.customer`), has to wait to try ``account``."""
    now = _clock()
    waits = [
        WINDOW_SECONDS - (now - tries[-most])
        for key, most in _keys(account, who)
        if len(tries := _recent(key, now)) >= most
    ]
    if not waits:
        return
    wait = max(1, math.ceil(max(waits)))
    minutes = max(1, math.ceil(wait / 60))
    log.info("password_attempts_locked", retry_after_seconds=wait)
    raise TooManyWrongPasswordsError(
        f"Too many wrong passwords for this account. Wait {minutes} "
        f"minute{'' if minutes == 1 else 's'}, then try again, or reset your password.",
        details={"retry_after_seconds": wait},
    )


def failed(account: str, who: str) -> None:
    """Count one wrong password for ``account`` from ``who``."""
    now = _clock()
    for key, _ in _keys(account, who):
        tries = _recent(key, now)
        tries.append(now)
        _wrong[key] = tries
    if len(_wrong) > _SWEEP_AT:
        for other in list(_wrong):
            _recent(other, now)


def succeeded(account: str, who: str) -> None:
    """The right password: ``who`` starts again. What others typed still counts, or
    they could guess on every time the owner signs in."""
    _wrong.pop((account.strip().lower(), who), None)


def changed(account: str) -> None:
    """A new password from a reset link: everybody starts again."""
    name = account.strip().lower()
    for key in [k for k in _wrong if k[0] == name]:
        del _wrong[key]


def reset() -> None:
    """Forget every count (tests)."""
    _wrong.clear()
