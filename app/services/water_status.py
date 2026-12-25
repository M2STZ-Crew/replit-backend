"""A hydrant's or fire tank's status: Unverified, Functional or Non-functional
(v1.12.60).

25 Dec 2026: "downgrade hydrant from levels (0%, by 5% to 100%) to unverified
(and make all the hydrants unverified because they need to verify it),
functional, and non-functional only". Fire tanks follow the same rule; a river
or pond is only accessible or restricted.

Only a check on site says a source works: by a Fire Volunteer or BFP
coordinator or responder who went to look, or whose unit used it at a fire. A
check counts for six months, then the source is Unverified again. BFP's own
list (``hydrants.bfp_status``) stays on record and is not a check.

On the wire the three keep the names the app has always read: ``operational``,
``non_operational`` and ``unknown``.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.schemas.auth import AuthenticatedUser
from app.schemas.map_layer import CheckedStatus
from app.services.access import FIRE_AGENCIES
from app.services.audit import record_audit

_CHECK_LASTS = "interval '6 months'"

# The sources with a status, by the kind a water reading names: the table, and
# the word the audit log files its checks under.
CHECKED_SOURCES = {
    "hydrant": ("hydrants", "hydrant"),
    "cistern": ("underground_cisterns", "cistern"),
}


def verified_sql(table: str) -> str:
    """Whether the source was checked on site in the last six months."""
    return f"coalesce({table}.ground_truth_at > now() - {_CHECK_LASTS}, false)"


def status_sql(table: str) -> str:
    """What the last check found, while it counts; else ``unknown``."""
    return (
        f"case when {verified_sql(table)} "
        f"then coalesce({table}.ground_truth_status::text, 'unknown') else 'unknown' end"
    )


def check_columns(table: str) -> str:
    """Whether a source is verified, and who last checked it, when and with
    what note: the columns every list and answer carries."""
    return (
        f"{verified_sql(table)} as verified, "
        "ground_truth_by, ground_truth_at, ground_truth_notes, "
        f"(select u.full_name from public.users u where u.id = {table}.ground_truth_by) "
        "as checked_by_name, "
        "(select o.name from public.users u "
        "join public.organizations o on o.id = u.primary_org_id "
        f"where u.id = {table}.ground_truth_by) as checked_by_org"
    )


HYDRANT_COLS = (
    "id, code, latitude, longitude, address, bfp_status::text as bfp_status, bfp_synced_at, "
    f"ground_truth_status::text as ground_truth_status, {check_columns('hydrants')}, "
    f"{status_sql('hydrants')} as effective_status, source, is_active, created_at, updated_at"
)
CISTERN_COLS = (
    "id, name, code, latitude, longitude, capacity_liters, address, description, "
    f"{check_columns('underground_cisterns')}, "
    f"{status_sql('underground_cisterns')} as status, is_active, created_at, updated_at"
)


def checks_water(user: AuthenticatedUser) -> bool:
    """Who says whether a source works: Fire Volunteer and BFP coordinators and
    their responders, "when they reach it" (19 Nov 2026)."""
    return user.role in ("sub_admin", "response_team") and user.agency_type in FIRE_AGENCIES


async def save_check(
    conn: Any,
    request: Any,
    user: AuthenticatedUser,
    source_type: str,
    source_id: UUID,
    found: CheckedStatus | None,
    *,
    notes: str | None = None,
    area_id: UUID | None = None,
) -> bool:
    """Save what a check on site found, or take the check back (None); False
    when the source is not on the map. ``area_id`` is the fire it was used at,
    if that is how it was checked."""
    table, entity = CHECKED_SOURCES[source_type]
    before = await conn.fetchrow(
        f"select ground_truth_status::text as status from public.{table} "
        "where id = $1 for update",
        source_id,
    )
    if before is None:
        return False
    await conn.execute(
        f"""
        update public.{table}
           set ground_truth_status = $2::public.hydrant_status, ground_truth_by = $3,
               ground_truth_at = case when $2::text is null then null else now() end,
               ground_truth_notes = $4
         where id = $1
        """,
        source_id,
        found,
        None if found is None else user.id,
        notes,
    )
    await record_audit(
        conn,
        request,
        user,
        action=f"{entity}.override" if found else f"{entity}.override_cleared",
        entity_type=entity,
        entity_id=source_id,
        area_id=area_id,
        before_state={"ground_truth_status": before["status"]},
        after_state={"ground_truth_status": found},
        metadata={"notes": notes},
    )
    return True
