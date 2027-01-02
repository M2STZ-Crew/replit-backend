"""Phase 6 (incident reporting) unit + guard tests (hermetic)."""

from __future__ import annotations

import struct
import zlib
from collections.abc import Iterator
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api.routes.reports import _parse_agencies
from app.core.exceptions import BadRequestError
from app.main import app
from app.services.exif import extract_gps, validate_image
from app.services.geo import haversine_m


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    """TestClient bound to the app (runs startup/shutdown lifespan)."""
    with TestClient(app) as test_client:
        yield test_client


def _png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (12, 8), "blue").save(buf, format="PNG")
    return buf.getvalue()


def test_haversine_zero_and_known() -> None:
    """Haversine is 0 for the same point and ~111 m per 0.001 deg latitude."""
    assert haversine_m(14.5, 120.9, 14.5, 120.9) == 0.0
    assert 105 < haversine_m(14.5, 120.9, 14.501, 120.9) < 116


def test_validate_image_ok() -> None:
    """A valid PNG returns its dimensions."""
    assert validate_image(_png_bytes()) == (12, 8)


def test_validate_image_rejects_garbage() -> None:
    """Non-image bytes are rejected."""
    with pytest.raises(BadRequestError):
        validate_image(b"this is not an image")


def test_a_picture_that_says_it_is_giant_is_refused() -> None:
    """A few KB can say they are 500 megapixels: a clear 400, not a 500 that the app
    takes for a busy server and sends the same picture again (v1.12.75)."""
    header = struct.pack(">IIBBBBB", 25_000, 20_000, 8, 2, 0, 0, 0)
    chunk = struct.pack(">I", len(header)) + b"IHDR" + header
    chunk += struct.pack(">I", zlib.crc32(b"IHDR" + header))
    with pytest.raises(BadRequestError, match="too large"):
        validate_image(b"\x89PNG\r\n\x1a\n" + chunk + _png_bytes()[33:])


@pytest.mark.parametrize("kind", ["GIF", "TIFF", "WEBP", "BMP"])
def test_a_picture_of_another_kind_is_refused(kind: str) -> None:
    """Whatever it calls itself, only a JPEG or a PNG is opened (v1.12.77)."""
    buf = BytesIO()
    Image.new("RGB", (12, 8), "blue").save(buf, format=kind)
    with pytest.raises(BadRequestError, match="not a valid image"):
        validate_image(buf.getvalue())


def test_a_phones_jpeg_with_more_pictures_in_it_is_one() -> None:
    """Some phones put a preview or a second view behind the photo."""
    buf = BytesIO()
    photo, behind = (Image.new("RGB", (64, 48), c) for c in ("red", "blue"))
    photo.save(buf, format="MPO", save_all=True, append_images=[behind])
    assert buf.getvalue()[:3] == b"\xff\xd8\xff"
    assert validate_image(buf.getvalue()) == (64, 48)


@pytest.mark.parametrize("length", [20, 40, 60])
def test_half_a_picture_is_refused(length: int) -> None:
    with pytest.raises(BadRequestError, match="not a valid image"):
        validate_image(_png_bytes()[:length])


def test_extract_gps_none_without_exif() -> None:
    """An image without EXIF GPS yields None (the NO-EXIF case)."""
    assert extract_gps(_png_bytes()) is None


def test_parse_agencies_valid() -> None:
    """Valid agencies parse to a clean list."""
    assert _parse_agencies("fire_volunteer, bfp") == ["fire_volunteer", "bfp"]


@pytest.mark.parametrize(
    ("raw", "parsed"),
    [
        ("", ["fire_volunteer"]),
        ("medical", ["fire_volunteer", "medical"]),
        ("police, barangay", ["fire_volunteer", "police", "barangay"]),
        ("medical,fire_volunteer", ["fire_volunteer", "medical"]),
        ("fire_volunteer,fire_volunteer", ["fire_volunteer"]),
    ],
)
def test_fire_is_always_asked(raw: str, parsed: list[str]) -> None:
    """Fire is locked in: a report that leaves it out gets it, first, once."""
    assert _parse_agencies(raw) == parsed


def test_parse_agencies_invalid() -> None:
    """An unknown agency is rejected."""
    with pytest.raises(BadRequestError):
        _parse_agencies("fire_volunteer,space_force")


def test_reports_mine_requires_auth(client: TestClient) -> None:
    """GET /reports/mine requires a bearer token."""
    assert client.get("/reports/mine").status_code == 401