"""Admin user-management and verification-review schemas (Section 6 RBAC)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, model_validator

UserRoleLiteral = Literal["admin", "sub_admin", "response_team", "general_user"]
AgencyLiteral = Literal["fire_volunteer", "bfp", "barangay", "medical", "police"]


class AdminCreateUserRequest(BaseModel):
    """Admin-create a user with an assigned role and (for staff) an agency."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=200)
    role: UserRoleLiteral
    agency_type: AgencyLiteral | None = None
    primary_org_id: UUID | None = None

    @model_validator(mode="after")
    def _check_agency_consistency(self) -> AdminCreateUserRequest:
        """Mirror the DB CHECK: staff roles need an agency; others must not have one."""
        is_staff_role = self.role in ("sub_admin", "response_team")
        if is_staff_role and self.agency_type is None:
            raise ValueError("agency_type is required for sub_admin and response_team roles.")
        if not is_staff_role and self.agency_type is not None:
            raise ValueError("agency_type must be empty for admin and general_user roles.")
        return self


class WaitingVerification(BaseModel):
    """One person in the list of those waiting for a review."""

    id: UUID
    user_id: UUID
    full_name: str | None = None
    type: str
    submitted_at: datetime


class WaitingVerifications(BaseModel):
    """A page of the list, the longest waiting first."""

    total: int
    items: list[WaitingVerification]


class PendingVerification(WaitingVerification):
    """Everything about one of them, with links to the photos that soon run out."""

    email: str | None = None
    date_of_birth: date | None = Field(
        default=None, description="As entered in the app, to compare with the ID."
    )
    status: str
    provider: str | None = None
    seen: str = Field(description="What is in front of the reviewer. A decision names it.")
    id_image_url: str | None = None
    selfie_image_url: str | None = None
    qr_image_url: str | None = None
    qr_download_url: str | None = Field(
        default=None, description="The QR photo as a file, to upload to PhilSys Check."
    )


class VerificationApproveRequest(BaseModel):
    """What the reviewer vouches for by approving a National ID."""

    philsys_result: Literal["verified"] = Field(
        description="PhilSys Check said 'PhilID/ePhilID has been Verified' for this QR code."
    )
    seen: str | None = Field(default=None, max_length=64)


class VerificationReviewRequest(BaseModel):
    """Why a verification was rejected. The citizen reads the notes in the app."""

    notes: str | None = Field(default=None, max_length=1000)
    seen: str | None = Field(default=None, max_length=64)
    philsys_result: Literal["deactivated", "unreadable"] | None = Field(
        default=None,
        description=(
            "What PhilSys Check said, if that is why. PSA asks relying parties to "
            "record a failed check, in case the citizen reports non-acceptance."
        ),
    )


# v11 removed Admin's manual routing (Section 2.6.2), and RouteTarget /
# RouteIncidentRequest with it. Routing followed the reporter's
# selected_agencies anyway, so Admin re-stating it added a step without adding
# information.
