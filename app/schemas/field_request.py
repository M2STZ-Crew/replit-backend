"""On-scene requests, requests between organisations, and water readings
(v1.12.56, v1.12.57; PRD v13 §4.6.3, §4.7).

A Coordinator or Responder on scene asks their own organisation's Admins for
water, equipment, or backup from another agency (Figma RES-18, COO-20). An
Admin may ask another organisation's Admins for the same, on its own or to
pass an on-scene request on (ADM-41 to 44). A water reading records how much
water was left at a source after a unit drew from it, in 5% steps (Figma
RES-11, "Used a hydrant?").
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

FieldRequestKind = Literal["water", "equipment", "backup"]
Urgency = Literal["low", "medium", "high"]
# ``accepted`` answers a request from another organisation; ``done`` closes an
# on-scene one.
FieldRequestStatus = Literal[
    "sent", "acknowledged", "accepted", "declined", "done", "cancelled"
]
# The agencies a Need backup may ask for (public.agency_type).
BackupAgency = Literal["fire_volunteer", "bfp", "medical", "police", "barangay"]
WaterSourceType = Literal["hydrant", "cistern", "body_of_water"]


class FieldRequestCreate(BaseModel):
    """Need water, Need equipment or Need backup, as the sheet sends it."""

    kind: FieldRequestKind
    # Need water: the estimate as typed ("2,000 litres"). Rough is fine.
    amount: str | None = Field(default=None, max_length=80)
    # Need equipment: what is needed, in the sender's words.
    equipment: str | None = Field(default=None, max_length=500)
    # Need backup: whose Admins the sender's Admin should ask.
    backup_agency: BackupAgency | None = None
    urgency: Urgency = "medium"

    @model_validator(mode="after")
    def _one_kind(self) -> FieldRequestCreate:
        """Each kind carries its own field and only that one, trimmed."""
        amount = " ".join(self.amount.split()) if self.amount else None
        equipment = " ".join(self.equipment.split()) if self.equipment else None
        self.amount = amount or None
        self.equipment = equipment or None
        if self.kind == "water":
            if self.amount is None:
                raise ValueError("Say roughly how much water: litres or gallons.")
            self.equipment, self.backup_agency = None, None
        elif self.kind == "equipment":
            if self.equipment is None:
                raise ValueError("Say what equipment you need.")
            self.amount, self.backup_agency = None, None
        else:
            if self.backup_agency is None:
                raise ValueError("Pick the agency to ask for backup.")
            self.amount, self.equipment = None, None
        return self


class OrganizationRequestCreate(FieldRequestCreate):
    """One organisation's Admin asks another's (ADM-43 water, ADM-44 backup)."""

    area_id: UUID
    # Water and equipment are asked of one organisation. Backup goes to every
    # Admin of the agency picked, so it names none.
    to_organization_id: UUID | None = None
    # The on-scene request this passes on, when it answers one.
    passes_on: UUID | None = None

    @model_validator(mode="after")
    def _asks_someone(self) -> OrganizationRequestCreate:
        if self.kind == "backup":
            self.to_organization_id = None
        elif self.to_organization_id is None:
            raise ValueError("Choose which organization to ask.")
        return self


class FieldRequestAnswer(BaseModel):
    """An Admin's answer.

    On-scene requests: seen, done or declined. Requests from another
    organisation: seen, accepted or declined; the one that asked may take it
    back (``cancelled``). ``note`` says what is coming, or why not.
    """

    status: Literal["acknowledged", "accepted", "declined", "done", "cancelled"]
    note: str | None = Field(default=None, max_length=500)

    @field_validator("note")
    @classmethod
    def _trim(cls, value: str | None) -> str | None:
        return " ".join(value.split()) or None if value else None


class PassedOn(BaseModel):
    """An on-scene request as another organisation has it."""

    id: UUID
    organization_id: UUID
    organization_name: str | None = None
    status: FieldRequestStatus
    answer_note: str | None = None
    answered_at: datetime | None = None
    created_at: datetime


class FieldRequestItem(BaseModel):
    """One request, as the asker's screens and the Admins' consoles read it.

    ``to_organization_id`` is null for an on-scene request, which its own
    organisation's Admins answer; otherwise it names the organisation asked.
    """

    id: UUID
    area_id: UUID
    area_designation: str | None = None
    place_line: str | None = None
    area_status: str | None = None
    fire_type: str | None = None
    fire_subtype: str | None = None
    is_practice: bool = False
    kind: FieldRequestKind
    amount: str | None = None
    equipment: str | None = None
    backup_agency: str | None = None
    urgency: Urgency
    status: FieldRequestStatus
    requested_by: UUID | None = None
    requested_by_name: str | None = None
    requested_by_role: str | None = None
    # When the asker (else their organisation's first unit) arrived.
    on_scene_since: datetime | None = None
    organization_id: UUID
    organization_name: str | None = None
    organization_agency: str | None = None
    to_organization_id: UUID | None = None
    to_organization_name: str | None = None
    to_organization_agency: str | None = None
    # A request that passes on an on-scene one: which, and whose it was.
    passes_on: UUID | None = None
    on_behalf_of_name: str | None = None
    # An on-scene request passed on: to whom, and what each answered.
    passed_on: list[PassedOn] = Field(default_factory=list)
    answered_by: UUID | None = None
    answered_by_name: str | None = None
    answered_at: datetime | None = None
    answer_note: str | None = None
    created_at: datetime


class NearestWater(BaseModel):
    """A working water source near an incident (ADM-41, "Nearest water")."""

    source_type: WaterSourceType
    source_id: UUID
    name: str
    distance_m: int
    # operational, low_pressure or unknown; the rest are left out.
    status: str
    # How much it had left at the last reading, when one was taken.
    level_pct: int | None = None
    checked_at: datetime | None = None
    checked_by_organization: str | None = None


class WaterReadingCreate(BaseModel):
    """How much water was left at a source after drawing from it."""

    source_type: WaterSourceType
    source_id: UUID
    level_pct: int = Field(ge=0, le=100, multiple_of=5)
    note: str | None = Field(default=None, max_length=300)


class WaterReadingItem(BaseModel):
    """One reading, as the incident's screens and its CIAR read it."""

    id: UUID
    area_id: UUID
    source_type: WaterSourceType
    source_id: UUID
    level_pct: int
    note: str | None = None
    recorded_by: UUID | None = None
    recorded_by_name: str | None = None
    organization_name: str | None = None
    created_at: datetime
