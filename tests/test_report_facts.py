"""What staff read about a report before they rely on it (v1.12.74)."""

from __future__ import annotations

from datetime import date

import pytest

from app.services.ciar_parts import _told
from app.services.report_facts import waited


@pytest.mark.parametrize(
    ("raw", "seconds"),
    [
        (None, None),
        ("", None),
        ("12", None),  # a slow send is no report that waited
        ("119.9", None),
        ("120", 120.0),
        ("4500.5", 4500.5),
        ("-300", None),  # the phone's clock went back
        ("1e99", 30 * 86_400.0),
        ("inf", 30 * 86_400.0),
        ("nan", None),
        ("an hour", None),
    ],
)
def test_how_long_a_report_waited(raw: str | None, seconds: float | None) -> None:
    assert waited(raw) == seconds


def test_the_case_file_says_it() -> None:
    day = date(2027, 1, 2)
    sent = {"photo": True, "video": False, "written_at": None, "by_hand": False}
    assert _told(sent, day) == "photo"
    # In Philippine time, with its day when that was another one.
    assert _told({**sent, "written_at": "2027-01-02T06:05:10+00:00"}, day) == (
        "photo, written 2:05 PM"
    )
    assert _told({**sent, "written_at": "2027-01-01T06:05:10+00:00", "by_hand": True}, day) == (
        "photo, written Jan 1, 2:05 PM, place set on the map"
    )
    assert _told({**sent, "mocked": True}, day) == "photo, place from a fake-GPS app"
    # One filed before, which has neither.
    assert _told({"photo": False}, day) is None
