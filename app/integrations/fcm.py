"""Firebase Cloud Messaging: app init + generic push service.

The Firebase Admin SDK is synchronous, so sends run in a worker thread. The push
service is FCM-only (no DB): callers fetch device tokens / choose topics and pass
them in. Used by Phase 8 (neighborhood alerts) and Phase 9 (lifecycle pushes).

v1.12.6: Android notification channels, created by the app (MainActivity.kt),
pick the sound. And when FCM will not start, the server says why, in words
safe to show anyone (no credential content).

v1.12.9: one channel per sound, playing the recordings chosen for the pilot.
Staff hear their own agency's sound (fire for Fire Volunteers and BFP,
police, medical, barangay); a neighbour's first alert plays the fire sound;
a resident's other pushes play the citizen sound. A silent channel only
vibrates, for the coordinator's reminder pings. Every push with a sound also
says which in its data (``sound_category``), so the app plays the same
recording when the push arrives while it is open.

v1.12.65: each recording plays only for what it was made for (``recordings_for``),
an alert without one of its own only vibrates, and alerts that come close
together wait for each other, so every one is heard to its end.

v1.12.74: news for every citizen goes to Google once, for all phones of a topic
(app/services/citizen_phones.py).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re
import time
from collections.abc import Callable, Coroutine, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Literal

import firebase_admin
from firebase_admin import credentials, exceptions, messaging

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger(__name__)

_FCM_APP_NAME = "replit-fcm"
_fcm_app: firebase_admin.App | None = None

# Google's library opens a thread for each phone of a message and keeps ten
# connections, so ten phones at a time cost it a fifth of what five hundred do;
# and it takes no more than five hundred at all: one more, and nobody was told
# (v1.12.74).
_PHONES_AT_ONCE = 10
# How long it waits for Google's answer; it was two minutes.
_ANSWER_S = 15
# A phone that Google could not reach just now is tried again after these.
_AGAIN_S = (1.0, 4.0)

# A new fire is never behind anything else that is being sent.
_alarms = ThreadPoolExecutor(max_workers=3, thread_name_prefix="fcm-alarm")
_news = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fcm-news")

FcmState = Literal["unconfigured", "failed", "ready"]

SoundCategory = Literal[
    "fire",
    "police",
    "medical",
    "barangay",
    "citizen",
    "verified",
    "on_route",
    "on_scene",
    "fire_out",
    "rejected",
    # v1.12.33: the National ID review's result ("custom national id verified
    # sound (id verified and rejected)").
    "id_verified",
    "id_rejected",
    # v1.12.42: "Fire verified" for a far fire, in English or Tagalog.
    "far_en",
    "far_tl",
    # v1.12.62: a request to BFP for a higher alarm, an alarm that was raised
    # and a fire code that asks for help, in English or Tagalog.
    "alarm_request_en",
    "alarm_request_tl",
    "alarm_raised_en",
    "alarm_raised_tl",
    "fire_code_en",
    "fire_code_tl",
]

# The channels the app creates (android/app/src/main/kotlin/.../MainActivity.kt)
# and the recording each plays (res/raw/sound_<category>.mp3). Android picks
# the sound from the channel; ``sound`` is for phones before Android 8. A
# channel's sound is fixed once the phone has made it, so a new recording
# needs a new channel id here and in the app.
#
# v1.12.25 (9 November): "rejected" has its own recording, where it played the
# general one. Its file, sound_rejected, sorts before sound_verified, and a
# channel a phone made before app v1.12.23 holds its file by number, so on
# such a phone "citizen_verified_v1" would now play the rejected recording:
# verified moves to "citizen_verified_v2", which names its file. An app before
# v1.12.33 has neither new channel and plays the phone's tone for those two.
#
# v1.12.27 (12 November): "vibration when notifying ... every stage and every
# notif". The agency alert channels always vibrated; the citizen ones and
# "updates" did not, and a channel's settings are fixed once a phone has
# made it, so app v1.12.35 makes vibrating copies with new ids, named here.
# An app before v1.12.35 has none of them, and shows those pushes on its
# default channel, with the phone's tone.
#
# v1.12.33: these are the channels of an app before v1.12.42 (below).
SOUND_CHANNELS: dict[SoundCategory, str] = {
    "fire": "alert_fire",
    "police": "alert_police",
    "medical": "alert_medical",
    "barangay": "alert_barangay",
    "citizen": "citizen_updates_v2",
    "verified": "citizen_verified_v3",
    "on_route": "citizen_on_route_v2",
    "on_scene": "citizen_on_scene_v2",
    "fire_out": "citizen_fire_out_v2",
    "rejected": "citizen_rejected_v2",
}

# v1.12.33 (13 November 2026: "check all of the sounds and apply it to the
# new. because we found some errors in sound"; "No phone tone anywhere"):
# every sound anew. A phone that had the app before v1.12.23 still holds
# alert_fire, alert_police, alert_medical and alert_barangay by resource
# number, and the recordings added since moved those numbers ("alert_medical"
# played fire out, "alert_police" medical). App v1.12.42 deletes every sound
# channel it had and makes these, each naming its file, so every phone plays
# the supplied recordings whatever it had before. The two new ones play the
# National ID review's result. A phone on an older app is told on the
# channels it has (SOUND_CHANNELS); the server tells them apart by the
# version each phone registered with (``versions`` in send_to_tokens).
CHANNELS_V2_SINCE = (1, 12, 42)
SOUND_CHANNELS_V2: dict[SoundCategory, str] = {
    "fire": "alert_fire_v2",
    "police": "alert_police_v2",
    "medical": "alert_medical_v2",
    "barangay": "alert_barangay_v2",
    "citizen": "citizen_nearby_v1",
    "verified": "citizen_verified_v4",
    "on_route": "citizen_on_route_v3",
    "on_scene": "citizen_on_scene_v3",
    "fire_out": "citizen_fire_out_v3",
    "rejected": "citizen_rejected_v3",
    "id_verified": "id_verified_v1",
    "id_rejected": "id_rejected_v1",
    # v1.12.42: a far fire's voice, by language (fire_broadcast.py). Only
    # app v1.12.53 and later have these two (FAR_VOICE_SINCE).
    "far_en": "citizen_far_en_v1",
    "far_tl": "citizen_far_tl_v1",
    # v1.12.62: staff voices, by language. Only app v2.0.6 to v2.0.8 have
    # these six (STAFF_VOICES_SINCE); a later one has RHYTHM_CHANNELS.
    "alarm_request_en": "alarm_request_en_v1",
    "alarm_request_tl": "alarm_request_tl_v1",
    "alarm_raised_en": "alarm_raised_en_v1",
    "alarm_raised_tl": "alarm_raised_tl_v1",
    "fire_code_en": "fire_code_en_v1",
    "fire_code_tl": "fire_code_tl_v1",
}

# v1.12.42 (18 Nov 2026: "create a placeholder for voice for far incidents
# (outside 100m). and remain the sound of near incident"): "Fire verified",
# which every resident gets once staff verify a fire, plays a voice of its own
# in the reader's language (res/raw/sound_far_en.mp3, sound_far_tl.mp3),
# placeholders until the team's own recordings replace them under the same
# names. App v1.12.53 makes their channels; an older app hears the citizen
# recording, as before.
FAR_VOICE_SINCE = (1, 12, 53)


def has_far_voice(installed: str | None) -> bool:
    """Whether a phone on ``installed`` has the far-fire voices (app v1.12.53)."""
    version = app_version_of(installed)
    return version is not None and version >= FAR_VOICE_SINCE


def far_voice(language: str) -> SoundCategory:
    """The far-fire voice in [language]: Tagalog, else English."""
    return "far_tl" if language == "tl" else "far_en"


# v1.12.62 (25 Dec 2026: "put the sounds"): "Fire escalation request", "Fire
# escalated" and "Fire code" say what they are, in the reader's language
# (res/raw/sound_<voice>_en.mp3, _tl.mp3), where all three rang as a new fire.
# App v2.0.6 makes their channels. A phone on an older app has neither the
# channels nor the files, so it vibrates (v1.12.65; it rang as a new fire).
STAFF_VOICES_SINCE = (2, 0, 6)
StaffVoice = Literal["alarm_request", "alarm_raised", "fire_code"]
_STAFF_VOICES: dict[StaffVoice, tuple[SoundCategory, SoundCategory]] = {
    "alarm_request": ("alarm_request_en", "alarm_request_tl"),
    "alarm_raised": ("alarm_raised_en", "alarm_raised_tl"),
    "fire_code": ("fire_code_en", "fire_code_tl"),
}
STAFF_VOICE_SOUNDS: frozenset[SoundCategory] = frozenset(
    sound for pair in _STAFF_VOICES.values() for sound in pair
)


def staff_voice(voice: StaffVoice, language: str) -> SoundCategory:
    """The recording of ``voice`` in [language]: Tagalog, else English."""
    english, tagalog = _STAFF_VOICES[voice]
    return tagalog if language == "tl" else english


def has_staff_voices(installed: str | None) -> bool:
    """Whether a phone on ``installed`` has the staff voices (app v2.0.6)."""
    version = app_version_of(installed)
    return version is not None and version >= STAFF_VOICES_SINCE


# v1.12.63 (25 Dec 2026, answered: "Own rhythm per alert"): a crew can tell a
# new fire, a call for help and a raised alarm apart with the phone in a
# pocket. In milliseconds: off, on, off, on ... Three long ones are a new fire
# and all other news. The app has the same (Rhythm in lib/alerts/buzz.dart).
_HELP = (0, 120, 90, 120, 90, 480)
_RAISED = (0, 260, 110, 260, 110, 260, 110, 260)
RHYTHMS: dict[SoundCategory, tuple[int, ...]] = {
    "alarm_request_en": _HELP,
    "alarm_request_tl": _HELP,
    "alarm_raised_en": _RAISED,
    "alarm_raised_tl": _RAISED,
    "fire_code_en": _HELP,
    "fire_code_tl": _HELP,
}

# A channel's vibration is fixed once the phone has made it, so app v2.0.9
# makes these channels in place of the staff voices' first ones, and deletes
# those.
RHYTHMS_SINCE = (2, 0, 9)
RHYTHM_CHANNELS: dict[SoundCategory, str] = {sound: f"{sound}_v2" for sound in RHYTHMS}


def has_rhythms(installed: str | None) -> bool:
    """Whether a phone on ``installed`` has RHYTHM_CHANNELS (app v2.0.9)."""
    version = app_version_of(installed)
    return version is not None and version >= RHYTHMS_SINCE


# v1.12.65 (27 Dec 2026: "make the notification strictly on the lifecycle only
# (please hear the voices to match their sound specifically on that function
# only"): what each recording is for, as the folder NOTIFICATION SOUNDS has it.
# Until then a second truck on its way played "Nearby incident" to whoever had
# reported the fire, and a call for help, a request for water and a "no" from
# BFP all rang as a new fire.
#
# An alert that is not here has no recording: it only vibrates. The app has the
# same table (AlertSound in lib/alerts/alert_sound.dart).
_AGENCY_ALARMS: frozenset[SoundCategory] = frozenset({"fire", "police", "medical", "barangay"})

# The stages of a report, for whoever filed it: REPORT ACKNOWLEDGED, ON ROUTE,
# ON SCENE, FIRE OUT and REJECTED. A unit that found no fire (declined) ends the
# report like a rejection does (v1.12.56).
STAGE_SOUNDS: dict[str, SoundCategory] = {
    "incident_verified": "verified",
    "incident_en_route": "on_route",
    "incident_arrived": "on_scene",
    "incident_resolved": "fire_out",
    "incident_rejected": "rejected",
    "incident_declined": "rejected",
}

_RECORDINGS: dict[str, frozenset[SoundCategory]] = {
    # <AGENCY>_NEW INCIDENT: a new fire, and its reminders to a coordinator who
    # has not opened it.
    "incident_new": _AGENCY_ALARMS,
    "incident_reminder": _AGENCY_ALARMS,
    # 01 NEARBY INCIDENT, and 05 FIRE OUT for whoever heard it; OUTSIDE INCIDENT
    # for a fire farther away.
    "neighborhood_alert": frozenset({"citizen"}),
    "nearby_fire_out": frozenset({"fire_out"}),
    "fire_verified": frozenset({"far_en", "far_tl"}),
    # ID VERIFIED and ID NOT VERIFIED.
    "national_id_reviewed": frozenset({"id_verified", "id_rejected"}),
    # Fire Escalation Request, Fire Escalated and FIRE CODE.
    "alarm_request": frozenset(_STAFF_VOICES["alarm_request"]),
    "alarm_raised": frozenset(_STAFF_VOICES["alarm_raised"]),
    "alarm_request_answered": frozenset(_STAFF_VOICES["alarm_raised"]),
    "fire_code": frozenset(_STAFF_VOICES["fire_code"]),
    # "Send a test alert": the alarm that person would hear.
    "test": _AGENCY_ALARMS | {"citizen"},
}


def recordings_for(data: Mapping[str, str]) -> frozenset[SoundCategory]:
    """The recordings an alert with this ``data`` may play; none: it vibrates.

    A stage plays its own and no other stage's. Of BFP's two answers to a
    request only the yes is "Fire escalated".
    """
    type_ = data.get("type", "")
    if type_ == "incident_update":
        stage = STAGE_SOUNDS.get(data.get("event", ""))
        return frozenset() if stage is None else frozenset({stage})
    if type_ == "alarm_request_answered" and data.get("status") != "approved":
        return frozenset()
    return _RECORDINGS.get(type_, frozenset())


def _has_recording(installed: str | None, sound: SoundCategory) -> bool:
    """Whether the app a phone has, ``installed``, came with ``sound``."""
    if sound in STAFF_VOICE_SOUNDS:
        return has_staff_voices(installed)
    if sound in ("far_en", "far_tl"):
        return has_far_voice(installed)
    return sound in SOUND_CHANNELS or has_new_channels(installed)


# How long each recording plays, in seconds (assets/sounds in replit-android).
_SECONDS: dict[SoundCategory, float] = {
    "fire": 5.1,
    "police": 5.1,
    "medical": 5.1,
    "barangay": 5.1,
    "citizen": 5.1,
    "verified": 1.7,
    "on_route": 2.0,
    "on_scene": 2.2,
    "fire_out": 4.4,
    "rejected": 3.6,
    "id_verified": 2.3,
    "id_rejected": 5.8,
    "far_en": 3.9,
    "far_tl": 2.6,
    "alarm_request_en": 2.9,
    "alarm_request_tl": 3.1,
    "alarm_raised_en": 2.8,
    "alarm_raised_tl": 2.6,
    "fire_code_en": 3.2,
    "fire_code_tl": 3.0,
}


# What a phone lights up and shows on its lock screen for: a new fire, and
# what the crews on one are told aloud.
_URGENT: frozenset[SoundCategory] = STAFF_VOICE_SOUNDS | {"fire", "police", "medical", "barangay"}


_APP_VERSION = re.compile(r"^\d+\.\d+\.\d+$")


def app_version_of(installed: str | None) -> tuple[int, ...] | None:
    """The version a phone registered with: "1.12.36 (58)" reads as 1.12.36,
    anything else as None.
    """
    core = (installed or "").strip().split(" ")[0]
    if not _APP_VERSION.match(core):
        return None
    return tuple(map(int, core.split(".")))


def has_new_channels(installed: str | None) -> bool:
    """Whether a phone on ``installed`` has SOUND_CHANNELS_V2 (app v1.12.42).
    A phone that never said has not.
    """
    version = app_version_of(installed)
    return version is not None and version >= CHANNELS_V2_SINCE


def token_versions(rows: Iterable[Mapping[str, Any]]) -> dict[str, str | None]:
    """Each device token's app version, from device_tokens rows that have both
    (``fcm_token``, ``app_version``): what send_to_tokens' ``versions`` takes.
    """
    return {row["fcm_token"]: row.get("app_version") for row in rows}


UPDATES_CHANNEL = "updates_v2"
SILENT_CHANNEL = "silent_ping"

# v1.12.29: "New Update!" (app/workers/app_updates.py) has a channel of its
# own, so a phone's settings can quiet it apart from the rest. The phone's own
# tone for now, and vibration; when the update's recording is chosen, it gets
# a new channel id, here and in the app (app v1.12.37 makes this one). An app
# before v1.12.37 shows it on its default channel.
APP_UPDATES_CHANNEL = "app_updates_v1"

# v1.12.30: "New Update!" with its own recording, in the reader's language
# (12 November 2026: "update notification sound ... put it"; answered: by
# language). App v1.12.38 makes a channel for each, holding its recording
# (res/raw/update_en.mp3, update_tl.mp3); an app before it has neither, so
# it is still told on APP_UPDATES_CHANNEL, with the phone's tone.
APP_UPDATE_RECORDINGS: dict[str, tuple[str, str]] = {
    "en": ("app_update_en_v1", "update_en"),
    "tl": ("app_update_tl_v1", "update_tl"),
}
APP_UPDATE_RECORDINGS_SINCE = (1, 12, 38)

# Whose sound a staff member hears: their own agency's. The two fire agencies
# share the fire recording.
_AGENCY_SOUND: dict[str, SoundCategory] = {
    "fire_volunteer": "fire",
    "bfp": "fire",
    "police": "police",
    "medical": "medical",
    "barangay": "barangay",
}


def sound_for_agency(agency: str | None) -> SoundCategory:
    """The sound a staff member of ``agency`` hears for their alerts."""
    return _AGENCY_SOUND.get(agency or "", "fire")


# Why push is or is not working, kept so a caller can say so. Without it, a
# server with no credentials and a server whose credentials would not load both
# answered a test push with "sent to 0 devices; 0 failed" — a success message
# for a push that never left.
_fcm_state: FcmState = "unconfigured"

# Why it failed, in a sentence an administrator can act on. Never the error
# text itself: a credentials parser's message can quote the credentials.
_fcm_reason: str | None = None

# The repository root, so a relative credentials path means the same file
# whichever directory the server was started from.
_ROOT = Path(__file__).resolve().parents[2]


def fcm_status() -> FcmState:
    """'ready' when FCM initialised; otherwise why it did not."""
    return _fcm_state


def fcm_failure_reason() -> str | None:
    """What to fix when push will not start (None when it started or is unset)."""
    return _fcm_reason


class _CredentialsError(Exception):
    """Credentials that cannot be used, with a reason safe to show."""


def _json_problem(text: str, exc: json.JSONDecodeError) -> str:
    """Where a pasted value stops being JSON, without quoting any of it."""
    if not text.startswith("{"):
        return "it does not start with {"
    if not text.endswith("}"):
        return "it stops before the closing } (was only part of the file pasted?)"
    return f"{exc.msg} at line {exc.lineno}, column {exc.colno}"


def _service_account(raw: str) -> dict[str, object]:
    """Parse FCM_CREDENTIALS_JSON, forgiving the usual ways a paste goes wrong.

    Hosts take the value as typed, so a value copied from a .env line keeps its
    surrounding quotes; some dashboards double the backslashes in the private
    key's line breaks, and some turn them into real line breaks, which strict
    JSON refuses inside a string. A value saved base64-encoded (one line, so
    nothing can mangle it) is decoded. All of these are undone here; anything
    else is reported with where it went wrong, never with what it says.
    """
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1].strip()
    if text and not text.startswith("{"):
        try:
            decoded = base64.b64decode(text, validate=True).decode("utf-8").strip()
        except (binascii.Error, UnicodeDecodeError):
            decoded = ""
        if decoded.startswith("{"):
            text = decoded
    try:
        # strict=False: real line breaks inside the private key are accepted.
        data = json.loads(text, strict=False)
    except json.JSONDecodeError as exc:
        raise _CredentialsError(
            f"FCM_CREDENTIALS_JSON is not valid JSON: {_json_problem(text, exc)}. "
            "Paste the whole service-account file, from { to }, with nothing "
            "around it — or use a Render Secret File and set FCM_CREDENTIALS_FILE "
            "to its path (/etc/secrets/<name>.json)."
        ) from exc
    if not isinstance(data, dict) or data.get("type") != "service_account":
        raise _CredentialsError(
            "FCM_CREDENTIALS_JSON is JSON but not a Firebase service-account key "
            "(Firebase console > Project settings > Service accounts > Generate new "
            "private key)."
        )
    key = data.get("private_key")
    if isinstance(key, str) and "\\n" in key and "\n" not in key:
        data["private_key"] = key.replace("\\n", "\n")
    return data


def _credentials_path(raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else _ROOT / path


def init_fcm() -> None:
    """Initialize the Firebase app from config. No-op if unconfigured or already done."""
    global _fcm_app, _fcm_state, _fcm_reason
    if _fcm_app is not None:
        return
    _fcm_reason = None
    settings = get_settings()
    if not settings.fcm_configured:
        _fcm_state = "unconfigured"
        log.warning("fcm_not_configured", detail="FCM credentials missing; push disabled")
        return
    try:
        if settings.fcm_credentials_json:
            cred = credentials.Certificate(_service_account(settings.fcm_credentials_json))
        else:
            path = _credentials_path(settings.fcm_credentials_file)
            if not path.is_file():
                # The usual way this goes wrong on a host: the variable was
                # copied from a laptop's .env, and the file it names is
                # gitignored, so it was never deployed.
                raise _CredentialsError(
                    f"FCM_CREDENTIALS_FILE names {path.name}, which is not on this "
                    "server. On a host, set FCM_CREDENTIALS_JSON to the file's "
                    "contents instead."
                )
            cred = credentials.Certificate(str(path))
        _fcm_app = firebase_admin.initialize_app(
            cred, options={"httpTimeout": _ANSWER_S}, name=_FCM_APP_NAME
        )
        _fcm_state = "ready"
        log.info("fcm_initialized")
    except _CredentialsError as exc:
        _fcm_app = None
        _fcm_state = "failed"
        _fcm_reason = str(exc)
        log.error("fcm_init_failed", reason=_fcm_reason)
    except Exception:
        _fcm_app = None
        _fcm_state = "failed"
        _fcm_reason = (
            "The Firebase service-account key was refused. Generate a new private "
            "key in the Firebase console and set FCM_CREDENTIALS_JSON to it."
        )
        log.error("fcm_init_failed", exc_info=True)


def shutdown_fcm() -> None:
    """Delete the Firebase app on shutdown (idempotent)."""
    global _fcm_app, _fcm_state
    if _fcm_app is not None:
        try:
            firebase_admin.delete_app(_fcm_app)
        except Exception:
            log.warning("fcm_shutdown_failed", exc_info=True)
        _fcm_app = None
        _fcm_state = "unconfigured"


def android_config(
    *,
    sound: SoundCategory | None = None,
    silent: bool = False,
    tag: str | None = None,
    channel: str | None = None,
    recording: str | None = None,
    modern: bool = False,
    rhythms: bool = False,
) -> messaging.AndroidConfig:
    """How Android shows the push: which channel, and so which sound.

    ``sound`` names a recording (its channel plays it); ``silent`` only
    vibrates; neither is "New Update!" on an app too old for its recording,
    with the phone's own tone on ``channel`` (``APP_UPDATES_CHANNEL``) — or,
    with ``recording``, the recording of that name on ``channel``
    (``APP_UPDATE_RECORDINGS``; Android before 8 plays the file the push
    names). High priority either way, so it is delivered at once and shown
    while the app is closed. ``tag`` makes a later push about the same thing
    replace the earlier one in the shade instead of stacking under it.

    ``modern`` (v1.12.33): the phone has app v1.12.42's channels
    (``SOUND_CHANNELS_V2``).

    ``rhythms`` (v1.12.63): the phone has app v2.0.9's channels, where a staff
    voice also vibrates in a rhythm of its own (``RHYTHMS``). Android before 8
    has no channels and vibrates as the push says.
    """
    rhythm: tuple[int, ...] | None = None
    if silent:
        channel_id, file, phone_tone, urgent = SILENT_CHANNEL, None, False, True
    elif sound is not None and (modern or sound in SOUND_CHANNELS):
        channels = SOUND_CHANNELS_V2 if modern else SOUND_CHANNELS
        channel_id, file, phone_tone = channels[sound], f"sound_{sound}", False
        urgent = sound in _URGENT
        if rhythms and sound in RHYTHMS:
            channel_id, rhythm = RHYTHM_CHANNELS[sound], RHYTHMS[sound]
    else:
        channel_id, file, urgent = channel or UPDATES_CHANNEL, recording, False
        phone_tone = recording is None
    return messaging.AndroidConfig(
        priority="high",
        notification=messaging.AndroidNotification(
            channel_id=channel_id,
            sound=file,
            default_sound=phone_tone,
            default_vibrate_timings=rhythm is None,
            vibrate_timings_millis=list(rhythm) if rhythm else None,
            priority="max" if urgent else "high",
            visibility="public",
            tag=tag,
        ),
    )


@dataclass
class PushResult:
    """Outcome of a multicast push."""

    success_count: int = 0
    failure_count: int = 0
    invalid_tokens: list[str] = field(default_factory=list)

    @property
    def undelivered(self) -> bool:
        """No phone took it, though there are some that could have: worth
        another try. Not so for phones that are gone."""
        return not self.success_count and self.failure_count > len(self.invalid_tokens)

    def add(self, other: PushResult) -> None:
        """Count ``other`` in."""
        self.success_count += other.success_count
        self.failure_count += other.failure_count
        self.invalid_tokens += other.invalid_tokens


# v1.12.65 (27 Dec 2026: "the sound isn't responsive to every cycle"): a phone
# plays one alert at a time, and the next one's sound cuts off the one still
# playing. Acknowledged, On route and On scene can come within seconds, so all
# but the last were lost. The next recording now leaves the server when the
# phone has played the last one: the time each phone is free, by its token.
_GAP_SECONDS = 1.5  # for the way to the phone, which is not always as long
_LONGEST_WAIT = 15.0  # then it goes, whatever is playing
_free_at: dict[str, float] = {}
_waiting: set[asyncio.Task[None]] = set()


def _in_turn(
    tokens: list[str], sound: SoundCategory | None, now: float
) -> dict[float, list[str]]:
    """These phones by the seconds each still has to wait for ``sound``, which
    each then counts as playing. An alert that only vibrates waits for nothing.
    """
    if sound is None:
        return {0.0: tokens}
    for token in [t for t, at in _free_at.items() if at <= now]:
        del _free_at[token]
    waits: dict[float, list[str]] = {}
    for token in tokens:
        wait = round(min(_free_at.get(token, now) - now, _LONGEST_WAIT), 1)
        _free_at[token] = now + wait + _SECONDS[sound] + _GAP_SECONDS
        waits.setdefault(wait, []).append(token)
    return waits


def _send_after(wait: float, send: Callable[[], Coroutine[Any, Any, Any]]) -> None:
    """Run ``send`` in ``wait`` seconds, without holding up whoever asked."""

    async def in_a_moment() -> None:
        try:
            await asyncio.sleep(wait)
        except asyncio.CancelledError:
            pass  # The server is stopping: now, rather than never.
        await send()

    task = asyncio.create_task(in_a_moment())
    _waiting.add(task)
    task.add_done_callback(_waiting.discard)


async def send_waiting_alerts() -> None:
    """Send the alerts still waiting for their turn at once: the server stops."""
    await asyncio.sleep(0)  # One made just now has to be waiting to be woken.
    tasks = list(_waiting)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


# What Google says of a phone it could not reach just now, and may in a moment.
_PASSING = (
    exceptions.UnavailableError,
    exceptions.InternalError,
    exceptions.DeadlineExceededError,
    exceptions.ResourceExhaustedError,
    exceptions.UnknownError,
)


# The message for some phones.
_Build = Callable[[list[str]], messaging.MulticastMessage]


def _send_to(build: _Build, phones: list[str]) -> tuple[PushResult, list[str]]:
    """Send a message to these phones, ten at a time; what came of it, and the
    phones worth another try, which are not counted as failed yet. Blocks."""
    total = PushResult()
    again: list[str] = []
    silence = 0
    for start in range(0, len(phones), _PHONES_AT_ONCE):
        part = phones[start : start + _PHONES_AT_ONCE]
        # Three times ten phones in a row without an answer: Google is not to be
        # reached, and each of the others would wait for it as long.
        if silence >= 3:
            again += phones[start:]
            break
        try:
            answers = messaging.send_each_for_multicast(build(part), app=_fcm_app).responses
        except Exception:
            log.error("fcm_multicast_failed", phones=len(part), exc_info=True)
            again += part
            silence += 1
            continue
        passing = 0
        for token, answer in zip(part, answers, strict=False):
            if answer.success:
                total.success_count += 1
            elif isinstance(answer.exception, _PASSING):
                again.append(token)
                passing += 1
            else:
                total.failure_count += 1
                if isinstance(
                    answer.exception,
                    (messaging.UnregisteredError, messaging.SenderIdMismatchError),
                ):
                    total.invalid_tokens.append(token)
        silence = silence + 1 if passing == len(part) else 0
    return total, again


def _its_own(
    sound: SoundCategory | None, about: Mapping[str, str]
) -> SoundCategory | None:
    """``sound``, if this alert may play it (``recordings_for``)."""
    if sound is None or sound in recordings_for(about):
        return sound
    log.error("push_recording_not_its_own", type=about.get("type"), sound=sound)
    return None


def _content(
    about: Mapping[str, str],
    *,
    title: str,
    body: str,
    sound: SoundCategory | None,
    silent: bool = False,
    channel: str | None = None,
    **android: Any,
) -> dict[str, Any]:
    """What an alert says and how it sounds, for one phone or a whole topic."""
    payload = dict(about)
    felt = silent or (sound is None and channel is None)
    if felt:
        payload["silent"] = "true"
    elif sound is not None:
        payload["sound_category"] = sound
    return {
        "notification": messaging.Notification(title=title, body=body),
        "data": payload,
        "android": android_config(sound=sound, silent=felt, channel=channel, **android),
    }


@dataclass(frozen=True)
class TopicChange:
    """Phones put into a topic, or taken out of it: ``done``, and ``gone``, which
    have no RepLiT any more. Any other may work the next time."""

    done: list[str]
    gone: list[str]


# What Google says of a phone that has no RepLiT any more.
_NO_LONGER_THERE = ("NOT_FOUND", "INVALID_ARGUMENT")


def forget_turns() -> None:
    """Every phone is free again (the tests: each starts with no alert out)."""
    _free_at.clear()
    _waiting.clear()


class PushService:
    """Async wrapper over FCM send operations (no DB access)."""

    @property
    def is_available(self) -> bool:
        """True when the Firebase app initialized successfully."""
        return _fcm_app is not None

    async def send_to_tokens(
        self,
        *,
        tokens: list[str],
        title: str,
        body: str,
        data: dict[str, str] | None = None,
        sound: SoundCategory | None = None,
        silent: bool = False,
        tag: str | None = None,
        channel: str | None = None,
        recording: str | None = None,
        versions: Mapping[str, str | None] | None = None,
    ) -> PushResult:
        """Send a notification to many device tokens; report invalid ones for cleanup.

        ``sound`` plays that category's recording (see [android_config]), if
        that is what this alert may play (``recordings_for`` its ``data``) and
        the phone's app has it; otherwise, and without a ``sound``, it only
        vibrates (v1.12.65: never another alert's recording). ``silent`` says
        so outright. ``channel`` is the channel of a push with the phone's tone
        that has one of its own, or of ``recording``, the file it plays. The
        data says which, for the open app.

        ``versions`` (v1.12.33): each token's app version (``token_versions``).
        A phone on app v1.12.42 or later is told on ``SOUND_CHANNELS_V2``;
        every other phone, and every phone when ``versions`` is left out, on
        the channels an older app has. A staff voice vibrates in its own
        rhythm on app v2.0.9 and later (v1.12.63).

        A phone still playing the alert before gets this one when that has
        ended (``_in_turn``). This does not wait for it, and counts it as sent.
        """
        tokens = list(dict.fromkeys(token for token in tokens if token))
        if not tokens or _fcm_app is None:
            return PushResult()
        about = data or {}
        sound = None if silent else _its_own(sound, about)

        def _heard(token: str) -> tuple[bool, bool, SoundCategory | None]:
            """Whether this phone has the new channels and the rhythms, and the
            recording it plays."""
            installed = versions.get(token) if versions is not None else None
            modern = has_new_channels(installed)
            if sound is None or not _has_recording(installed, sound):
                return modern, False, None
            return modern, sound in RHYTHMS and has_rhythms(installed), sound

        groups: dict[tuple[bool, bool, SoundCategory | None], list[str]] = {}
        for token in tokens:
            groups.setdefault(_heard(token), []).append(token)

        def _message(
            group: list[str],
            modern: bool,
            rhythms: bool,
            group_sound: SoundCategory | None,
        ) -> messaging.MulticastMessage:
            return messaging.MulticastMessage(
                tokens=group,
                **_content(
                    about,
                    title=title,
                    body=body,
                    sound=group_sound,
                    silent=silent,
                    channel=channel,
                    tag=tag,
                    recording=recording,
                    modern=modern,
                    rhythms=rhythms,
                ),
            )

        now = time.monotonic()
        turns: dict[float, list[tuple[list[str], _Build]]] = {}
        for (modern, rhythms, group_sound), group in groups.items():
            build = partial(
                _message, modern=modern, rhythms=rhythms, group_sound=group_sound
            )
            for wait, phones in _in_turn(group, group_sound, now).items():
                turns.setdefault(wait, []).append((phones, build))

        total = PushResult()
        pool = _alarms if about.get("type") == "incident_new" else _news
        for wait, batch in turns.items():
            if wait > 0:
                _send_after(wait, partial(self._multicast, batch, pool))
                total.success_count += sum(len(phones) for phones, _ in batch)
            else:
                total.add(await self._multicast(batch, pool))
        return total

    async def _multicast(
        self, batch: list[tuple[list[str], _Build]], pool: ThreadPoolExecutor
    ) -> PushResult:
        """Send each message to its phones now. A failure is counted, never
        raised, and keeps nobody else from being told."""
        loop = asyncio.get_running_loop()
        total = PushResult()
        for phones, build in batch:
            waiting, took = phones, 0
            for wait in (0.0, *_AGAIN_S):
                if wait:
                    await asyncio.sleep(wait)
                sent, waiting = await loop.run_in_executor(pool, _send_to, build, waiting)
                total.add(sent)
                took += sent.success_count
                # Nobody at all took it: that is Google or the network, and the
                # caller's to try again when it is back.
                if not waiting or not took:
                    break
            total.failure_count += len(waiting)
        return total

    async def send_to_topic(
        self,
        *,
        topic: str,
        title: str,
        body: str,
        data: dict[str, str] | None = None,
        sound: SoundCategory | None = None,
        tag: str | None = None,
    ) -> bool:
        """One message for every phone in ``topic``; True once Google has it. Which
        phones got it, Google does not say.

        They all have to have the recording ``sound``; without one they vibrate.
        """
        if _fcm_app is None:
            return False
        about = data or {}
        message = messaging.Message(
            topic=topic,
            **_content(
                about, title=title, body=body, sound=_its_own(sound, about), tag=tag, modern=True
            ),
        )
        loop = asyncio.get_running_loop()
        for wait in (0.0, *_AGAIN_S):
            if wait:
                await asyncio.sleep(wait)
            try:
                await loop.run_in_executor(
                    _news, partial(messaging.send, message, app=_fcm_app)
                )
                return True
            except _PASSING:
                log.warning("fcm_topic_not_taken_yet", topic=topic, exc_info=True)
            except Exception:
                log.error("fcm_topic_failed", topic=topic, exc_info=True)
                return False
        return False

    async def join_topic(self, topic: str, tokens: list[str]) -> TopicChange | None:
        """Put these phones into ``topic``, a thousand at most; None: Google is not
        to be reached."""
        return await self._change_topic(messaging.subscribe_to_topic, topic, tokens)

    async def leave_topic(self, topic: str, tokens: list[str]) -> TopicChange | None:
        """Take them out again, as :meth:`join_topic`."""
        return await self._change_topic(messaging.unsubscribe_from_topic, topic, tokens)

    async def _change_topic(
        self, change: Callable[..., Any], topic: str, tokens: list[str]
    ) -> TopicChange | None:
        if _fcm_app is None:
            return None
        try:
            answer = await asyncio.get_running_loop().run_in_executor(
                _news, partial(change, tokens, topic, app=_fcm_app)
            )
        except Exception:
            log.warning("fcm_topic_not_changed", topic=topic, phones=len(tokens), exc_info=True)
            return None
        wrong = {error.index: error.reason for error in answer.errors}
        return TopicChange(
            done=[token for n, token in enumerate(tokens) if n not in wrong],
            gone=[token for n, token in enumerate(tokens) if wrong.get(n) in _NO_LONGER_THERE],
        )
