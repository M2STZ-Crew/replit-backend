"""What residents' alerts say, in the language each chose (5 Nov 2026, issue list 1.5).

The app is in English or in Tagalog at CEFR B1 (users.language, set by the app
with PUT /auth/me/language), and the pushes and inbox rows a resident gets
follow it: the 100 m neighbourhood alert, the news on a report they filed, the
National ID answer and the test alert. Staff alerts stay in English.

Tagalog here is the app's: everyday Metro Manila Tagalog in short sentences,
keeping the English words people use anyway (report, responder, app).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal
from uuid import UUID

from app.core.logging import get_logger
from app.db.session import Database
from app.services.place_names import where

log = get_logger(__name__)

Language = Literal["en", "tl"]
LANGUAGES: tuple[Language, ...] = ("en", "tl")
DEFAULT_LANGUAGE: Language = "en"


def language_of(raw: object) -> Language:
    """A stored value as a language; anything unknown reads as English."""
    return "tl" if raw == "tl" else "en"


async def languages_of(db: Database, user_ids: Sequence[UUID]) -> dict[UUID, Language]:
    """Each user's language. Users not found read as English.

    Best-effort, like the alerts it serves: if the lookup fails, everyone reads
    as English rather than the alert not going at all.
    """
    ids = list(dict.fromkeys(user_ids))
    if not ids:
        return {}
    try:
        rows = await db.fetch(
            "select id, language from public.users where id = any($1::uuid[])", ids
        )
        found = {r["id"]: language_of(r["language"]) for r in rows}
    except Exception:
        log.warning("user_language_lookup_failed", users=len(ids), exc_info=True)
        found = {}
    return {uid: found.get(uid, DEFAULT_LANGUAGE) for uid in ids}


def by_language(languages: dict[UUID, Language]) -> dict[Language, list[UUID]]:
    """The users grouped by language, each group in the order given."""
    groups: dict[Language, list[UUID]] = {}
    for uid, language in languages.items():
        groups.setdefault(language, []).append(uid)
    return groups


# The 100 m neighbourhood alert (app/workers/neighborhood.py). The Tagalog is
# the alert PRD v14 §4.2 was written with.
NEIGHBOUR_ALERT: dict[Language, tuple[str, str]] = {
    "en": (
        "Fire alert",
        "Is there a fire near you? Tap to send your own report.",
    ),
    "tl": (
        "Alerto sa Sunog",
        "May sunog ba sa lugar na ito? I-click ang notif na ito para makapag-submit "
        "ka rin ng report!",
    ),
}


def nearby_fire_out(language: Language, designation: str | None) -> tuple[str, str]:
    """Whoever got the 100 m alert, once that fire is out (v1.12.65)."""
    title, _ = REPORTER_MESSAGES["incident_resolved"][language]
    place = where(designation, language)
    if language == "tl":
        return title, f"Naapula na ang sunog {place or 'na malapit sa iyo'}."
    return title, f"The fire {place or 'near you'} is out."


# The stages of a report, for whoever filed it (app/services/incident_notify.py):
# these and no others. Each title says what its recording says (v1.12.65):
# "Report verified" was heard as "Report acknowledged".
REPORTER_MESSAGES: dict[str, dict[Language, tuple[str, str]]] = {
    "incident_verified": {
        "en": (
            "Report acknowledged",
            "Responders are being assigned.",
        ),
        "tl": (
            "Na-acknowledge ang report mo",
            "Itinatalaga na ang mga responder.",
        ),
    },
    "incident_en_route": {
        "en": (
            "Help is on the way",
            "Tap to see the responders going to the fire you reported.",
        ),
        "tl": (
            "Papunta na ang tulong",
            "I-tap para makita ang mga responder na papunta sa sunog na ini-report mo.",
        ),
    },
    "incident_arrived": {
        "en": (
            "Responders on scene",
            "They reached the fire you reported.",
        ),
        "tl": (
            "Nandiyan na ang mga responder",
            "Nakarating na sila sa sunog na ini-report mo.",
        ),
    },
    "incident_resolved": {
        "en": (
            "Fire out",
            "The fire you reported is out.",
        ),
        "tl": (
            "Patay na ang sunog",
            "Naapula na ang sunog na ini-report mo.",
        ),
    },
    "incident_rejected": {
        "en": (
            "Report rejected",
            "Your report was reviewed and closed.",
        ),
        "tl": (
            "Tinanggihan ang report mo",
            "Nasuri at isinara na ito.",
        ),
    },
    # v1.12.56: a unit at the scene found no fire (Figma RES-16: "Residents
    # who reported are told no emergency was found").
    "incident_declined": {
        "en": (
            "No emergency found",
            "Responders checked the place you reported and found no fire.",
        ),
        "tl": (
            "Walang nakitang emergency",
            "Tiningnan ng mga responder ang lugar na inireport mo at walang "
            "nakitang sunog.",
        ),
    },
}


# Nobody has answered a report (app/services/unanswered.py, v1.12.74): the alarm
# reached no fire station at all, or none has acknowledged it in time.
NO_ANSWER: dict[str, dict[Language, tuple[str, str]]] = {
    "nobody_reached": {
        "en": (
            "Call 911 now",
            "RepLiT could not reach a fire station.",
        ),
        "tl": (
            "Tumawag na sa 911",
            "Walang naabot na fire station ang RepLiT.",
        ),
    },
    "no_answer": {
        "en": (
            "No answer yet",
            "No fire station has answered your report. Call 911 too.",
        ),
        "tl": (
            "Wala pang sumasagot",
            "Wala pang fire station na sumagot sa report mo. Tumawag din sa 911.",
        ),
    },
}


def fire_verified(language: Language, designation: str | None) -> tuple[str, str]:
    """Every resident, once staff verify a fire (app/services/fire_broadcast.py,
    v1.12.38): where it is, and what to do. Asking "Do you see it too?" is left
    to the residents within 100 m (NEIGHBOUR_ALERT).

    v1.12.42: where is the fire's name, "near F. Victor Street" or "at Taft
    Avenue corner Gil Puyat Avenue" (app/services/place_names.py); it said
    "on Area 3" before, the Area's number standing in for a street."""
    place = where(designation, language)
    if language == "tl":
        fire = f"ang sunog {place}" if place else "ang isang sunog"
        see = "" if place else " I-tap para makita kung saan."
        return (
            "Kumpirmadong sunog",
            f"Kinumpirma ng mga responder {fire}. Lumayo at bigyang-daan ang "
            f"mga trak ng bumbero.{see}",
        )
    fire = f"a fire {place}" if place else "a fire"
    see = "" if place else " Tap to see where."
    return (
        "Fire verified",
        f"Responders verified {fire}. Stay away and keep the roads clear for "
        f"fire trucks.{see}",
    )


