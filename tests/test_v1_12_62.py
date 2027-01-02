"""v1.12.62: an escalation and a fire code each have a voice.

25 Dec 2026: "put the sounds": six recordings, "Fire Escalation Request",
"Fire Escalated" and "Fire Code", each in English and Filipino. Answered: the
request to BFP's coordinators; Escalated to the crews and coordinators of that
fire and to whoever asked; Fire Code for the codes that ask for help. Until then
all three rang with the fire alarm. An app before v2.0.6 has neither the
recordings nor their channels: it vibrates (v1.12.65), since the fire alarm is
for a new fire.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.integrations import fcm
from app.integrations.fcm import (
    SILENT_CHANNEL,
    SOUND_CHANNELS_V2,
    STAFF_VOICE_SOUNDS,
    STAFF_VOICES_SINCE,
    PushService,
    StaffVoice,
    android_config,
    has_staff_voices,
    staff_voice,
)
from app.services import alarm_notify, fire_code_notify, incident_notify

AREA = uuid4()
VOICES: tuple[StaffVoice, ...] = ("alarm_request", "alarm_raised", "fire_code")


# --------------------------------------------------------------------------- #
# The recordings and their channels (app v2.0.6, MainActivity.kt)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("voice", VOICES)
def test_each_voice_plays_its_own_file_on_its_own_channel(voice: StaffVoice) -> None:
    for language in ("en", "tl"):
        sound = staff_voice(voice, language)
        assert sound == f"{voice}_{language}"
        note = android_config(sound=sound, modern=True).notification
        assert note.channel_id == SOUND_CHANNELS_V2[sound] == f"{voice}_{language}_v1"
        assert note.sound == f"sound_{sound}"
        assert note.default_sound is False
        assert note.priority == "max", "as urgent as the fire alarm it replaces"


def test_an_unknown_language_reads_english() -> None:
    assert staff_voice("fire_code", "") == "fire_code_en"


@pytest.mark.parametrize(
    ("installed", "has"),
    [
        ("2.0.6", True),
        ("2.0.6 (100) play", True),
        ("2.1.0", True),
        ("2.0.5 (99) play", False),
        ("1.12.71", False),
        (None, False),
        ("dev", False),
    ],
)
def test_the_voices_are_for_app_2_0_6_and_later(installed: str | None, has: bool) -> None:
    assert STAFF_VOICES_SINCE == (2, 0, 6)
    assert has_staff_voices(installed) is has


# --------------------------------------------------------------------------- #
# One push, each phone in the recording it has
# --------------------------------------------------------------------------- #
@pytest.fixture
def messages(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    sent: list[Any] = []

    def multicast(message: Any, app: Any = None) -> Any:
        sent.append(message)
        ok = SimpleNamespace(success=True, exception=None)
        return SimpleNamespace(
            success_count=len(message.tokens),
            failure_count=0,
            responses=[ok] * len(message.tokens),
        )

    monkeypatch.setattr(fcm, "_fcm_app", object())
    monkeypatch.setattr(fcm.messaging, "send_each_for_multicast", multicast)
    return sent


@pytest.mark.parametrize("sound", sorted(STAFF_VOICE_SOUNDS))
async def test_a_phone_without_the_voice_only_vibrates(
    messages: list[Any], sound: Any
) -> None:
    result = await PushService().send_to_tokens(
        tokens=["old", "new", "older", "unknown", "new2"],
        title="Alarm raised: 3rd alarm",
        body="The fire is now at 3rd alarm.",
        data={"type": sound.rpartition("_")[0]},
        sound=sound,
        tag="alarm-1",
        versions={
            "new": "2.0.6 (100) play",
            # App v2.0.9 has channels of its own: test_v1_12_63.py.
            "new2": "2.0.8 (102) play",
            "old": "2.0.5 (99) play",
            "older": "1.12.40",
            "unknown": None,
        },
    )
    assert result.success_count == 5
    # The open app plays what sound_category names, and nothing for "silent".
    heard = {
        token: (
            m.android.notification.channel_id,
            m.android.notification.sound,
            {k: v for k, v in m.data.items() if k != "type"},
        )
        for m in messages
        for token in m.tokens
    }
    voice = (SOUND_CHANNELS_V2[sound], f"sound_{sound}", {"sound_category": sound})
    felt = (SILENT_CHANNEL, None, {"silent": "true"})
    assert heard == {
        "new": voice, "new2": voice, "old": felt, "older": felt, "unknown": felt,
    }
    assert all(m.android.notification.tag == "alarm-1" for m in messages)


# --------------------------------------------------------------------------- #
# Who hears which
# --------------------------------------------------------------------------- #
ENGLISH, TAGALOG, NEIGHBOUR, RAISER = (uuid4() for _ in range(4))


class _Push:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_to_tokens(self, **message: Any) -> Any:
        self.sent.append(message)
        return SimpleNamespace(invalid_tokens=[])

    def heard(self) -> dict[str, tuple[Any, Any]]:
        return {
            token: (m.get("sound"), bool(m.get("silent")))
            for m in self.sent
            for token in m["tokens"]
        }


class _Db:
    """A coordinator who reads English, a crew who reads Tagalog, a neighbour."""

    async def fetchval(self, query: str, *args: Any) -> Any:
        if "selected_agencies" in query:
            return ["fire_volunteer"]
        if "citizen_news" in query:
            return False  # Not everybody heard of this fire.
        return "Near F. Victor Street"

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
        if "full_name" in query:
            return {"full_name": "Ana Cruz", "org": "BFP Pasay"}
        return {"designation": "Near F. Victor Street"}

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        if "select id, language" in query:
            return [{"id": i, "language": "tl" if i == TAGALOG else "en"} for i in args[0]]
        if "device_tokens" in query:
            ids: list[UUID] = args[0] if isinstance(args[0], list) else [args[0]]
            return [
                {"user_id": i, "fcm_token": str(i), "app_version": "2.0.6 (100)"} for i in ids
            ]
        if "neighborhood_notifications" in query:
            return [{"id": NEIGHBOUR}]
        return [{"id": i, "responder_id": i} for i in (ENGLISH, TAGALOG)]

    async def execute(self, *_: Any) -> str:
        return "OK"


@pytest.fixture
def push(monkeypatch: pytest.MonkeyPatch) -> _Push:
    recorder = _Push()

    async def no_inbox(*_: Any, **__: Any) -> None:
        return None

    for module in (incident_notify, alarm_notify, fire_code_notify):
        monkeypatch.setattr(module, "PushService", lambda: recorder)
        monkeypatch.setattr(module, "record_inbox", no_inbox)
    return recorder


async def test_bfp_hears_a_request_in_their_language(push: _Push) -> None:
    await incident_notify.notify_bfp_alarm_request(
        _Db(), AREA, RAISER, "second_alarm",  # type: ignore[arg-type]
    )
    assert push.heard() == {
        str(ENGLISH): ("alarm_request_en", False),
        str(TAGALOG): ("alarm_request_tl", False),
    }


async def test_a_raise_is_said_to_its_crews_and_only_felt_by_citizens(push: _Push) -> None:
    await alarm_notify.notify_alarm_raised(
        _Db(), AREA, "third_alarm", RAISER, push=push,  # type: ignore[arg-type]
    )
    assert push.heard() == {
        str(ENGLISH): ("alarm_raised_en", False),
        str(TAGALOG): ("alarm_raised_tl", False),
        str(NEIGHBOUR): (None, True),
    }


@pytest.mark.parametrize(
    ("status", "heard"),
    [("approved", ("alarm_raised_tl", False)), ("rejected", (None, True))],
)
async def test_whoever_asked_hears_it_raised_and_only_feels_a_no(
    push: _Push, status: str, heard: tuple[str | None, bool]
) -> None:
    request = SimpleNamespace(
        id=uuid4(), status=status, area_id=AREA, area_designation="Near F. Victor Street",
        requested_alarm_level="second_alarm", requested_by=TAGALOG, review_notes=None,
    )
    await incident_notify.notify_alarm_request_answered(_Db(), request)  # type: ignore[arg-type]
    assert push.heard() == {str(TAGALOG): heard}


@pytest.mark.parametrize("code", ["FC-6", "FC-7", "FC-8"])
async def test_a_code_that_asks_for_help_is_said_aloud(push: _Push, code: str) -> None:
    await fire_code_notify.notify_fire_code(
        _Db(), AREA, code, "Water Supply Needed", RAISER,  # type: ignore[arg-type]
    )
    assert push.heard() == {
        str(ENGLISH): ("fire_code_en", False),
        str(TAGALOG): ("fire_code_tl", False),
    }


@pytest.mark.parametrize("code", ["FC-1", "FC-2", "FC-3", "FC-4", "FC-5"])
async def test_a_code_that_only_reports_still_only_vibrates(push: _Push, code: str) -> None:
    await fire_code_notify.notify_fire_code(
        _Db(), AREA, code, "On Scene", RAISER,  # type: ignore[arg-type]
    )
    assert push.heard()
    assert set(push.heard().values()) == {(None, True)}
