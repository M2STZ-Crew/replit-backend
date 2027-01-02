"""Area (incident cluster) schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class AreaSummary(BaseModel):
    """Compact area for list/map views."""

    id: UUID
    designation: str
    status: str
    centroid_lat: float
    centroid_lng: float
    report_count: int
    confidence_score: float
    confidence_band: str
    alarm_level: str | None = None
    # The alarm status (v1.12.49, app/services/alarm_status.py): when BFP set
    # the level, and when it was declared under control, while that is in
    # effect.
    alarm_level_set_at: datetime | None = None
    under_control_at: datetime | None = None
    reported_at: datetime
    updated_at: datetime


class AreaReportItem(BaseModel):
    """A report belonging to an area."""

    id: UUID
    device_lat: float
    device_lng: float
    has_exif: bool
    gps_discrepancy_flag: bool
    user_verified_percent: int
    created_at: datetime


class AreaDetail(AreaSummary):
    """Full area with confidence components, versioning, and member reports."""

    n_score: float
    s_score: float
    v_score: float
    parent_area_id: UUID | None = None
    # Which fire it goes on as, once merged: a crew's directions follow (v1.12.75).
    merged_into_area_id: UUID | None = None
    version: int
    # The alarm status for anyone (v1.12.49): the organisation, never the
    # person; and when the fire was out.
    alarm_level_set_by_org: str | None = None
    under_control_by_org: str | None = None
    resolved_at: datetime | None = None
    # When a unit closed it on scene as no fire (v1.12.59). A citizen's app is
    # told 'rejected' then (app/services/incident.py: status_for_citizen_app).
    declined_at: datetime | None = None
    # Empty for citizens (v1.12.75): only the teams see where each was sent from.
    reports: list[AreaReportItem] = Field(default_factory=list)
    # What is burning, once the first fire team on scene says (v1.12.38), and
    # the organisation of the team that said it.
    fire_type: str | None = None
    fire_subtype: str | None = None
    fire_type_set_at: datetime | None = None
    fire_type_org_name: str | None = None
    # The full place for detail screens (v1.12.45): "Near F. Victor Street,
    # Barangay 76 Zone 10, Pasay"; designation is the short form.
    place_line: str | None = None
    # While nobody has acknowledged it: how many phones and open consoles of the
    # fire service its alarm reached (v1.12.74). 0: none, so call 911.
    stations_reached: int | None = None

class AreaOverlapItem(BaseModel):
    """A pending overlap awaiting a Merge / Keep-Separate decision."""

    id: UUID
    area_a_id: UUID
    area_b_id: UUID
    area_a_designation: str
    area_b_designation: str
    distance_m: float
    expires_at: datetime
    created_at: datetime


class RequestAgenciesRequest(BaseModel):
    """Citizen request to add responder agencies to an incident they reported."""

    agencies: list[str] = Field(min_length=1, description="agency_type values to add.")


class AreaAgenciesResponse(BaseModel):
    """The merged agencies now requested on the citizen's report(s) for an area."""

    area_id: UUID
    agencies: list[str]
    message: str