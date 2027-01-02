"""Post-Incident Report schemas (v10 Section 2.5; v1.12.57's scene profile).

Filed once by the responding team captain after fire out: what the team saw and
the water it used, the backup that arrived, the units that went, the driver,
everyone who went, what came off the trucks, and the captain's own words. The
app fills in what the system already knows - the times, the water readings, who
arrived - and the captain changes what is off (Figma COO-13).

The form is single-submit with no draft state, so the create model is the whole
validation: a report that passes it is complete, and one that does not is
refused outright.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.field_request import WaterSourceType

# What the team saw (COO-13 "Tick what you saw"). The values are the database's
# checks (supabase/migrations/20261224090000_console_features.sql).
SmokeColour = Literal["thick_black", "grey_white", "other"]
SceneSign = Literal["lpg_explosion", "electrical_arcing", "other"]

# A phone's clock is rarely exact; this much "in the future" is tolerated.
_CLOCK_SKEW = timedelta(minutes=5)


def _aware(value: datetime | None) -> datetime | None:
    """A timestamp with no zone is taken as UTC, so comparisons never raise."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


class ReportUnit(BaseModel):
    """One unit that went. ``equipment_id`` links the registered unit when there is one."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200, description="e.g. 'Apollo'.")
    type: str | None = Field(default=None, max_length=100, description="e.g. 'Fire Truck'.")
    equipment_id: UUID | None = None

    @field_validator("type")
    @classmethod
    def _blank_type_is_none(cls, value: str | None) -> str | None:
        return value or None


class RosterMember(BaseModel):
    """One person who went. ``user_id`` links an account when there is one.

    ``role`` is no longer asked for; it stays so reports filed before it was
    dropped still read back whole.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    role: str | None = Field(default=None, max_length=100)
    user_id: UUID | None = None

    @field_validator("role")
    @classmethod
    def _blank_role_is_none(cls, value: str | None) -> str | None:
        return value or None


def source_worked(source: dict[str, Any]) -> bool | None:
    """Whether a water source worked, as a report or the CIAR's records have
    it; None when nobody said. Before v1.12.60 they had how full it was before
    and after, in percent: one that held any water worked."""
    if source.get("worked") is not None:
        return bool(source["worked"])
    levels = [source.get(k) for k in ("before_pct", "after_pct")]
    known = [level for level in levels if isinstance(level, (int, float))]
    return any(level > 0 for level in known) if known else None


