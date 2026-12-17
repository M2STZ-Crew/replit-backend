"""On-scene requests and water readings (v1.12.56; PRD v13 §4.7).

A Coordinator or Responder on scene asks their own organisation's Admins for
water, equipment, or backup from another agency (Figma RES-18, COO-20). A
water reading records how much water was left at a source after a unit drew
from it, in 5% steps (Figma RES-11, "Used a hydrant?").
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

FieldRequestKind = Literal["water", "equipment", "backup"]
Urgency = Literal["low", "medium", "high"]
FieldRequestStatus = Literal["sent", "acknowledged", "done", "cancelled"]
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


class FieldRequestAnswer(BaseModel):
    """An Admin's answer: seen, or done."""

    status: Literal["acknowledged", "done"]


class FieldRequestItem(BaseModel):
    """One request, as the asker's screens and their Admin's console read it."""

    id: UUID
    area_id: UUID
    area_designation: str | None = None
    place_line: str | None = None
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
    organization_id: UUID
    organization_name: str | None = None
    answered_by: UUID | None = None
    answered_by_name: str | None = None
    answered_at: datetime | None = None
    created_at: datetime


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
