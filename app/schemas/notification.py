"""Notification response schemas (Phase 8, Section 3.5)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class NotificationItem(BaseModel):
    """One in-app inbox notification for the caller."""

    id: UUID
    type: str
    title: str
    body: str
    data: dict[str, Any] = Field(default_factory=dict)
    is_read: bool
    created_at: datetime


class UnreadCount(BaseModel):
    """Unread-notification count for the bell badge."""

    count: int = 0


# The roll call's answers (Figma CIT-10B-D, v1.12.55): what a resident the
# alert reached says about themselves. Report and Ignore are about the fire.
ROLL_CALL_ANSWERS: tuple[str, ...] = ("safe", "need_help", "not_in_area")


class NotificationRespondRequest(BaseModel):
    """Caller's response to a 100 m crowdsourced neighborhood alert.

    ``report`` confirms a fire nearby; ``ignore`` dismisses it. The roll call's
    answers say where the caller stands, and only ever come from them saying so
    (being alerted implies nothing): ``safe``; ``need_help``, which shows the
    team going to the fire where they are and their phone number; and
    ``not_in_area``. Any of them, once recorded, stops further alerts for this
    (area, user): the neighborhood worker skips any recipient whose ``response``
    is set.
    """

    area_id: UUID = Field(description="Area the neighborhood alert referred to.")
    response: Literal["report", "ignore", "safe", "need_help", "not_in_area"] = Field(
        description=(
            "'report' to confirm a fire nearby; 'ignore' to dismiss future alerts; "
            "'safe', 'need_help' or 'not_in_area' to answer the roll call (residents "
            "the alert reached, while it is live)."
        ),
    )
    # Where the phone is, sent with "I need help" (v1.12.55). Without it the
    # server uses the last location the phone sent, if it is recent.
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=100_000)


class AlertAnswer(BaseModel):
    """Where the caller stands with one neighborhood alert, for the alert screen."""

    response: str | None = None
    responded_at: datetime | None = None
    can_say_safe: bool = Field(
        default=False,
        description="The alert reached them, the Area is live, and they have not said so yet.",
    )
    # The roll call's answers the server takes now (v1.12.55): all three while
    # the caller may answer, none once they have. The app offers only these,
    # so an older server (no field) keeps its one "I am safe".
    choices: list[str] = Field(default_factory=list)