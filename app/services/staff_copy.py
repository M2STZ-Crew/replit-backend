"""What staff alerts say, in the language each chose (Tagalog everywhere, 1.3).

Staff read RepLiT in English or in Tagalog at CEFR B1 like residents do
(users.language, set by the app and the Admin console with
PUT /auth/me/language), and their pushes and inbox rows follow it: a new
fire, the reminders until a coordinator acknowledges it, an alarm request and
BFP's answer to it.

Alarm levels keep BFP's own words ("2nd alarm") in both languages, the way
they are said on the radio. A fire is called by its street (v1.12.42,
app/services/place_names.py): "Taft Avenue corner Gil Puyat Avenue" in both
languages, "Near F. Victor Street" or "Malapit sa F. Victor Street", never
by its Area number. Tagalog here is the app's: everyday Metro Manila Tagalog
in short sentences, keeping the English words staff use anyway (report,
responder, dispatch, team).
"""

from __future__ import annotations

from app.services.citizen_copy import Language
from app.services.place_names import in_language, where


def area_called(designation: str | None, language: Language, *, start: bool = False) -> str:
    """The fire's name as the reader says it ("Near F. Victor Street", "Malapit
    sa F. Victor Street", "Taft Avenue corner Gil Puyat Avenue"), else "an
    incident" in the language — capitalised when it starts the sentence."""
    text = in_language(designation, language)
    if text:
        return text
    if language == "tl":
        return "Ang insidente" if start else "isang insidente"
    return "The incident" if start else "an incident"


def fire_at(designation: str | None, language: Language, *, start: bool = False) -> str:
    """The fire inside a sentence: "the fire near F. Victor Street", "the fire
    at Taft Avenue corner Gil Puyat Avenue"; in Tagalog "sunog malapit sa ...",
    "sunog sa ...". Without a name, "the incident" / "insidente"."""
    place = where(designation, language)
    if language == "tl":
        return f"sunog {place}" if place else "insidente"
    text = f"the fire {place}" if place else "the incident"
    return text[0].upper() + text[1:] if start else text


def new_fire(language: Language, designation: str | None) -> tuple[str, str]:
    """A resident's fire report, to the staff who can see it."""
    name = in_language(designation, language)
    if language == "tl":
        return (
            f"May ini-report na sunog: {name or 'bagong insidente'}",
            "Buksan ito para i-verify at tumugon.",
        )
    return (
        f"Fire reported: {name or 'new incident'}",
        "Open it to verify and respond.",
    )


# Why stations are alerted after a fire's first alert (area_alerts.reason,
# v1.12.69); "asked", those of an agency that is asked for only now (v1.12.71).
_WHY: dict[str, dict[Language, str]] = {
    "unacknowledged": {
        "en": "No fire station has acknowledged this fire yet.",
        "tl": "Wala pang fire station na nag-acknowledge sa sunog na ito.",
    },
    "nobody_going": {
        "en": "Nobody is on the way to this fire yet.",
        "tl": "Wala pang papunta sa sunog na ito.",
    },
    # To the stations it had alerted already (v1.12.74).
    "crew_left": {
        "en": "Whoever was on the way can't come, and nobody else is going.",
        "tl": "Hindi na makakarating ang papunta sana, at wala nang ibang papunta.",
    },
    "alarm": {
        "en": "This fire is at {level}.",
        "tl": "Nasa {level} na ang sunog na ito.",
    },
    "more_units": {
        "en": "More units are needed at this fire.",
        "tl": "Kailangan pa ng mga unit sa sunog na ito.",
    },
    "asked": {
        "en": "Your team is now needed at this fire.",
        "tl": "Kailangan na rin ang team mo sa sunog na ito.",
    },
}


def help_needed(
    language: Language, designation: str | None, reason: str, level: str
) -> tuple[str, str]:
    """A fire that needs more help, to stations for whom it is a new incident:
    those of the next cities (v1.12.69, app/services/alert_reach.py), or of an
    agency asked for after the first alert (v1.12.71). [level] is BFP's own
    label ("2nd alarm")."""
    name = in_language(designation, language)
    why = _WHY.get(reason, _WHY["more_units"])[language].format(level=level)
    if language == "tl":
        return (
            f"Kailangan ng tulong: {name or 'bagong insidente'}",
            f"{why} Buksan ito para tumugon.",
        )
    return f"Help needed: {name or 'new incident'}", f"{why} Open it to respond."


