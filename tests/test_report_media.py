"""A report's photo and video follow beside the alarm (v1.12.74, hermetic)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest

from app.services import report_intake
from app.services.report_intake import Media, store_media


class _Db:
    def __init__(self) -> None:
        self.written: list[str] = []

    async def execute(self, query: str, *args: Any) -> str:
        self.written.append(query)
        return "UPDATE 1"


class _Storage:
    def __init__(self, refuses: int) -> None:
        self.refuses = refuses
        self.stored: list[str] = []

    async def upload(self, *, path: str, **_: Any) -> None:
        if self.refuses:
            self.refuses -= 1
            raise RuntimeError("Payment required")
        self.stored.append(path)


def _file(column: str = "photo_url", size: int = 10) -> Media:
    return Media(column, "incident-photos", f"{column}.jpg", b"x" * size, "image/jpeg")


async def _store(storage: _Storage, *files: Media) -> tuple[_Db, list[float]]:
    db, slept = _Db(), []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    await store_media(db, storage, uuid4(), list(files), sleep=sleep)  # type: ignore[arg-type]
    return db, slept


async def test_a_file_that_is_refused_is_sent_again() -> None:
    storage = _Storage(refuses=2)
    db, slept = await _store(storage, _file())
    assert storage.stored == ["photo_url.jpg"] and slept == [5.0, 25.0]
    assert db.written == [] and report_intake._waiting == 0


@pytest.mark.parametrize(
    ("column", "empty"),
    [
        ("photo_url", "photo_url = '', photo_size_bytes = null"),
        ("video_url", "video_url = null, video_size_bytes = null"),
    ],
)
async def test_one_that_cannot_be_stored_is_no_longer_named(column: str, empty: str) -> None:
    db, _ = await _store(_Storage(refuses=99), _file(column))
    assert len(db.written) == 1 and empty in db.written[0]
    assert report_intake._waiting == 0


async def test_a_photo_that_is_lost_does_not_keep_the_video_back() -> None:
    storage = _Storage(refuses=3)
    await _store(storage, _file(), _file("video_url"))
    assert storage.stored == ["video_url.jpg"]


async def test_waiting_files_never_fill_the_servers_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(report_intake, "_waiting", report_intake._MOST_WAITING - 5)
    db, slept = await _store(_Storage(refuses=1), _file())
    assert slept == [] and len(db.written) == 1, "given up at once"
    assert report_intake._waiting == report_intake._MOST_WAITING - 5
