"""Practice fires (v1.12.54; 14 Dec 2026, answered "Practice fires"), and
testing accounts for every role (v1.12.66; 27 Dec 2026: "it is only for testing
accounts only not including the real users").

Google Play reviews RepLiT's location in the background and the responders'
location foreground service from videos and its own test accounts. Accounts
marked ``users.is_practice`` see only practice fires, and every other account
sees only real ones:

- a practice account's report makes or joins only a practice fire
  (``areas.is_practice``), and a real report only a real one (clustering);
- every list, count and live feed shows the viewer's own kind of fire
  (:func:`same_world_sql`, :func:`world_channel`);
- every alert about a fire goes only to accounts of the fire's kind
  (:func:`recipients_sql`);
- a fire of the other kind, asked for by its id, is not found
  (:func:`assert_same_world`).

Since v1.12.66 an Admin can be a testing one too, so what Admins look after is
kept apart the same way:

- organizations carry the mark as well (``organizations.is_practice``), and a
  testing Admin finds only those, their people and their equipment
  (:func:`org_kind_sql`);
- so are applications to join, National IDs, prank strikes, map requests and
  the action record (:func:`application_kind_sql`, :func:`asked_by_kind_sql`);
- the map is one for everybody, so a testing account looks at it and changes
  nothing (app/services/access.py);
- whoever a testing account makes is a testing account, and its sign-in starts
  with "testing." (:data:`ADDRESS_LEAD`).

The mark itself is set by hand, or taken over from whoever makes the account:
no request can ask for it.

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

# What a testing account's sign-in starts with: testing.bfp-pasay.admin1.
ADDRESS_LEAD = "testing."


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


def org_kind_sql(practice: bool, alias: str = "o") -> str:
    """SQL predicate: the organization (``public.organizations`` as ``alias``)
    is of this kind. Through to_jsonb: without migration 20261227090000 every
    organization is a real one."""
    return (
        f"coalesce((to_jsonb({alias}) ->> 'is_practice')::boolean, false) "
        f"is {_literal(bool(practice))}"
    )


def asked_by_kind_sql(practice: bool, column: str) -> str:
    """SQL predicate: the account whose id is in ``column`` is of this kind (an
    account that is gone counts as real)."""
    return (
        f"coalesce((select ku.is_practice from public.users ku where ku.id = {column}), "
        f"false) is {_literal(bool(practice))}"
    )


def application_kind_sql(practice: bool, alias: str = "r") -> str:
    """SQL predicate: the application to join (``public.affiliate_requests`` as
    ``alias``) is of this kind. A testing account's is a testing one, and so is
    one for an organization named "Testing ...": the public form has no account,
    and this way it can be tried as well."""
    return (
        f"(coalesce({alias}.organization_name, '') ~* '^\\s*testing\\M' "
        f"or exists (select 1 from public.users ku where ku.id = {alias}.requested_by "
        f"and ku.is_practice)) is {_literal(bool(practice))}"
    )


async def assert_same_kind_organization(db: Any, org_id: UUID, user: Any) -> None:
    """404 for an organization of the other kind, as if it did not exist. Nobody
    is kept from their own."""
    if org_id == getattr(user, "primary_org_id", None):
        return
    if not await db.fetchval(
        "select exists (select 1 from public.organizations o where o.id = $1 "
        f"and {org_kind_sql(is_practice(user))})",
        org_id,
    ):
        raise NotFoundError("Organization not found.")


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