class WaterUsed(BaseModel):
    """One water source the team drew from, and whether it worked.

    Filled in from what the units recorded at the fire (``water_readings``)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    source_type: WaterSourceType
    source_id: UUID | None = None
    name: str = Field(min_length=1, max_length=200, description="e.g. 'H-074 - Taft Avenue'.")
    worked: bool | None = None
    recorded_by: str | None = Field(default=None, max_length=200)
    recorded_at: datetime | None = None

    @model_validator(mode="before")
    @classmethod
    def _as_before_1_12_60(cls, data: Any) -> Any:
        """A report from app 2.0.3, or filed before v1.12.60, has percentages."""
        if isinstance(data, dict) and data.get("worked") is None:
            return {**data, "worked": source_worked(data)}
        return data


class BackupArrived(BaseModel):
    """Another organisation that came to the fire, and how many of its units."""

    model_config = ConfigDict(str_strip_whitespace=True)

    organization_id: UUID | None = None
    name: str = Field(min_length=1, max_length=200)
    agency: str | None = Field(default=None, max_length=40)
    units: int | None = Field(default=None, ge=1, le=200)


class ReportLetOff(BaseModel):
    """The central hub lets a team off its report (v1.12.74)."""

    team_id: UUID = Field(description="From the incident's pir_waiting.")
    reason: str = Field(
        min_length=3, max_length=500, description="Why. The CIAR and the audit log say it."
    )

    @field_validator("reason", mode="before")
    @classmethod
    def _trim(cls, value: object) -> object:
        return " ".join(value.split()) if isinstance(value, str) else value


class PostIncidentReportCreate(BaseModel):
    """The captain's report. The times, the scene profile (smoke, signs, water,
    backup) and the narrative may be left out; the rest is required.

    The times default to what the system recorded - when the first report came
    in and when fire out was declared - so the captain only changes them if the
    record is off.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    incident_at: datetime | None = Field(
        default=None, description="When the incident happened. Defaults to the first report."
    )
    fire_out_at: datetime | None = Field(
        default=None, description="When the fire was out. Defaults to when it was declared."
    )
    units: list[ReportUnit] = Field(
        min_length=1, max_length=20, description="Every unit that went."
    )
    driver_name: str = Field(min_length=1, max_length=200)
    driver_user_id: UUID | None = None
    roster: list[RosterMember] = Field(
        min_length=1, max_length=100, description="Everyone who went, the driver included."
    )
    equipment_taken: list[str] = Field(
        min_length=1, max_length=100, description="Items taken off the units."
    )
    # The scene profile (v1.12.57). Optional, so an app from before it can
    # still file.
    smoke_colours: list[SmokeColour] = Field(
        default_factory=list, max_length=20, description="The smoke seen; empty if not said."
    )
    scene_signs: list[SceneSign] = Field(
        default_factory=list, max_length=20, description="Sound and visual signs."
    )
    water_used: list[WaterUsed] = Field(default_factory=list, max_length=50)
    backup_arrived: list[BackupArrived] = Field(default_factory=list, max_length=100)
    notes: str | None = Field(
        default=None, max_length=4000, description="The narrative, in the captain's own words."
    )
    false_alarm: bool = Field(
        default=False,
        description=(
            "The team reached the scene and found nothing — a prank, a fire already "
            "out, or the wrong address (v11 Section 2.5.3)."
        ),
    )
    false_alarm_note: str | None = Field(
        default=None,
        max_length=2000,
        description="Why it was a false alarm. Required when false_alarm is set.",
    )

    @model_validator(mode="before")
    @classmethod
    def _one_truck_is_one_unit(cls, data: Any) -> Any:
        """Accept the single-truck shape app builds before this change send.

        They post ``truck_label`` / ``truck_type`` / ``truck_equipment_id`` and
        no ``units``. Refusing that would stop every captain who has not
        updated from closing an incident.
        """
        if isinstance(data, dict) and not data.get("units") and data.get("truck_label"):
            data = dict(data)
            data["units"] = [
                {
                    "name": data["truck_label"],
                    "type": data.get("truck_type"),
                    "equipment_id": data.get("truck_equipment_id"),
                }
            ]
        return data

    @field_validator("incident_at", "fire_out_at")
    @classmethod
    def _times_are_not_ahead_of_now(cls, value: datetime | None) -> datetime | None:
        value = _aware(value)
        if value is not None and value > datetime.now(UTC) + _CLOCK_SKEW:
            raise ValueError("That time has not happened yet.")
        return value

    @field_validator("units")
    @classmethod
    def _no_unit_twice(cls, units: list[ReportUnit]) -> list[ReportUnit]:
        seen: set[str] = set()
        kept: list[ReportUnit] = []
        for unit in units:
            key = str(unit.equipment_id) if unit.equipment_id else unit.name.casefold()
            if key not in seen:
                seen.add(key)
                kept.append(unit)
        return kept

    @field_validator("smoke_colours", "scene_signs")
    @classmethod
    def _each_tick_once(cls, ticks: list[Any], info: Any) -> list[Any]:
        """Each choice once, in the form's order."""
        order = get_args(SmokeColour if info.field_name == "smoke_colours" else SceneSign)
        return [value for value in order if value in ticks]

    @field_validator("equipment_taken")
    @classmethod
    def _clean_equipment(cls, items: list[str]) -> list[str]:
        """Drop blanks and repeats (case-insensitive), keeping the captain's order."""
        seen: set[str] = set()
        cleaned: list[str] = []
        for item in items:
            text = item.strip()
            if not text:
                continue
            if len(text) > 200:
                raise ValueError("Each equipment item must be 200 characters or fewer.")
            key = text.casefold()
            if key not in seen:
                seen.add(key)
                cleaned.append(text)
        if not cleaned:
            raise ValueError("List at least one item taken from the unit.")
        return cleaned

    @field_validator("notes", "false_alarm_note")
    @classmethod
    def _blank_notes_is_none(cls, value: str | None) -> str | None:
        return value or None

    @model_validator(mode="after")
    def _the_fire_is_out_after_it_started(self) -> PostIncidentReportCreate:
        if (
            self.incident_at is not None
            and self.fire_out_at is not None
            and self.fire_out_at < self.incident_at
        ):
            raise ValueError("The fire cannot be out before the incident happened.")
        return self

    @model_validator(mode="after")
    def _false_alarm_needs_its_narrative(self) -> PostIncidentReportCreate:
        """A false alarm must say why (v11 Section 2.5.3).

        Mirrors the CHECK constraint of the same name, so the caller gets a 422
        naming the field rather than a 500 from the database. "False alarm" with
        no account of what the team actually found is the one thing this report
        exists to prevent. The app offers the reasons to pick from.
        """
        if self.false_alarm and not self.false_alarm_note:
            raise ValueError(
                "Say what the team found: a false alarm needs a short explanation."
            )
        return self

    @property
    def unit_names(self) -> str:
        """The units as one line - what the NOT NULL truck_label column holds."""
        return ", ".join(u.name for u in self.units)

    @property
    def unit_types(self) -> str:
        """The distinct unit types as one line, for the truck_type column."""
        types: list[str] = []
        for unit in self.units:
            label = unit.type or "Unit"
            if label not in types:
                types.append(label)
        return ", ".join(types)


