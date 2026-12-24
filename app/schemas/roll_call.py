"""The safety roll call and "Fire looks out?" (v1.12.55).

Residents the 100 m alert reached answer "Are you safe?" (Figma CIT-10B-D);
the team going to the fire reads the counts and who asked for help (C11c,
C11d). Once responders are on scene, residents within 100 m can say the fire
looks out (CIT-22); the Captain still decides.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

# The votes the team sees are those of the last 10 minutes (Figma C11d), from
# residents within 100 m of the fire: the alert's own radius.
FIRE_OUT_WINDOW_MINUTES = 10
FIRE_OUT_RADIUS_M = 100


class HelpRequestItem(BaseModel):
    """A resident near the fire who said "I need help"."""

    user_id: UUID
    name: str
    phone: str | None = None
    lat: float | None = None
    lng: float | None = None
    accuracy_m: float | None = None
    raised_at: datetime


class RollCall(BaseModel):
    """What residents near a fire said, for the staff who can see it."""

    safe: int = 0
    need_help: int = 0
    not_in_area: int = 0
    updated_at: datetime | None = Field(
        default=None, description="When the last roll-call answer came in."
    )
    help_visible: bool = Field(
        default=False,
        description=(
            "The caller's team is going to the fire, so ``help`` lists who asked for "
            "help, where and their number. Anyone else, an Admin too, sees the "
            "counts only."
        ),
    )
    help: list[HelpRequestItem] = Field(default_factory=list)
    fire_out_votes: int = Field(
        default=0,
        description="Residents within 100 m who said the fire looks out in the window.",
    )
    fire_out_window_minutes: int = FIRE_OUT_WINDOW_MINUTES
    fire_out_last_at: datetime | None = None


class FireOutVoteRequest(BaseModel):
    """Where the phone is when its owner says the fire looks out."""

    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=100_000)


class FireOutVoteState(BaseModel):
    """Whether the caller may say the fire looks out, and what they said."""

    open: bool = Field(
        default=False,
        description=(
            "Responders are on scene and the caller is a resident: the app offers "
            "the vote when its own location is within ``radius_m`` of the fire."
        ),
    )
    voted_at: datetime | None = None
    votes: int = Field(default=0, description="Votes in the last ``window_minutes``.")
    window_minutes: int = FIRE_OUT_WINDOW_MINUTES
    radius_m: int = FIRE_OUT_RADIUS_M
    arrived_at: datetime | None = Field(
        default=None, description="When responders reached the scene."
    )