def help_requested(
    language: Language, designation: str | None, *, going: bool
) -> tuple[str, str]:
    """A resident within 100 m answered the roll call "I need help" (v1.12.55).

    To the team going to the fire, who see who and where on the incident. With
    nobody going yet, to the coordinators who can see it: their team sees who
    and where once it taps I am going."""
    fire = fire_at(designation, language)
    if language == "tl":
        title = "May mamamayang humihingi ng tulong"
        if going:
            return title, (
                f"Nasa loob sila ng 100 m ng {fire}. Buksan ito para makita kung nasaan."
            )
        return title, (
            f"Nasa loob sila ng 100 m ng {fire}. "
            "I-tap ang Papunta na ako para makita kung nasaan."
        )
    title = "A citizen needs help"
    if going:
        return title, f"They are within 100 m of {fire}. Open it to see where."
    return title, f"They are within 100 m of {fire}. Tap I am going to see where."


def reminder(language: Language, designation: str | None) -> tuple[str, str]:
    """A coordinator's reminder, until they acknowledge the fire."""
    title = new_fire(language, designation)[0]
    if language == "tl":
        return title, "Hinihintay ka pa. Buksan ito para i-acknowledge."
    return title, "Still waiting for you. Open it to acknowledge."


def alarm_requested(
    language: Language,
    requester: str | None,
    organization: str | None,
    level: str,
    designation: str | None,
) -> tuple[str, str]:
    """A request to raise the alarm, to BFP's coordinators. [level] is BFP's
    own label ("2nd alarm")."""
    fire = fire_at(designation, language)
    who = f"{requester} ({organization})" if requester and organization else requester
    if language == "tl":
        if who:
            body = f"Humiling si {who} ng {level} para sa {fire}."
        else:
            org = f" ({organization})" if organization else ""
            body = f"Humiling ang isang responder{org} ng {level} para sa {fire}."
        return "May hiling na itaas ang alarma", body
    if not who:
        who = f"A responder ({organization})" if organization else "A responder"
    return "Alarm escalation requested", f"{who} asked for {level} for {fire}."


def alarm_answered(
    language: Language,
    approved: bool,
    level: str,
    designation: str | None,
    notes: str | None = None,
) -> tuple[str, str]:
    """BFP's answer, to whoever asked. Review notes are added as BFP wrote them."""
    if language == "tl":
        fire = fire_at(designation, language)
        if approved:
            return (
                "Itinaas ng BFP ang alarma",
                f"Nasa {level} na ang {fire}, gaya ng hiniling mo.",
            )
        title, body = (
            "Hindi inaprubahan ng BFP ang hiling mong alarma",
            f"Walang babaguhin sa {fire}.",
        )
    else:
        fire = fire_at(designation, language, start=True)
        if approved:
            return "BFP raised the alarm", f"{fire} is now at {level}, as you asked."
        title, body = "BFP declined your alarm escalation", f"{fire} stays as it is."
    return title, f"{body} {notes}" if notes else body


def alarm_raised(
    language: Language, level: str, designation: str | None, organization: str | None
) -> tuple[str, str]:
    """The fire's crews and coordinators, on a raise (v1.12.49): "Alarm raised:
    3rd alarm", "The fire near F. Victor St. is now at 3rd alarm, raised by
    BFP Pasay." """
    if language == "tl":
        body = f"Nasa {level} na ang {fire_at(designation, language)}"
        by = f", itinaas ng {organization}" if organization else ""
        return f"Itinaas ang alarma: {level}", f"{body}{by}."
    body = f"{fire_at(designation, language, start=True)} is now at {level}"
    by = f", raised by {organization}" if organization else ""
    return f"Alarm raised: {level}", f"{body}{by}."


def under_control_withdrawn(language: Language, designation: str | None) -> tuple[str, str]:
    """The staff an FC-2 told, when Under control is withdrawn (v1.12.49)."""
    if language == "tl":
        return (
            "Binawi ang Under control",
            f"Hindi pa under control ang {fire_at(designation, language)}.",
        )
    return (
        "Under control withdrawn",
        f"{fire_at(designation, language, start=True)} is not under control.",
    )


# What a coordinator's map change is called, for the answer to it (v1.12.43).
_LAYER_WORD: dict[str, tuple[str, str]] = {
    "hydrant": ("hydrant", "hydrant"),
    "bodies_of_water": ("body of water", "anyong-tubig"),
    "underground_cistern": ("cistern", "cistern"),
    "evacuation_site": ("evacuation site", "evacuation site"),
    "risk_zone": ("risk area", "risk area"),
    "equipment": ("equipment", "kagamitan"),
}


def fire_code(
    language: Language,
    code_number: str,
    code_name: str,
    presser: str | None,
    organization: str | None,
    designation: str | None,
) -> tuple[str, str]:
    """A fire code pressed on an incident (v1.12.46): "FC-6 · Water Supply
    Needed", "Ana Cruz (BFP Pasay) pressed it for the fire near F. Victor St.,
    Brgy 76, Pasay." The code's name is the fire service's own term, the same
    in both languages."""
    title = f"{code_number} · {code_name}"
    fire = fire_at(designation, language)
    who = f"{presser} ({organization})" if presser and organization else presser
    if language == "tl":
        body = f"Pinindot ni {who} para sa {fire}." if who else f"Pinindot para sa {fire}."
        return title, body
    body = f"{who} pressed it for {fire}." if who else f"Pressed for {fire}."
    return title, body[0].upper() + body[1:]