def alarm_raised(
    language: Language, level: str, designation: str | None, *, highest: bool = False
) -> tuple[str, str]:
    """The residents who reported a fire or were alerted to it, on a raise
    (v1.12.49): the level in plain words, and what to do. Never who raised it."""
    place = where(designation, language)
    if language == "tl":
        fire = f"ang sunog {place}" if place else "ang sunog"
        means = (
            ", ang pinakamataas na alarma"
            if highest
            else ": kailangan nito ng mas maraming bumbero at trak"
        )
        return (
            "Itinaas ang alarma",
            f"Nasa {level} na {fire}{means}. Lumayo at bigyang-daan ang mga trak "
            "ng bumbero.",
        )
    fire = f"The fire {place}" if place else "The fire"
    means = (
        ", the highest alarm" if highest else ": it needs more firefighters and trucks"
    )
    return (
        "Fire alarm raised",
        f"{fire} is now at {level}{means}. Stay away and keep the roads clear for "
        "fire trucks.",
    )


def strike_message(
    language: Language,
    event: str,
    *,
    step: int,
    awaiting: bool,
    until: str,
    can_report: bool,
) -> tuple[str, str]:
    """A resident's news about a prank strike (app/services/report_strikes.py,
    v1.12.41): what it stops, until when, and that 911 still works. Never who
    gave it. ``until`` is already in the reader's words ("20 Nov, 3:15 PM")."""
    tl = language == "tl"
    if event in ("given", "confirmed"):
        if awaiting:
            if tl:
                return (
                    "Naka-pause ang pag-report habang sinusuri",
                    "Nakita ng staff na prank ulit ang isang report mo. Susuriin pa ito "
                    "ng isa pang staff. Kung may emergency, tumawag sa 911.",
                )
            return (
                "Reporting paused while staff check",
                "Staff found another of your reports was a prank. A second staff member "
                "will check it. In an emergency, call 911.",
            )
        if step >= 4:
            if tl:
                return (
                    "Hindi ka na makakapag-report",
                    "Dahil sa paulit-ulit na prank na report, tinanggal na ang pag-report "
                    "sa account mo. Makakatanggap ka pa rin ng fire alert at puwede kang "
                    "tumawag sa 911. Buksan ang RepLiT para mag-apela.",
                )
            return (
                "You can no longer send reports",
                "After repeated prank reports, reporting is removed from your account. You "
                "still get fire alerts and can call 911. Open RepLiT to appeal.",
            )
        if tl:
            return (
                f"Naka-pause ang pag-report hanggang {until}",
                "Nakita ng staff na prank ang isang report mo. Buksan ang RepLiT para "
                "makita kung bakit, o para mag-apela. Kung may emergency, tumawag sa 911.",
            )
        return (
            f"Reporting paused until {until}",
            "Staff found that a report you sent was a prank. Open RepLiT to see why, or "
            "to appeal. In an emergency, call 911.",
        )
    if event == "declined":
        if tl:
            return (
                "Tinanggal na ang strike",
                "Sinuri ulit ng staff ang report mo at tinanggal ang strike.",
            )
        return (
            "Strike removed",
            "Staff checked your report again and removed the strike.",
        )
    if event == "overturned":
        if tl:
            again = " Puwede ka na ulit mag-report." if can_report else ""
            return "Tinanggap ang apela mo", f"Tinanggal na ang strike.{again}"
        again = " You can send reports again." if can_report else ""
        return "Appeal accepted", f"The strike was removed.{again}"
    if tl:
        return (
            "Hindi tinanggap ang apela mo",
            "Mananatili ang strike. Buksan ang RepLiT para makita ang sagot.",
        )
    return (
        "Appeal not accepted",
        "The strike stays. Open RepLiT to read the answer.",
    )


