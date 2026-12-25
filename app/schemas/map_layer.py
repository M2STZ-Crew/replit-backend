"""Map-layer schemas (Phase 12, Section 7 #22-#26): hydrants, evacuation sites,
risk zones, bodies of water, underground cisterns, and fire stations, police
stations and hospitals (v1.12.60)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

# What a check on site finds: Functional or Non-functional. Every map shows one
# of the two while it counts, else unknown, Unverified (v1.12.60,
# app/services/water_status.py).
CheckedStatus = Literal["operational", "non_operational"]
# What it could also say before v1.12.60, as app 2.0.3 still sends it.
_BEFORE_1_12_60: dict[str, CheckedStatus] = {
    "low_pressure": "operational",
    "no_access": "non_operational",
    "under_maintenance": "non_operational",
}
RiskLevel = Literal["low", "medium", "high", "critical"]


class CheckedSource(BaseModel):
    """What a hydrant or fire tank says of its last check on site. For staff: a
    citizen's copy carries none of it."""

    ground_truth_by: UUID | None = None
    ground_truth_at: datetime | None = None
    ground_truth_notes: str | None = None
    # Who checked it (v1.12.43): "checked by BFP Pasay".
    checked_by_name: str | None = None
    checked_by_org: str | None = None
    # Checked in the last 6 months (v1.12.46); Unverified on every map until then.
    verified: bool = False


