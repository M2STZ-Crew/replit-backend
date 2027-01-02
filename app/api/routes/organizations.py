"""Affiliate organization directory endpoints.

Read-only views over public.organizations and their personnel (public.users by
primary_org_id) for the admin web "Affiliate Organizations" directory. Equipment
for an organization is read via the existing /equipment endpoint.

/organizations/mine/members is the one staff-facing route: a team captain's own
people, which the Post-Incident Report offers to pick the driver and roster
from instead of having names typed.

Every Admin may list the organisations on the network. An organisation's
people are read by its own Admin, by the central hub (which reviews
affiliates) and by the system Admin (pass 6 A00: Accounts — "creates own
Coordinators"). A testing Admin reads testing organisations, every other Admin
the real ones (v1.12.66).
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request

from app.api.deps import AdminUser, DatabaseDep, StaffUser
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.realtime.events import broadcast_availability
from app.schemas.organization import (
    AvailabilityUpdate,
    CityUpdate,
    OrganizationAvailability,
    OrganizationCity,
    OrganizationMember,
    OrganizationSummary,
)
from app.services.access import ALL_ORGANIZATIONS, admin_access
from app.services.audit import record_audit
from app.services.practice import (
    assert_same_kind_organization,
    org_kind_sql,
    recipients_sql,
)
from app.services.push_tokens import PHONE

log = get_logger(__name__)

router = APIRouter(prefix="/organizations", tags=["organizations"])

_ORG_COLS = (
    "o.id, o.name, o.agency_type::text as agency_type, o.description, "
    "o.contact_email, o.contact_phone, o.address, o.is_active, o.created_at, "
    # Through to_jsonb: false on a database without migration 20261023180000.
    "coalesce((to_jsonb(o) ->> 'is_central_hub')::boolean, false) as is_central_hub, "
    "(select count(*) from public.users u where u.primary_org_id = o.id) "
    "as personnel_count, "
    "(select count(*) from public.equipment e where e.organization_id = o.id) "
    "as equipment_count, "
    # Standing (v1.12.28), through to_jsonb: 'active' on a database without
    # migration 20261112120000.
    "coalesce(to_jsonb(o) ->> 'standing', 'active') as standing, "
    "to_jsonb(o) ->> 'standing_reason' as standing_reason, "
    "to_jsonb(o) ->> 'standing_note' as standing_note, "
    "(to_jsonb(o) ->> 'standing_changed_at')::timestamptz as standing_changed_at, "
    "case when to_jsonb(o) ->> 'standing' = 'revoked' "
    "     then (to_jsonb(o) ->> 'standing_changed_at')::timestamptz + interval '30 days' "
    "end as restorable_until, "
    # Away from the console (v1.12.57): null without migration 20261224090000.
    "(to_jsonb(o) ->> 'away_since')::timestamptz as away_since, "
    # Where it stands (v1.12.69): null without migration 20261229090000.
    "to_jsonb(o) ->> 'city' as city"
)


@router.get(
    "",
    response_model=list[OrganizationSummary],
    summary="List affiliate organizations (admin)",
)
async def list_organizations(
    admin: AdminUser, db: DatabaseDep
) -> list[OrganizationSummary]:
    """List every affiliate organization with personnel + equipment counts, how
    many of its Admins could answer a request, and whether it is away."""
    rows = await db.fetch(
        f"select {_ORG_COLS}, "
        "(select count(*) from public.users au where au.primary_org_id = o.id "
        "and au.role = 'admin' and au.is_active "
        f"and {recipients_sql(admin.is_practice, 'au')}) as admin_count "
        f"from public.organizations o where {org_kind_sql(admin.is_practice)} order by o.name"
    )
    return [OrganizationSummary.model_validate(dict(r)) for r in rows]


@router.put(
    "/mine/availability",
    response_model=OrganizationAvailability,
    summary="Admin: say my organization is away from the console, or back",
)
async def set_my_availability(
    payload: AvailabilityUpdate, request: Request, admin: AdminUser, db: DatabaseDep
) -> OrganizationAvailability:
    """Away from keyboard (ADM-71): only the Admin's own switch sets it.

    Other Admins see the organisation greyed out with an AFK chip (a testing
    one's, testing Admins). Nothing is blocked: requests still reach it, and its
    Coordinators still acknowledge.
    """
    access = admin_access(admin)
    if access is None or access.organization_id is None:
        raise ConflictError(
            "The system account belongs to no organization, so it is never away.",
            error_code="no_organization",
        )
    org_id = access.organization_id
    async with db.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            "select away_since from public.organizations where id = $1 for update", org_id
        )
        if row is None:
            raise NotFoundError("Organization not found.")
        since = row["away_since"]
        changed = (since is not None) != payload.away
        if changed:
            since = await conn.fetchval(
                """
                update public.organizations
                   set away_since = case when $2 then now() end,
                       away_by = case when $2 then $3::uuid end
                 where id = $1
                returning away_since
                """,
                org_id,
                payload.away,
                admin.id,
            )
            await record_audit(
                conn, request, admin,
                action="organization.away" if payload.away else "organization.available",
                entity_type="organization", entity_id=org_id,
                metadata={"organization": access.organization_name},
            )
    if changed:
        log.info("organization_availability", organization_id=str(org_id), away=payload.away)
        await broadcast_availability(org_id, since, admin.is_practice)
    return OrganizationAvailability(organization_id=org_id, away_since=since)


@router.put(
    "/{org_id}/city",
    response_model=OrganizationCity,
    summary="Admin: say which city an organization stands in",
)
async def set_city(
    org_id: UUID, payload: CityUpdate, request: Request, admin: AdminUser, db: DatabaseDep
) -> OrganizationCity:
    """Its stations are alerted first to the fires of that city and of any close
    to it (v1.12.69, app/services/alert_reach.py). Its own Admin says it; the
    central hub and the system Admin may for any organization."""
    access = admin_access(admin)
    if access is None or not (
        access.can(ALL_ORGANIZATIONS)
        or (access.permissions and access.organization_id == org_id)
    ):
        raise ForbiddenError("You can set the city of your own organization only.")
    await assert_same_kind_organization(db, org_id, admin)
    async with db.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            "select name, city from public.organizations where id = $1 for update", org_id
        )
        if row is None:
            raise NotFoundError("Organization not found.")
        if row["city"] != payload.city:
            await conn.execute(
                "update public.organizations set city = $2 where id = $1", org_id, payload.city
            )
            await record_audit(
                conn, request, admin,
                action="organization.city",
                entity_type="organization", entity_id=org_id,
                before_state={"city": row["city"]},
                after_state={"city": payload.city},
                metadata={"organization": row["name"]},
            )
            log.info("organization_city", organization_id=str(org_id), city=payload.city)
    return OrganizationCity(organization_id=org_id, city=payload.city)


# A name to show for every member: accounts made before names were required
# have none, and a blank row cannot be picked.
_MEMBER_COLS = (
    "id, coalesce(nullif(btrim(full_name), ''), split_part(email, '@', 1), 'Member') "
    "as full_name, role::text as role, agency_type::text as agency_type, "
    "verified_percent, badge::text as badge"
)


@router.get(
    "/mine/members",
    response_model=list[OrganizationMember],
    summary="List the members of my organization (staff)",
)
async def list_my_members(user: StaffUser, db: DatabaseDep) -> list[OrganizationMember]:
    """The caller's own organization, and nobody else: captains first, then
    responders, by name.

    This is what the Post-Incident Report offers for the driver and the roster,
    so it is strictly the coordinator's organization. It used to fall back to
    every staff account in the agency when the caller had no organization,
    which offered a captain people from other teams; an account with no
    organization now gets an empty list. Admin belongs to no team and reads any
    roster through /organizations/{id}/personnel.
    """
    if user.primary_org_id is None:
        return []
    rows = await db.fetch(
        f"select {_MEMBER_COLS} from public.users "
        "where primary_org_id = $1 and role in ('sub_admin', 'response_team') "
        "order by case role::text when 'sub_admin' then 0 else 1 end, full_name nulls last",
        user.primary_org_id,
    )
    return [OrganizationMember.model_validate(dict(r)) for r in rows]


@router.get(
    "/{org_id}/personnel",
    response_model=list[OrganizationMember],
    summary="List an organization's personnel (admin)",
)
async def list_org_personnel(
    org_id: UUID, admin: AdminUser, db: DatabaseDep
) -> list[OrganizationMember]:
    """List the users assigned to an organization (its roster).

    An organisation's Admin reads its own; the central hub and the system Admin
    read any (affiliate review opens an organisation's people).
    """
    access = admin_access(admin)
    if access is not None and not access.can(ALL_ORGANIZATIONS):
        if access.organization_id != org_id:
            raise ForbiddenError("You can see the people of your own organization only.")
    await assert_same_kind_organization(db, org_id, admin)
    rows = await db.fetch(
        f"""
        {PERSONNEL_SELECT}
        where u.primary_org_id = $1
        order by
            case u.role::text
                when 'admin' then 0
                when 'sub_admin' then 1
                when 'response_team' then 2
                else 3
            end,
            u.full_name nulls last
        """,
        org_id,
    )
    return [OrganizationMember.model_validate(dict(r)) for r in rows]


# One person on an organisation's roster, as an Admin's Accounts screen shows
# them: the account, its title on the roster, whether it can sign in, and who
# made it. An Admin's own lists, which also say who is on a fire, are
# app/services/staff_admin.py's (v1.12.51).
PERSONNEL_SELECT = f"""
    select u.id,
           {PHONE},
           coalesce(nullif(btrim(u.full_name), ''), split_part(u.email, '@', 1), 'Member')
               as full_name,
           u.role::text as role, u.agency_type::text as agency_type,
           u.verified_percent, u.badge::text as badge,
           u.email, rr.title, u.is_active, u.created_at,
           cb.full_name as created_by_name, u.deactivated_at
    from public.users u
    left join public.org_roster rr
           on rr.organization_id = u.primary_org_id and rr.user_id = u.id
    left join public.users cb on cb.id = u.created_by
"""
