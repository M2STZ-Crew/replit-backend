"""What is burning: the fire types and their subtypes (PRD v14 §4.5.3).

The first unit on scene picks one (Figma C18 / R08b, "What's burning?"); it
unlocks the on-scene requests and goes into the reports. The values are the
database's checks (supabase/migrations/20261112090000_fire_type_on_arrival.sql)
and the app's FireType (lib/models/field_ops.dart). PRD v14 took Agricultural
out of Structural: Pasay has no agricultural land.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError

FireTypeValue = Literal["structural", "electrical", "vehicular", "rubbish", "grass", "chemical"]

FIRE_SUBTYPES: dict[str, tuple[str, ...]] = {
    "structural": ("residential", "commercial", "industrial"),
    "electrical": ("high_tension_wire", "transformer", "entrance_wire", "meter"),
    "vehicular": ("motorcycle", "tricycle", "sedan", "suv", "truck", "e_bike", "e_car"),
    "rubbish": (),
    "grass": (),
    "chemical": (),
}

# How each is written, as the app and the console write it.
_SUBTYPE_NAME = {
    "high_tension_wire": "High-tension wire",
    "suv": "SUV",
    "e_bike": "E-bike",
    "e_car": "E-car",
}


def fire_type_text(fire_type: str | None, subtype: str | None) -> str | None:
    """"Structural — Residential", "Grass", or None while nobody has said."""
    if not fire_type:
        return None
    kind = fire_type.replace("_", " ").capitalize()
    if not subtype:
        return kind
    return f"{kind} — {_SUBTYPE_NAME.get(subtype, subtype.replace('_', ' ').capitalize())}"


# Where a fire type can be set: on scene, and afterwards to correct it before
# the Area closes.
ON_SCENE_STATUSES = frozenset({"arrived", "fire_out", "post_incident_report"})

# The agencies that say what is burning (v1.12.29): the fire teams.
FIRE_AGENCIES = frozenset({"fire_volunteer", "bfp"})

# The first fire team on scene says it; this long after it arrived without
# saying, any fire team on scene may, so the alarm never waits on one phone.
FIRST_ON_SCENE_WAIT = timedelta(minutes=5)


def assert_first_on_scene(
    *,
    org_id: UUID | None,
    first_org: UUID | None,
    first_org_name: str | None,
    first_agency: str | None,
    arrived_at: datetime | None,
    now: datetime,
) -> None:
    """Nobody has said what is burning yet: the team that arrived first says it
    (23 Nov 2026: "the first one who can fill-up the fire type is the one who
    comes the incident first"). A 409 ``first_on_scene_answers`` for another
    team, until [FIRST_ON_SCENE_WAIT] has passed since the arrival. When the
    first on scene was not a fire team, any fire team on scene may."""
    if first_org is None or first_agency not in FIRE_AGENCIES or first_org == org_id:
        return
    if arrived_at is not None and now - arrived_at >= FIRST_ON_SCENE_WAIT:
        return
    team = first_org_name or "The first fire team on scene"
    raise ConflictError(
        f"{team} arrived first, so they say what is burning. If they have not "
        "within 5 minutes of arriving, any fire team on scene can.",
        error_code="first_on_scene_answers",
        details={"organization_id": str(first_org), "organization_name": team},
    )


def assert_may_answer(
    *,
    agency: str | None,
    org_id: UUID | None,
    answered_by_org: UUID | None,
    answered_by_name: str | None,
) -> None:
    """Who says what is burning (v1.12.29; 12 November 2026: "the first fire
    organization will fill out so that the second or next fire organization
    arrived will not fill that out").

    A fire team, Fire Volunteer or BFP: police, medical and barangay read it
    (403 ``fire_team_only``). The first fire team to answer says it; after
    that only that team corrects it, and the next teams read it (409
    ``fire_type_answered``, naming the team). ``answered_by_org`` is the
    answering team's, null while nobody has answered.
    """
    if agency not in FIRE_AGENCIES:
        raise ForbiddenError(
            "A fire team says what is burning; it shows here once they do.",
            error_code="fire_team_only",
            details={"agency": agency},
        )
    if answered_by_org is not None and answered_by_org != org_id:
        team = answered_by_name or "The first fire team on scene"
        raise ConflictError(
            f"{team} already said what is burning.",
            error_code="fire_type_answered",
            details={"organization_id": str(answered_by_org), "organization_name": team},
        )


def validate_fire_type(fire_type: str, subtype: str | None) -> str | None:
    """The subtype to store for ``fire_type``: one of its own when it has them,
    else None. Raises a 400 ``invalid_fire_subtype`` otherwise."""
    allowed = FIRE_SUBTYPES.get(fire_type)
    if allowed is None:
        raise BadRequestError(
            "Pick what is burning from the list.",
            error_code="invalid_fire_type",
            details={"field": "fire_type"},
        )
    subtype = (subtype or "").strip().lower() or None
    if not allowed:
        if subtype is not None:
            raise BadRequestError(
                "This fire type has no subtype.",
                error_code="invalid_fire_subtype",
                details={"field": "fire_subtype", "fire_type": fire_type},
            )
        return None
    if subtype not in allowed:
        raise BadRequestError(
            "Pick the kind of fire from the list.",
            error_code="invalid_fire_subtype",
            details={"field": "fire_subtype", "fire_type": fire_type, "allowed": list(allowed)},
        )
    return subtype
