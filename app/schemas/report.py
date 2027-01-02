"""Incident report schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class ReportSubmitResponse(BaseModel):
    """Returned after a successful report submission."""

    id: UUID
    created_at: datetime
    has_exif: bool
    gps_discrepancy_m: float | None = None
    gps_discrepancy_flag: bool
    area_id: UUID
    area_designation: str
    message: str
    # A coordinator's or responder's report starts acknowledged by their
    # organisation (v1.12.44, 19 Nov 2026: "Acknowledged on sending").
    acknowledged: bool = False
    stations_reached: int | None = Field(
        default=None,
        description=(
            "How many phones and open consoles of the fire service the alarm reached "
            "(v1.12.74). 0: none, so call 911. Null: not known yet, or a crew's own report."
        ),
    )


class ReportResponse(BaseModel):
    """A citizen's own report, with signed media URLs and its incident's progress.

    Section 2.6 grants the General User tier "submit reports, view status", so the
    clustered area's designation and lifecycle status travel with the report — a
    reporter needs to know whether responders are on the way, not just that the
    upload succeeded. Nullable because clustering is what creates the link.
    """

    id: UUID
    device_lat: float
    device_lng: float
    has_exif: bool
    gps_discrepancy_m: float | None = None
    gps_discrepancy_flag: bool
    compass_bearing: float | None = None
    selected_agencies: list[str] = Field(default_factory=list)
    user_verified_percent: int
    photo_url: str | None = None
    video_url: str | None = None
    created_at: datetime

    area_id: UUID | None = None
    area_designation: str | None = Field(
        default=None,
        description="The fire's name, e.g. 'Near F. Victor Street' (v1.12.42; it was 'Area 1.2').",
    )
    area_status: str | None = Field(
        default=None,
        description=(
            "Lifecycle status of the clustered incident; one closed on scene as no "
            "fire is 'rejected' here, with area_declined_at set (v1.12.59)."
        ),
    )
    area_declined_at: datetime | None = Field(
        default=None, description="When a unit closed it on scene as no fire (v1.12.59)."
    )
    area_alarm_level: str | None = Field(
        default=None, description="BFP's alarm level on the incident (v1.12.49)."
    )
    area_under_control_at: datetime | None = Field(
        default=None, description="When it was declared under control, while in effect."
    )
    area_confidence_band: str | None = Field(
        default=None, description="high | medium | low, from the area confidence score."
    )
    stations_reached: int | None = Field(
        default=None,
        description=(
            "While nobody has acknowledged it: how many phones and open consoles of the "
            "fire service its alarm reached (v1.12.74). 0: none, so call 911. Null: not "
            "known, or no longer of interest."
        ),
    )