def map_request_decided(
    language: Language,
    *,
    approved: bool,
    layer: str,
    operation: str,
    notes: str | None = None,
    practice: bool = False,
) -> tuple[str, str]:
    """An Admin's answer to a coordinator's map change (v1.12.43): what was
    asked, whether it is on the map now, and the Admin's note as written. A
    testing coordinator's never goes on the map (v1.12.66)."""
    en_word, tl_word = _LAYER_WORD.get(layer, ("map item", "bagay sa mapa"))
    if language == "tl":
        title = "Naaprubahan ang pagbabago sa mapa" if approved else (
            "Hindi naaprubahan ang pagbabago sa mapa"
        )
        body = {
            ("create", True): f"Nasa mapa na ang {tl_word} na idinagdag mo.",
            ("create", False): f"Hindi naaprubahan ang {tl_word} na idinagdag mo.",
            ("update", True): f"Nasa mapa na ang binago mo sa {tl_word}.",
            ("update", False): f"Hindi naaprubahan ang binago mo sa {tl_word}.",
            ("delete", True): f"Wala na sa mapa ang {tl_word} na pinatay mo.",
            ("delete", False): f"Hindi naaprubahan ang pagpatay sa {tl_word}.",
        }.get((operation, approved), title)
    else:
        title = "Map change approved" if approved else "Map change not approved"
        body = {
            ("create", True): f"The {en_word} you added is on the map now.",
            ("create", False): f"The {en_word} you added was not approved.",
            ("update", True): f"Your change to a {en_word} is on the map now.",
            ("update", False): f"Your change to a {en_word} was not approved.",
            ("delete", True): f"The {en_word} you switched off is off the map now.",
            ("delete", False): f"Switching off the {en_word} was not approved.",
        }.get((operation, approved), title)
    if practice and approved:
        body = (
            "Testing account ito, kaya walang nagbago sa mapa."
            if language == "tl"
            else "This is a testing account, so nothing changed on the map."
        )
    return title, f"{body} {notes.strip()}" if notes and notes.strip() else body


# On-scene requests (v1.12.56, Figma RES-18 / COO-20): (English, Tagalog).
_REQUEST_WORD = {
    "water": ("water", "tubig"),
    "equipment": ("equipment", "kagamitan"),
    "backup": ("backup", "backup"),
}
_BACKUP_FROM = {
    "fire_volunteer": ("firefighters", "bumbero"),
    "bfp": ("firefighters", "bumbero"),
    "medical": ("medical responders", "medical"),
    "police": ("police", "pulis"),
    "barangay": ("Barangay Tanod", "Barangay Tanod"),
}
_URGENCY = {
    "low": ("Low", "Mababa"),
    "medium": ("Medium", "Katamtaman"),
    "high": ("High", "Mataas"),
}


def field_request_sent(
    language: Language,
    *,
    kind: str,
    requester: str | None,
    designation: str | None,
    amount: str | None = None,
    equipment: str | None = None,
    backup_agency: str | None = None,
    urgency: str = "medium",
) -> tuple[str, str]:
    """A unit on scene asked its own organisation's Admins for water,
    equipment or backup (v1.12.56). The Admin passes it on."""
    fire = fire_at(designation, language)
    en_urgency, tl_urgency = _URGENCY.get(urgency, _URGENCY["medium"])
    if language == "tl":
        who = requester or "Isang unit"
        if kind == "water":
            title, body = "Humihingi ng tubig", f"{who}: humihingi ng {amount} na tubig sa {fire}."
        elif kind == "equipment":
            title, body = "Humihingi ng kagamitan", f"{who}: kailangan ng {equipment} sa {fire}."
        else:
            agency = _BACKUP_FROM.get(backup_agency or "", ("", "ibang ahensya"))[1]
            title, body = "Humihingi ng backup", (
                f"{who}: humihingi ng backup mula sa {agency} sa {fire}."
            )
        return title, f"{body} Pagka-apurahan: {tl_urgency}."
    who = requester or "A unit"
    if kind == "water":
        title, body = "Water requested", f"{who} asks for {amount} of water at {fire}."
    elif kind == "equipment":
        title, body = "Equipment requested", f"{who} needs {equipment} at {fire}."
    else:
        agency = _BACKUP_FROM.get(backup_agency or "", ("another agency", ""))[0]
        title, body = "Backup requested", f"{who} asks for backup from {agency} at {fire}."
    return title, f"{body} Urgency: {en_urgency}."


