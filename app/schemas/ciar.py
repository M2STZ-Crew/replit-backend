"""The CIAR and its corrections (v1.12.57; Figma ADM-62 to 66, COO-14 to 14d)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

CiarState = Literal["waiting", "writing", "failed", "ready"]


class CiarRow(BaseModel):
    """One line of the document: what it is, and what is on record for it."""

    key: str | None = Field(
        default=None, description="The field a correction names; null when it takes none."
    )
    label: str
    text: str


class CiarGroup(BaseModel):
    """Rows that belong together: one team's report, or the residents' reports."""

    title: str
    sub: str | None = None
    rows: list[CiarRow]


class CiarPart(BaseModel):
    """One of the six parts."""

    key: Literal["timeline", "scene", "evidence", "command", "resources", "narrative"]
    numeral: str
    title: str = Field(description="Its name in the list of parts.")
    heading: str = Field(description="Its heading in the document.")
    summary: str = Field(description="One line of what it holds, for a list of the parts.")
    rows: list[CiarRow] = Field(default_factory=list)
    groups: list[CiarGroup] = Field(default_factory=list)
    text: str | None = Field(default=None, description="Part VI: the AI's narrative.")


class CiarCorrection(BaseModel):
    """A correction on record beside the CIAR, which it does not change."""

    id: UUID
    at: datetime
    by_name: str | None = None
    by_role: str | None = None
    organization: str | None = None
    field: str
    label: str
    was: str | None = Field(default=None, description="What the CIAR says; null for its narrative.")
    now: str
    reason: str


class CorrectableField(BaseModel):
    """A field an Admin can correct, with what the CIAR says of it."""

    field: str
    label: str
    value: str | None = None


class CiarResponse(BaseModel):
    """An incident's CIAR, or where it stands while there is none."""

    area_id: UUID
    reference: str | None = Field(
        default=None, description="IR-2026-00142, from the first Post-Incident Report."
    )
    designation: str
    place_line: str | None = None
    status: str
    fire_type: str | None = None
    fire_subtype: str | None = None
    state: CiarState = Field(
        description=(
            "waiting: a team that joined has not sent its Post-Incident Report. "
            "writing: every report is in and the server is writing it. failed: the last "
            "try did not work; another is made every ten minutes, and the reports are "
            "safe. ready: locked, and the incident closed with it."
        )
    )
    reason: Literal["ai_error", "no_ai_key"] | None = Field(
        default=None, description="Why it failed."
    )
    waiting_on: list[str] = Field(
        default_factory=list, description="The teams still to send their report."
    )
    fire_out_at: datetime | None = None
    reports_filed: int = 0
    report_sent_at: datetime | None = Field(default=None, description="The last report filed.")
    report_sent_by: str | None = None
    lead_organization: str | None = Field(
        default=None, description="Whose acknowledgement was the first."
    )
    locked_at: datetime | None = None
    model: str | None = Field(default=None, description="The AI model that wrote Part VI.")
    parts: list[CiarPart] = Field(default_factory=list, description="Empty until it is ready.")
    corrections: list[CiarCorrection] = Field(default_factory=list)
    can_correct: bool = Field(
        default=False, description="The caller may put a correction on record."
    )
    correctable: list[CorrectableField] = Field(
        default_factory=list, description="What it can be about; empty when it cannot."
    )


class CorrectionCreate(BaseModel):
    """What an Admin says is wrong, and what is right (Figma ADM-65)."""

    field: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=2000)
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("field", "value", "reason", mode="before")
    @classmethod
    def _trim(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value
