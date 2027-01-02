"""Affiliate organization directory schemas (admin web "Affiliate Organizations").

Read-only views over public.organizations plus their personnel (public.users by
primary_org_id). Equipment is served by the existing /equipment endpoint.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import City
from app.schemas.team import AdminCoordinator


class OrganizationSummary(BaseModel):
    """An affiliate organization with personnel/equipment counts."""

    id: UUID
    name: str
    agency_type: str
    description: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    address: str | None = None
    is_active: bool
    # The central hub (Barangay 76): its Admins also review affiliates and IDs.
    is_central_hub: bool = False
    personnel_count: int = 0
    equipment_count: int = 0
    created_at: datetime
    # Standing (v1.12.28): active, suspended (frozen) or revoked (soft-deleted,
    # restorable until restorable_until). app/api/routes/affiliate_standing.py.
    standing: str = "active"
    standing_reason: str | None = None
    standing_note: str | None = None
    standing_changed_at: datetime | None = None
    restorable_until: datetime | None = None
    # Admins who could answer a request (v1.12.57): with none, nobody would.
    admin_count: int = 0
    # Since when its Admin is away from the console; null while available.
    away_since: datetime | None = None
    # The city it stands in (v1.12.69): alerted first to that city's fires. Null:
    # to every fire.
    city: str | None = None


class CrewAtFire(BaseModel):
    """A fire that an organization's crews are going to, or at."""

    area_id: UUID
    designation: str
    people: int
    on_scene: bool


class CityUpdate(BaseModel):
    """The city an organization stands in."""

    city: City


class OrganizationCity(BaseModel):
    """Where an organization stands."""

    organization_id: UUID
    city: str


class AvailabilityUpdate(BaseModel):
    """The Admin's own switch: away from the console, or back (ADM-71)."""

    away: bool


class OrganizationAvailability(BaseModel):
    """Whether an organisation's Admin is at the console."""

    organization_id: UUID
    away_since: datetime | None = None


class OrganizationMember(BaseModel):
    """A personnel record (a user assigned to the organization).

    The account fields after ``badge`` are filled for an Admin reading its
    organisation's roster (GET /organizations/{id}/personnel): what the
    Accounts screen lists and acts on. The mobile members list leaves them out.
    """

    id: UUID
    full_name: str | None = None
    role: str
    agency_type: str | None = None
    verified_percent: int = 0
    badge: str | None = None
    email: str | None = None
    title: str | None = None
    is_active: bool = True
    created_at: datetime | None = None
    created_by_name: str | None = None
    deactivated_at: datetime | None = None
    phone: Literal["rings", "quiet", "none"] | None = Field(
        default=None,
        description="Whether a new incident would ring for them (v1.12.74): on a "
        "signed-in phone, on none because its alerts are off, or they have none.",
    )


class CoordinatorCreateRequest(BaseModel):
    """An Admin creates a Coordinator for its organisation (PRD §4.6.4, pass 6 A49).

    The sign-in address is made from the name, the organisation's agency and
    the role (obryan.fircor@replit.com; app/services/responder_accounts.py).
    ``personal_email`` is the Coordinator's own, where the link that confirms it
    and sets their password goes, and later password resets: @replit.com has no
    mailboxes. ``organization_id`` is for the system Admin, which belongs to no
    organisation; an organisation's Admin always creates into its own.
    """

    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(min_length=1, max_length=60, description="The full surname.")
    personal_email: EmailStr
    title: str | None = Field(default=None, max_length=80)
    mobile: str | None = Field(default=None, max_length=32)
    organization_id: UUID | None = None


class CoordinatorCreateResult(BaseModel):
    """The new Coordinator, and whether the email to their personal address went out."""

    coordinator: AdminCoordinator
    personal_email: str | None = None
    invite_email_sent: bool = False
    detail: str | None = None


class CoordinatorEmailPreview(BaseModel):
    """The address a new Coordinator with this name would get."""

    email: str


# --------------------------------------------------------------------------- #
# An affiliate's standing (v1.12.28)
# --------------------------------------------------------------------------- #
StandingReason = Literal[
    "misconduct",
    "inactive",
    "duplicate",
    "fraudulent_application",
    "organization_request",
    "other",
]


class StandingChange(BaseModel):
    """Suspend or revoke: why, from the list; a note, which "other" needs."""

    reason: StandingReason
    note: str | None = Field(default=None, max_length=1000)


class StandingRestore(BaseModel):
    """Restore: an optional note for the record."""

    note: str | None = Field(default=None, max_length=1000)


class OrganizationDelete(StandingChange):
    """Delete permanently: the reason, and the organisation's name typed out."""

    confirm_name: str = Field(min_length=1, max_length=200)


class OrganizationDeleted(BaseModel):
    """What a permanent delete removed."""

    id: UUID
    name: str
    accounts_deleted: int