def _with_note(body: str, note: str | None) -> str:
    """The body, then what the answer said, as a sentence of its own."""
    text = " ".join(note.split()) if note else ""
    if not text:
        return body
    return f"{body} {text[0].upper()}{text[1:]}{'' if text[-1] in '.!?' else '.'}"


def field_request_answered(
    language: Language,
    *,
    kind: str,
    status: str,
    designation: str | None,
    note: str | None = None,
) -> tuple[str, str]:
    """The Admin's answer to whoever asked on scene: seen, done (v1.12.56) or
    declined, with the reason when one was given (v1.12.57)."""
    fire = fire_at(designation, language)
    en_word, tl_word = _REQUEST_WORD.get(kind, ("request", "hiling"))
    if language == "tl":
        if status == "done":
            return (
                "Natugunan na ang hiling mo",
                f"Natugunan na ng Admin ang hiling mong {tl_word} sa {fire}.",
            )
        if status == "declined":
            return (
                "Tinanggihan ng Admin ang hiling mo",
                _with_note(f"Tinanggihan ng Admin ang hiling mong {tl_word} sa {fire}.", note),
            )
        return (
            "Nakita ng Admin ang hiling mo",
            f"Nakita na ng Admin ang hiling mong {tl_word} sa {fire}.",
        )
    if status == "done":
        return (
            "Your request was handled",
            f"Your Admin marked your {en_word} request at {fire} as done.",
        )
    if status == "declined":
        return (
            "Your Admin declined your request",
            _with_note(f"Your Admin declined your {en_word} request at {fire}.", note),
        )
    return (
        "Your Admin saw your request",
        f"Your Admin saw your {en_word} request at {fire}.",
    )


# ---------------------------------------------------------------------------
# Requests between organizations (v1.12.57, Figma ADM-41 to 44)
# ---------------------------------------------------------------------------
def field_request_passed_on(
    language: Language, *, kind: str, organizations: list[str], designation: str | None
) -> tuple[str, str]:
    """Whoever asked on scene hears which organizations their Admin asked."""
    fire = fire_at(designation, language)
    en_word, tl_word = _REQUEST_WORD.get(kind, ("request", "hiling"))
    one = organizations[0] if len(organizations) == 1 else None
    if language == "tl":
        whom = one or f"{len(organizations)} organisasyon"
        return (
            f"Humingi ng tulong ang Admin sa {whom}",
            f"Humingi ng tulong ang Admin mo sa {whom} para sa hiling mong {tl_word} sa {fire}.",
        )
    whom = one or f"{len(organizations)} organizations"
    return (
        f"Your Admin asked {whom}",
        f"Your Admin asked {whom} to help with your {en_word} request at {fire}.",
    )


def organization_request_answered(
    language: Language,
    *,
    kind: str,
    status: str,
    organization: str | None,
    designation: str | None,
    note: str | None = None,
) -> tuple[str, str]:
    """What the organization that was asked answered: accepted, declined, or
    seen. For the Admins who asked, and the unit the request came from."""
    fire = fire_at(designation, language)
    en_word, tl_word = _REQUEST_WORD.get(kind, ("request", "hiling"))
    if language == "tl":
        who = organization or "Ang ibang organisasyon"
        title, body = {
            "accepted": (
                f"Tinanggap ng {who}",
                f"Tinanggap ng {who} ang hiling na {tl_word} sa {fire}.",
            ),
            "declined": (
                f"Tinanggihan ng {who}",
                f"Hindi makakatulong ang {who} sa hiling na {tl_word} sa {fire}.",
            ),
        }.get(
            status,
            (
                f"Nakita ng {who} ang hiling",
                f"Nakita na ng {who} ang hiling na {tl_word} sa {fire}. Wala pang sagot.",
            ),
        )
        return title, _with_note(body, note)
    who = organization or "The other organization"
    title, body = {
        "accepted": (f"{who} accepted", f"{who} accepted the {en_word} request at {fire}."),
        "declined": (
            f"{who} declined",
            f"{who} can't help with the {en_word} request at {fire}.",
        ),
    }.get(
        status,
        (
            f"{who} saw the request",
            f"{who} saw the {en_word} request at {fire}. No answer yet.",
        ),
    )
    return title, _with_note(body, note)


def organization_request_taken_back(
    language: Language, *, kind: str, organization: str | None, designation: str | None
) -> tuple[str, str]:
    """The Admins who were asked hear that the help is no longer needed."""
    fire = fire_at(designation, language)
    en_word, tl_word = _REQUEST_WORD.get(kind, ("help", "tulong"))
    if language == "tl":
        who = organization or "ng ibang organisasyon"
        return (
            "Binawi ang hiling",
            f"Hindi na kailangan ng {who} ang hininging {tl_word} sa {fire}.",
        )
    who = organization or "The other organization"
    return "Request taken back", f"{who} no longer needs {en_word} at {fire}."