class BackupOption(BackupArrived):
    """An organisation that answered the fire, for the captain to tick."""

    arrived: bool = Field(description="A unit of it arrived on scene; ticked at first.")


class PostIncidentReportPrefill(BaseModel):
    """What the system already knows for a team's report (v1.12.57; COO-13b)."""

    water_used: list[WaterUsed] = Field(
        description="The sources this team used, as its units recorded them."
    )
    backup: list[BackupOption] = Field(
        description="The other organisations that answered, those on scene first."
    )


class PostIncidentReportResponse(BaseModel):
    """A filed Post-Incident Report, with the incident it closed."""

    id: UUID
    area_id: UUID
    area_designation: str
    # The incident's report reference and place, and what was burning (v1.12.57).
    reference: str | None = None
    place_line: str | None = None
    area_status: str | None = None
    fire_type: str | None = None
    fire_subtype: str | None = None
    resolved_at: datetime | None = None
    incident_at: datetime | None = None
    fire_out_at: datetime | None = None
    filed_by: UUID | None = None
    filed_by_name: str | None = None
    filed_by_role: str
    filed_by_agency: str
    organization_id: UUID | None = None
    organization_name: str | None = None
    units: list[ReportUnit] = Field(default_factory=list)
    # The units joined into one line; kept for clients that read a single truck.
    truck_equipment_id: UUID | None = None
    truck_label: str
    truck_type: str
    driver_name: str
    driver_user_id: UUID | None = None
    roster: list[RosterMember]
    equipment_taken: list[str]
    # The scene profile (v1.12.57); empty on reports filed before it.
    smoke_colours: list[SmokeColour] = Field(default_factory=list)
    scene_signs: list[SceneSign] = Field(default_factory=list)
    water_used: list[WaterUsed] = Field(default_factory=list)
    backup_arrived: list[BackupArrived] = Field(default_factory=list)
    notes: str | None = None
    false_alarm: bool = False
    false_alarm_note: str | None = None
    submitted_at: datetime