# --------------------------------------------------------------------------- #
# Hydrants
# --------------------------------------------------------------------------- #
class HydrantCreate(BaseModel):
    """Create a hydrant: Unverified until someone checks it on site."""

    code: str | None = Field(default=None, max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    address: str | None = Field(default=None, max_length=500)
    source: str = Field(default="manual", max_length=100)
    is_active: bool = True


class HydrantUpdate(BaseModel):
    """Patch a hydrant's place and code (its status is a check's to say)."""

    code: str | None = Field(default=None, max_length=100)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    address: str | None = Field(default=None, max_length=500)
    source: str | None = Field(default=None, max_length=100)
    is_active: bool | None = None


class HydrantResponse(CheckedSource):
    """A hydrant row; effective_status is what every map shows: Unverified
    until a check on site (v1.12.60)."""

    id: UUID
    code: str | None = None
    latitude: float
    longitude: float
    address: str | None = None
    # What BFP's own list said, on record only.
    bfp_status: str
    bfp_synced_at: datetime | None = None
    ground_truth_status: str | None = None
    effective_status: str
    source: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


# --------------------------------------------------------------------------- #
# Evacuation sites
# --------------------------------------------------------------------------- #
class EvacuationSiteCreate(BaseModel):
    """Create an evacuation site.

    A fire can need a shelter in the next city (v10 Section 2.4), so ``city``
    records where each one is; without it, Metro Manila (v1.12.57). The
    response's ``outside_pasay`` is generated from it by the database, for the
    app versions before 2.0.2 that mark those sites.
    """

    name: str = Field(min_length=1, max_length=200)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    capacity: int | None = Field(default=None, ge=0)
    address: str | None = Field(default=None, max_length=500)
    contact_info: str | None = Field(default=None, max_length=500)
    city: str = Field(default="Metro Manila", min_length=1, max_length=100)
    is_active: bool = True
    has_roof: bool = True


class EvacuationSiteUpdate(BaseModel):
    """Patch an evacuation site."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    capacity: int | None = Field(default=None, ge=0)
    address: str | None = Field(default=None, max_length=500)
    contact_info: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None
    has_roof: bool | None = None

    @model_validator(mode="after")
    def _city_cannot_be_cleared(self) -> EvacuationSiteUpdate:
        """Omit city to keep it; an explicit null would violate the NOT NULL column."""
        if "city" in self.model_fields_set and self.city is None:
            raise ValueError("city cannot be cleared; omit it to leave it unchanged.")
        return self


class EvacuationSiteResponse(BaseModel):
    """An evacuation site row."""

    id: UUID
    name: str
    latitude: float
    longitude: float
    capacity: int | None = None
    address: str | None = None
    contact_info: str | None = None
    city: str = "Metro Manila"
    outside_pasay: bool = False
    is_active: bool
    created_at: datetime
    updated_at: datetime
    # An open court is a site too (v1.12.60): every map marks it "No roof".
    has_roof: bool = True


# --------------------------------------------------------------------------- #
# Fire stations, police stations and hospitals (v1.12.60)
# --------------------------------------------------------------------------- #
FacilityKind = Literal["fire_station", "police_station", "hospital"]


class FacilityCreate(BaseModel):
    """Add a fire station, police station or hospital to the map."""

    kind: FacilityKind
    name: str = Field(min_length=1, max_length=200)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    address: str | None = Field(default=None, max_length=500)
    city: str = Field(default="Metro Manila", min_length=1, max_length=100)
    is_active: bool = True


class FacilityUpdate(BaseModel):
    """Patch a fire station, police station or hospital."""

    kind: FacilityKind | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None


class FacilityResponse(BaseModel):
    """A fire station, police station or hospital row."""

    id: UUID
    kind: FacilityKind
    name: str
    latitude: float
    longitude: float
    address: str | None = None
    city: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


# --------------------------------------------------------------------------- #
# Risk zones
# --------------------------------------------------------------------------- #
# A new risk zone's circle until the Admin sets one (migration 20261024090100).
RISK_ZONE_RADIUS_M = 150.0


class RiskZoneCreate(BaseModel):
    """Create a risk zone (representative centroid required; polygon optional)."""

    barangay: str = Field(min_length=1, max_length=200)
    name: str | None = Field(default=None, max_length=200)
    risk_level: RiskLevel = "medium"
    description: str | None = Field(default=None, max_length=2000)
    centroid_lat: float = Field(ge=-90, le=90)
    centroid_lng: float = Field(ge=-180, le=180)
    radius_m: float = Field(
        default=RISK_ZONE_RADIUS_M, ge=10, le=5000,
        description="The zone's circle around its centre, in metres.",
    )
    area_geojson: str | None = Field(default=None, description="GeoJSON Polygon geometry.")


class RiskZoneUpdate(BaseModel):
    """Patch a risk zone."""

    barangay: str | None = Field(default=None, min_length=1, max_length=200)
    name: str | None = Field(default=None, max_length=200)
    risk_level: RiskLevel | None = None
    description: str | None = Field(default=None, max_length=2000)
    centroid_lat: float | None = Field(default=None, ge=-90, le=90)
    centroid_lng: float | None = Field(default=None, ge=-180, le=180)
    radius_m: float | None = Field(default=None, ge=10, le=5000)
    area_geojson: str | None = None


class RiskZoneResponse(BaseModel):
    """A risk zone row; area returned as GeoJSON when present."""

    id: UUID
    barangay: str
    name: str | None = None
    risk_level: str
    description: str | None = None
    centroid_lat: float
    centroid_lng: float
    radius_m: float = RISK_ZONE_RADIUS_M
    area_geojson: str | None = None
    created_at: datetime
    updated_at: datetime


# --------------------------------------------------------------------------- #
# Bodies of water
# --------------------------------------------------------------------------- #
class BodyOfWaterCreate(BaseModel):
    """Create a body of water (firefighting water source)."""

    name: str = Field(min_length=1, max_length=200)
    water_type: str | None = Field(default=None, max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    is_accessible: bool = True
    description: str | None = Field(default=None, max_length=2000)
    area_geojson: str | None = Field(default=None, description="GeoJSON Polygon geometry.")


class BodyOfWaterUpdate(BaseModel):
    """Patch a body of water."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    water_type: str | None = Field(default=None, max_length=100)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    is_accessible: bool | None = None
    description: str | None = Field(default=None, max_length=2000)
    area_geojson: str | None = None
    # Switched off, kept on record (v1.12.43), as hydrants and cisterns are.
    is_active: bool | None = None


class BodyOfWaterResponse(BaseModel):
    """A body-of-water row; area returned as GeoJSON when present."""

    id: UUID
    name: str
    water_type: str | None = None
    latitude: float
    longitude: float
    is_accessible: bool
    description: str | None = None
    area_geojson: str | None = None
    created_at: datetime
    updated_at: datetime
    is_active: bool = True


# --------------------------------------------------------------------------- #
# Underground cisterns
# --------------------------------------------------------------------------- #
class CisternCreate(BaseModel):
    """Create an underground cistern: Unverified until someone checks it."""

    name: str | None = Field(default=None, max_length=200)
    code: str | None = Field(default=None, max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    capacity_liters: int | None = Field(default=None, ge=0)
    address: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool = True


class CisternUpdate(BaseModel):
    """Patch an underground cistern."""

    name: str | None = Field(default=None, max_length=200)
    code: str | None = Field(default=None, max_length=100)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    capacity_liters: int | None = Field(default=None, ge=0)
    address: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None


class CisternResponse(CheckedSource):
    """An underground cistern (fire tank) row; status follows a hydrant's rule
    (v1.12.60): Unverified until a check on site."""

    id: UUID
    name: str | None = None
    code: str | None = None
    latitude: float
    longitude: float
    capacity_liters: int | None = None
    status: str
    address: str | None = None
    description: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class WaterCheckRequest(BaseModel):
    """What someone who checked a hydrant or fire tank on site found."""

    status: CheckedStatus
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("status", mode="before")
    @classmethod
    def _as_before_1_12_60(cls, value: Any) -> Any:
        """App 2.0.3 can still say low pressure, no access or under maintenance."""
        return _BEFORE_1_12_60.get(value, value) if isinstance(value, str) else value


class HydrantImportResult(BaseModel):
    """Summary of a BFP hydrant CSV import."""

    created: int
    updated: int
    errors: list[str] = Field(default_factory=list)