def verified_by(language: Language, team: str) -> str:
    """The acknowledged body naming the team that did — never the person."""
    if language == "tl":
        return f"Na-acknowledge ito ng {team}. Itinatalaga na ang mga responder."
    return f"{team} acknowledged it. Responders are being assigned."


# The National ID review's answer (app/services/national_id.py).
NATIONAL_ID_APPROVED: dict[Language, tuple[str, str]] = {
    "en": (
        "National ID verified",
        "Your verification went up. Your photos have been deleted.",
    ),
    "tl": (
        "Na-verify ang National ID mo",
        "Tumaas na ang verification mo. Binura na ang mga litrato mo.",
    ),
}
NATIONAL_ID_RETRY: dict[Language, tuple[str, str]] = {
    "en": (
        "Try your National ID again",
        "It was not accepted. Send new photos from the app.",
    ),
    "tl": (
        "Subukan ulit ang National ID mo",
        "Hindi ito tinanggap. Magpadala ng bagong litrato mula sa app.",
    ),
}
# They changed the name or birth date it was checked for (PATCH /auth/me/profile).
NATIONAL_ID_OTHER_NAME: dict[Language, str] = {
    "en": "You changed the name or birth date it was checked for. Send your ID again.",
    "tl": "Pinalitan mo ang pangalan o petsa ng kapanganakang sinuri dito. Ipadala ulit ang ID mo.",
}
# Nobody looked at it within 30 days (app/services/id_review.py).
NATIONAL_ID_UNSEEN: dict[Language, tuple[str, str]] = {
    "en": (
        "Send your National ID again",
        "Nobody could check it within 30 days, so your photos were deleted.",
    ),
    "tl": (
        "Ipadala ulit ang National ID mo",
        "Hindi ito nasuri sa loob ng 30 araw, kaya binura ang mga litrato mo.",
    ),
}

# Profile's "Send a test alert" (app/api/routes/devices.py).
TEST_ALERT: dict[Language, tuple[str, str]] = {
    "en": ("RepLiT test", "Push notifications are working."),
    "tl": ("Test ng RepLiT", "Gumagana ang mga notification."),
}
