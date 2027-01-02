"""Incident lifecycle schemas (Phase 9, Section 9).

An "incident" is a public.areas row plus its dispatch + responder context. Reads
expose the 7 lifecycle timestamps and the current alarm level; the request bodies
drive status transitions and the dispatch / responder-GPS writes (Parts 2-4).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.services.fire_type import FireTypeValue


# --------------------------------------------------------------------------- #
# Read models
# --------------------------------------------------------------------------- #
class IncidentReportItem(BaseModel):
    """A member report contributing to an incident area."""

    id: UUID
    device_lat: float
    device_lng: float
    has_exif: bool
    gps_discrepancy_flag: bool
    user_verified_percent: int
    selected_agencies: list[str] = Field(default_factory=list)
    created_at: datetime
    # How exact the phone's place is, whether it was put on the map by hand, and
    # when a report that waited for a signal was written (v1.12.74).
    device_gps_accuracy_m: float | None = None
    place_by_hand: bool = False
    # An app on the phone made its place up (v1.12.75).
    place_mocked: bool = False
    written_at: datetime | None = None


class IncidentReportDetail(BaseModel):
    """A member report with reviewer context: reporter name + signed photo URL."""

    id: UUID
    reporter_id: UUID | None = None
    reporter_name: str | None = None
    photo_url: str | None = None
    device_lat: float
    device_lng: float
    has_exif: bool
    gps_discrepancy_flag: bool
    user_verified_percent: int
    selected_agencies: list[str] = Field(default_factory=list)
    notes: str | None = None
    created_at: datetime
    device_gps_accuracy_m: float | None = None
    place_by_hand: bool = False
    place_mocked: bool = False
    written_at: datetime | None = None
    # Prank strikes (v1.12.41): this report's, if staff marked it, and how many
    # its reporter has in effect, for weighing the report.
    strike_id: UUID | None = None
    strike_step: int | None = None
    strike_status: str | None = None
    reporter_strikes: int = 0


class AvailableResponder(BaseModel):
    """A response_team user a sub-admin can dispatch (for the dispatch crew picker)."""

    id: UUID
    full_name: str | None = None
    agency_type: str | None = None
    organization_id: UUID | None = None
    is_busy: bool = False  # has an active dispatch to any incident
    on_this_incident: bool = False  # already actively dispatched to this incident


class IncidentStats(BaseModel):
    """Counters for the responder dashboard (visibility / agency scoped)."""

    active_incidents: int = 0
    pending_verify: int = 0
    units_deployed: int = 0
    units_standby: int = 0
    # Fire out, and a team still owes its Post-Incident Report — the captain's
    # tray (v10 §2.5). Not the ones that only wait for their CIAR (v1.12.57).
    pending_reports: int = 0


class IncidentAlertStep(BaseModel):
    """A step in which a fire alerted stations (v1.12.69, app/services/alert_reach.py):
    its own city first, then the cities around it, then all of Metro Manila."""

    reach: int
    # All of Metro Manila; otherwise the cities, the fire's own first.
    everyone: bool = False
    cities: list[str] = Field(default_factory=list)
    # Only of agencies asked for after the first alert: which (v1.12.71).
    agencies: list[str] = Field(default_factory=list)
    # new, no_place, unacknowledged, nobody_going, alarm, more_units or backup;
    # asked, the first of such agencies'.
    reason: str
    alerted_at: datetime | None = None


class IncidentSummary(BaseModel):
    """Compact incident for the operational feed (visibility-filtered)."""

    id: UUID
    designation: str
    status: str
    # A practice fire (v1.12.54), seen only by practice accounts.
    is_practice: bool = False
    centroid_lat: float
    centroid_lng: float
    report_count: int
    confidence_score: float
    confidence_band: str
    alarm_level: str | None = None
    # The alarm status (v1.12.49): who set the level and when, and when it was
    # declared under control, while that is in effect.
    alarm_level_set_by: UUID | None = None
    alarm_level_set_at: datetime | None = None
    under_control_at: datetime | None = None
    active_dispatch_count: int = 0
    reported_at: datetime
    verified_at: datetime | None = None
    dispatched_at: datetime | None = None
    en_route_at: datetime | None = None
    arrived_at: datetime | None = None
    resolved_at: datetime | None = None
    post_incident_report_at: datetime | None = None
    closed_at: datetime | None = None
    rejected_at: datetime | None = None
    merged_at: datetime | None = None
    # A unit on scene found no fire (v1.12.56).
    declined_at: datetime | None = None
    updated_at: datetime
    # Agencies the reporters asked for (union over member reports), the ones
    # Admin has routed it to, and the observer agencies that pressed Accept.
    requested_agencies: list[str] = Field(default_factory=list)
    routed_agencies: list[str] = Field(default_factory=list)
    accepted_agencies: list[str] = Field(default_factory=list)
    # The organisations that acknowledged it. An Admin console shows "Acknowledged"
    # for its own organisation from this: an agency can have many teams.
    accepted_organization_ids: list[UUID] = Field(default_factory=list)
    # The organisations with somebody on the way or on scene (v1.12.70). Only
    # they, and the central hub, press fire codes on it and ask BFP to raise its
    # alarm: the console offers both from this.
    going_organization_ids: list[UUID] = Field(default_factory=list)
    # Routing rows, all agencies and teams. Changes whenever Admin routes more,
    # so a console can tell "routed to another team" from "now routed to mine".
    route_count: int = 0
    # What is burning, set on scene (PRD v14 §4.5.3, v1.12.27); null until
    # then. Values: app/services/fire_type.py.
    fire_type: str | None = None
    fire_subtype: str | None = None
    fire_type_set_at: datetime | None = None
    # The full place for detail screens (v1.12.45): "Near F. Victor Street,
    # Barangay 76 Zone 10, Pasay"; designation is the short form alerts use.
    place_line: str | None = None
    # At post_incident_report with every report in: nobody owes one, and the
    # incident closes when its CIAR is attached (v1.12.57).
    ciar_pending: bool = False
    # The city it is in (v1.12.69); null outside Metro Manila.
    city: str | None = None
    # Whether it has alerted the reader's station. False is a fire of another
    # city: listed without a sound until it needs help. Null where nobody in
    # particular reads it (a live message), or it could not be told: as true.
    alerted: bool | None = None
    # When it did, for a console opened since; null: at its report, or not yet.
    alerted_at: datetime | None = None
    # Which stations it has alerted, step by step; empty: every one, as before.
    alerts: list[IncidentAlertStep] = Field(default_factory=list)
    # v1.12.74, app/services/report_facts.py. How many metres off its place may
    # be, while no report of it is exact; null: exact, or not known.
    place_exact_to_m: int | None = None
    # Nobody but a hand on the map says where it is.
    place_by_hand: bool = False
    # Nobody but a fake-GPS app does (v1.12.75).
    place_mocked: bool = False
    # Every report of it waited for a signal: when the last one was written.
    written_at: datetime | None = None


class ClosedIncidents(BaseModel):
    """A page of the closed incidents a search finds, the newest first (v1.12.75)."""

    total: int
    # How many it finds of each confidence, whichever of them is listed.
    bands: dict[str, int]
    items: list[IncidentSummary]


class IncidentRoute(BaseModel):
    """One Admin routing decision on an incident, and its observer Accept (v10 §2.6)."""

    id: UUID
    agency: str
    organization_id: UUID | None = None
    organization_name: str | None = None
    routed_by: UUID | None = None
    routed_by_name: str | None = None
    routed_at: datetime
    accepted_by: UUID | None = None
    accepted_by_name: str | None = None
    accepted_at: datetime | None = None


class IncidentFireCode(BaseModel):
    """A fire code pressed on this incident (v1.12.46): what, when, by whom."""

    code_number: str
    name: str
    description: str | None = None
    pressed_at: datetime
    pressed_by_name: str | None = None
    pressed_by_org: str | None = None
    pressed_by_role: str | None = None


class IncidentAcceptance(BaseModel):
    """One Accept on an incident (v11 Section 2.5.1): who committed, for which agency.

    The first is the Accept that verified the incident and sent responders;
    each later one is another agency saying it is coming too. ``agency`` is null
    for an Admin, who accepts for the system rather than for a team.
    """

    agency: str | None = None
    user_id: UUID
    user_name: str | None = None
    organization_id: UUID | None = None
    organization_name: str | None = None
    is_first: bool = False
    accepted_at: datetime


# What a unit found instead of a fire (Figma RES-15).
DeclineCategory = Literal["prank", "already_extinguished", "wrong_address", "other"]


class DeclineSummary(BaseModel):
    """Declined on scene (v1.12.56, Figma RES-17): the decline report as every
    organisation that saw the incident reads it. The photo itself is not sent
    here; ``has_photo`` says whether one was attached."""

    category: DeclineCategory
    narrative: str
    has_photo: bool = False
    declined_at: datetime
    declined_by_name: str | None = None
    declined_by_org: str | None = None


class WaitingTeam(BaseModel):
    """A team that still owes its Post-Incident Report."""

    team_id: UUID
    name: str


class IncidentDetail(IncidentSummary):
    """Full incident with confidence components, accountability, and member reports."""

    n_score: float
    s_score: float
    v_score: float
    version: int
    parent_area_id: UUID | None = None
    verified_by: UUID | None = None
    verified_by_name: str | None = None
    # The team the verifier verified it for, as it was when they pressed Verify
    # (app/services/verifier.py); agency is null for an Admin.
    verified_by_organization: str | None = None
    verified_by_agency: str | None = None
    resolved_by: UUID | None = None
    resolved_by_name: str | None = None
    closed_by: UUID | None = None
    closed_by_name: str | None = None
    rejected_by: UUID | None = None
    rejected_by_name: str | None = None
    rejection_reason: str | None = None
    merged_by: UUID | None = None
    merged_by_name: str | None = None
    merged_into_area_id: UUID | None = None
    # Who is behind the alarm status, for staff (v1.12.49).
    alarm_level_set_by_name: str | None = None
    alarm_level_set_by_org: str | None = None
    under_control_by_name: str | None = None
    under_control_by_org: str | None = None
    fire_type_set_by_name: str | None = None
    # The team that said what is burning (v1.12.29): only it corrects it.
    fire_type_org_id: UUID | None = None
    fire_type_org_name: str | None = None
    has_post_incident_report: bool = False
    # The Post-Incident Report queue (v1.12.27): the fire teams that joined,
    # how many have filed, and the names of those still to file. The incident
    # closes, and its CIAR is written, when the last of them files. By their ids
    # (v1.12.74) the central hub can let one off; `pir_waits_until` is when it
    # stops waiting by itself.
    pir_teams_expected: int = 0
    pir_teams_filed: int = 0
    pir_waiting_on: list[str] = Field(default_factory=list)
    pir_waiting: list[WaitingTeam] = Field(default_factory=list)
    pir_waits_until: datetime | None = None
    routes: list[IncidentRoute] = Field(default_factory=list)
    acceptances: list[IncidentAcceptance] = Field(default_factory=list)
    reports: list[IncidentReportItem] = Field(default_factory=list)
    # The fire codes pressed on it, newest first (v1.12.46).
    fire_codes: list[IncidentFireCode] = Field(default_factory=list)
    # Declined on scene (v1.12.56): what the unit found instead of a fire.
    decline: DeclineSummary | None = None


# --------------------------------------------------------------------------- #
# Request models (Parts 2-4)
# --------------------------------------------------------------------------- #
class FireTypeRequest(BaseModel):
    """What is burning (PRD v14 §4.5.3): a type, and its subtype when it has them."""

    fire_type: FireTypeValue = Field(
        description="structural, electrical, vehicular, rubbish, grass or chemical."
    )
    fire_subtype: str | None = Field(
        default=None,
        max_length=40,
        description=(
            "Required for structural (residential, commercial, industrial), electrical "
            "(high_tension_wire, transformer, entrance_wire, meter) and vehicular "
            "(motorcycle, tricycle, sedan, suv, truck, e_bike, e_car); none for the rest."
        ),
    )


class IncidentRejectRequest(BaseModel):
    """Reject an incident as invalid / a false report."""

    reason: str = Field(
        min_length=1, max_length=1000, description="Why the incident is being rejected."
    )
    # v1.12.41: "Prank or malicious", not an honest mistake. The first
    # resident's report gets a strike (app/services/report_strikes.py), and they
    # read ``reason``. False (the default) gives no strike.
    prank: bool = Field(default=False, description="It was a prank or malicious report.")
    serious: bool = Field(
        default=False,
        description="A truck sent out, or a real household targeted: at least the 3rd step.",
    )
    reports_seen: int | None = Field(
        default=None,
        ge=0,
        description=(
            "How many reports the screen showed when Reject was pressed (v1.12.74). With "
            "more by now: 409 new_report."
        ),
    )
    status_seen: str | None = Field(
        default=None,
        max_length=40,
        description=(
            "The status the screen showed when Reject was pressed (v1.12.75). If somebody "
            "accepted the fire or left for it since: 409 moved_on."
        ),
    )


class ManualDispatchRequest(BaseModel):
    """A sub-admin assigns a response_team member to an incident (manual dispatch)."""

    responder_id: UUID = Field(description="The response_team user being dispatched.")
    organization_id: UUID | None = Field(
        default=None, description="Responder's organization, if applicable."
    )
    vehicle_name: str | None = Field(
        default=None, max_length=200, description="The unit/truck this responder crews."
    )
    crew_role: str | None = Field(
        default=None, max_length=100, description="Fireground role (e.g. Driver / Pump Op)."
    )
    notes: str | None = Field(default=None, max_length=1000)


class SelfDispatchRequest(BaseModel):
    """A response_team member self-selects onto an incident (self-select dispatch)."""

    organization_id: UUID | None = Field(
        default=None,
        description="Not read any more (v1.12.74): they go as their own organization.",
    )
    vehicle_name: str | None = Field(
        default=None,
        max_length=200,
        description=(
            "The unit this person is going on (a coordinator's Accept with "
            "\"I am going too\"). A label on the response, as on the citizen's "
            "tracking card; the Post-Incident Report still records the truck."
        ),
    )
    notes: str | None = Field(default=None, max_length=1000)


class ResponderLocationCreate(BaseModel):
    """A single GPS fix posted by a responder during active response (5 s cadence)."""

    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    captured_at: datetime = Field(
        description="When the phone took the fix; a time ahead of the server's counts as now."
    )
    accuracy_m: float | None = Field(default=None, ge=0)
    speed_mps: float | None = Field(default=None, ge=0)
    heading_deg: float | None = Field(default=None, ge=0, lt=360)
    dispatch_id: UUID | None = Field(
        default=None, description="The dispatch this fix belongs to, if known."
    )

    @field_validator("captured_at")
    @classmethod
    def _not_ahead(cls, value: datetime) -> datetime:
        aware = value if value.tzinfo else value.replace(tzinfo=UTC)
        return min(aware, datetime.now(UTC))


# --------------------------------------------------------------------------- #
# Dispatch / responder response models (Parts 3-4)
# --------------------------------------------------------------------------- #
class DispatchItem(BaseModel):
    """A dispatch assignment row."""

    id: UUID
    area_id: UUID
    responder_id: UUID
    responder_name: str | None = None
    organization_id: UUID | None = None
    # Two organizations may each have a "Tanker 1" (v1.12.74).
    organization_name: str | None = None
    dispatch_type: str
    dispatched_by: UUID | None = None
    status: str
    dispatched_at: datetime
    withdrawn_at: datetime | None = None
    completed_at: datetime | None = None
    # This unit's own arrival (v1.12.56); null if it never arrived.
    arrived_at: datetime | None = None
    vehicle_name: str | None = None
    crew_role: str | None = None
    notes: str | None = None


class ResponderLocationItem(BaseModel):
    """The latest known location of a responder on an incident."""

    responder_id: UUID
    lat: float
    lng: float
    accuracy_m: float | None = None
    speed_mps: float | None = None
    heading_deg: float | None = None
    captured_at: datetime
    created_at: datetime
    dispatch_id: UUID | None = None


# --------------------------------------------------------------------------- #
# Runs (v1.12.56, Figma RES-12)
# --------------------------------------------------------------------------- #
class RunItem(BaseModel):
    """One incident the caller went to (one dispatch of theirs)."""

    dispatch_id: UUID
    area_id: UUID
    designation: str
    place_line: str | None = None
    # The incident's status now: fire_out, closed, declined, ...
    status: str
    is_practice: bool = False
    fire_type: str | None = None
    fire_subtype: str | None = None
    # active, withdrawn (stood down) or completed.
    dispatch_status: str
    dispatched_at: datetime
    # When this unit arrived; null if it never did (stood down before arrival).
    arrived_at: datetime | None = None
    ended_at: datetime | None = None


class RunsResponse(BaseModel):
    """The Runs tab: this month's counts (Manila time) and the runs, newest first."""

    this_month: int = 0
    arrived: int = 0
    stood_down: int = 0
    runs: list[RunItem] = Field(default_factory=list)
