"""Practice fires (v1.12.54; 14 Dec 2026, answered "Practice fires").

Google Play reviews RepLiT's location in the background and the responders'
location foreground service from videos and its own test accounts. Accounts
marked ``users.is_practice`` (set by hand, never by the API) see only practice
fires, and every other account sees only real ones:

- a practice account's report makes or joins only a practice fire
  (``areas.is_practice``), and a real report only a real one (clustering);
- every list, count and live feed shows the viewer's own kind of fire
  (:func:`same_world_sql`, :func:`world_channel`);
- every alert about a fire goes only to accounts of the fire's kind
  (:func:`recipients_sql`);
- a fire of the other kind, asked for by its id, is not found
  (:func:`assert_same_world`).

The predicates are literals, never parameters, so a query's numbered
parameters stay as they were; they are built from a bool alone.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.core.exceptions import NotFoundError
from app.db.session import Database

# Shared live channels (the map, agency feeds) carry a practice fire under
# this prefix; only practice accounts subscribe to it.
PRACTICE_CHANNEL_PREFIX = "practice|"


def _literal(practice: bool) -> str:
    return "true" if practice else "false"


def same_world_sql(practice: bool, alias: str = "a") -> str:
    """SQL predicate: the fire (``public.areas`` as ``alias``) is of this kind."""
    prefix = f"{alias}." if alias else ""
    return f"{prefix}is_practice is {_literal(bool(practice))}"


def recipients_sql(practice: bool, alias: str = "u") -> str:
    """SQL predicate: the account (``public.users`` as ``alias``) is of this kind."""
    prefix = f"{alias}." if alias else ""
    return f"{prefix}is_practice is {_literal(bool(practice))}"


def same_kind_as_area_sql(area_param: int, alias: str = "u") -> str:
    """SQL predicate: the account is of the kind of the fire whose id is
    ``$area_param`` (a fire that is gone counts as real)."""
    prefix = f"{alias}." if alias else ""
    return (
        f"{prefix}is_practice = coalesce((select pa.is_practice from public.areas pa "
        f"where pa.id = ${int(area_param)}), false)"
    )


def is_practice(obj: Any) -> bool:
    """Whether an account or a fire is a practice one: an AuthenticatedUser or
    IncidentDetail (attribute), or a row (dict or database record, key)."""
    if obj is None:
        return False
    getter = getattr(obj, "get", None)
    if callable(getter):
        return bool(getter("is_practice"))
    return bool(getattr(obj, "is_practice", False))


def world_channel(channel: str, practice: bool) -> str:
    """The live channel as one kind of account hears it.

    A shared channel (the map, an agency's feed) is one per kind: practice
    accounts subscribe to, and practice fires publish on, the prefixed one.
    """
    return f"{PRACTICE_CHANNEL_PREFIX}{channel}" if practice else channel


def same_kind_as_user_sql(user_param: int, alias: str = "u") -> str:
    """SQL predicate: the account is of the kind of the account whose id is
    ``$user_param`` (the one who asked, pressed or routed)."""
    prefix = f"{alias}." if alias else ""
    return (
        f"{prefix}is_practice = coalesce((select pu.is_practice from public.users pu "
        f"where pu.id = ${int(user_param)}), false)"
    )


async def is_same_kind(db: Database, area_id: UUID, user: Any) -> bool:
    """Whether the fire exists and is of the account's kind."""
    return bool(
        await db.fetchval(
            "select exists (select 1 from public.areas a where a.id = $1 "
            f"and {same_world_sql(is_practice(user), 'a')})",
            area_id,
        )
    )


async def assert_same_world(db: Database, area_id: UUID, user: Any) -> None:
    """404 for a fire of the other kind, as if it did not exist."""
    if not await is_same_kind(db, area_id, user):
        raise NotFoundError("Incident not found.")
