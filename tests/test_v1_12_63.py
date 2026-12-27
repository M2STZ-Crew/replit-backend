"""v1.12.63: a rhythm for each alert.

25 Dec 2026, answered: "Own rhythm per alert": a crew can tell a new fire, a
call for help and a raised alarm apart with the phone in a pocket. A channel's
vibration is fixed once the phone has made it, so app v2.0.9 makes the staff
voices' channels anew, and the server names those to such a phone only.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.integrations import fcm
from app.integrations.fcm import (
    RHYTHM_CHANNELS,
    RHYTHMS,
    RHYTHMS_SINCE,
    SOUND_CHANNELS,
    SOUND_CHANNELS_V2,
    STAFF_VOICE_SOUNDS,
    PushService,
    SoundCategory,
    android_config,
    has_rhythms,
)


# --------------------------------------------------------------------------- #
# The rhythms and their channels (app v2.0.9, MainActivity.kt)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("sound", sorted(STAFF_VOICE_SOUNDS))
def test_each_staff_voice_vibrates_in_a_rhythm(sound: SoundCategory) -> None:
    note = android_config(sound=sound, modern=True, rhythms=True).notification
    assert note.channel_id == RHYTHM_CHANNELS[sound] == f"{sound}_v2"
    assert note.sound == f"sound_{sound}"
    assert note.priority == "max"
    # Android before 8 has no channels: the push itself says how.
    assert note.vibrate_timings_millis == list(RHYTHMS[sound])
    assert note.default_vibrate_timings is False


def test_a_call_for_help_and_a_raised_alarm_feel_different() -> None:
    assert RHYTHMS["fire_code_en"] == RHYTHMS["alarm_request_en"]
    assert RHYTHMS["alarm_raised_en"] != RHYTHMS["fire_code_en"]
    for voice in ("alarm_request", "alarm_raised", "fire_code"):
        assert RHYTHMS[f"{voice}_en"] == RHYTHMS[f"{voice}_tl"]  # type: ignore[index]
    for rhythm in RHYTHMS.values():
        assert rhythm[0] == 0, "it starts at once"
        assert len(rhythm) % 2 == 0, "off, on, off, on: it ends on a vibration"


def test_new_ids_so_a_phone_makes_them_anew() -> None:
    ids = list(RHYTHM_CHANNELS.values())
    assert set(RHYTHM_CHANNELS) == STAFF_VOICE_SOUNDS
    assert len(ids) == len(set(ids))
    assert not set(ids) & {*SOUND_CHANNELS.values(), *SOUND_CHANNELS_V2.values()}


@pytest.mark.parametrize("sound", ["fire", "police", "medical", "barangay", "citizen", "far_tl"])
def test_every_other_alert_vibrates_as_before(sound: SoundCategory) -> None:
    note = android_config(sound=sound, modern=True, rhythms=True).notification
    assert note.channel_id == SOUND_CHANNELS_V2[sound]
    assert note.default_vibrate_timings is True
    assert note.vibrate_timings_millis is None


@pytest.mark.parametrize(
    ("installed", "has"),
    [
        ("2.0.9", True),
        ("2.0.9 (103) play", True),
        ("2.0.10", True),
        ("2.1.0", True),
        ("2.0.8 (102) play", False),
        ("1.12.71", False),
        (None, False),
        ("dev", False),
    ],
)
def test_the_rhythms_are_for_app_2_0_9_and_later(installed: str | None, has: bool) -> None:
    assert RHYTHMS_SINCE == (2, 0, 9)
    assert has_rhythms(installed) is has


# --------------------------------------------------------------------------- #
# One push, each phone on the channel it has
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


PHONES = {
    "rhythm": "2.0.9 (103) play",
    "rhythm2": "2.1.0",
    "voice": "2.0.8 (102) play",
    "voice2": "2.0.6 (100) play",
    "old": "2.0.5 (99) play",
    "older": "1.12.40",
    "unknown": None,
}


@pytest.mark.parametrize("sound", sorted(STAFF_VOICE_SOUNDS))
async def test_each_phone_is_told_on_a_channel_it_has(
    messages: list[Any], sound: SoundCategory
) -> None:
    result = await PushService().send_to_tokens(
        tokens=list(PHONES),
        title="FC-6: water needed",
        body="Near F. Victor Street",
        data={"type": sound.rpartition("_")[0]},
        sound=sound,
        versions=PHONES,
    )
    assert result.success_count == len(PHONES)
    heard = {
        token: (m.android.notification.channel_id, m.data.get("sound_category"))
        for m in messages
        for token in m.tokens
    }
    # A phone without the recording vibrates (v1.12.65).
    assert heard == {
        "rhythm": (f"{sound}_v2", sound),
        "rhythm2": (f"{sound}_v2", sound),
        "voice": (f"{sound}_v1", sound),
        "voice2": (f"{sound}_v1", sound),
        "old": ("silent_ping", None),
        "older": ("silent_ping", None),
        "unknown": ("silent_ping", None),
    }


async def test_a_new_fire_is_one_push_to_all_phones_with_the_same_channels(
    messages: list[Any],
) -> None:
    """The rhythms split no other push in two."""
    await PushService().send_to_tokens(
        tokens=list(PHONES),
        title="New fire",
        body="Near Boni Avenue",
        data={"type": "incident_new"},
        sound="fire",
        versions=PHONES,
    )
    assert [(m.android.notification.channel_id, len(m.tokens)) for m in messages] == [
        ("alert_fire_v2", 5),
        ("alert_fire", 2),
    ]
