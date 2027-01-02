"""Backend v1.12.28 (12 Nov 2026): the download page and the console's domain.

- The console's own addresses — its Vercel project and the
  reportwhatslit-admin domain it moves to — are always allowed by CORS, so
  the move needs no edit on Render.
- apk-web/ was the download page (reportwhatslit-apk.vercel.app). Since v1.12.75
  (2 Jan 2027, "remove that download page also, because we are in google play now!")
  every link to it opens RepLiT on Google Play, and so does the console's
  /installation.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.core.config import CONSOLE_ORIGINS, Settings

ROOT = Path(__file__).resolve().parents[1]
GOOGLE_PLAY = "https://play.google.com/store/apps/details?id=com.m2stz.replit"


def test_the_console_is_allowed_from_its_old_and_new_addresses() -> None:
    settings = Settings(cors_origins="http://localhost:5173")
    assert settings.cors_origins_list == [
        "http://localhost:5173",
        "https://reportwhatslit.vercel.app",
        "https://reportwhatslit-admin.vercel.app",
        "https://replit-backend-5u9u.vercel.app",
        # The residents' site (v1.12.35): privacy policy and account pages.
        "https://reportwhatslit-app.vercel.app",
    ]
    # Named in the environment too: not listed twice.
    both = Settings(cors_origins=",".join(CONSOLE_ORIGINS))
    assert both.cors_origins_list == [*CONSOLE_ORIGINS, "https://reportwhatslit-app.vercel.app"]


def test_every_link_to_the_old_download_page_opens_google_play() -> None:
    config = json.loads((ROOT / "apk-web" / "vercel.json").read_text(encoding="utf-8"))
    assert config["redirects"] == [
        {"source": "/(.*)", "destination": GOOGLE_PLAY, "permanent": False}
    ]
    # Should that ever fail, the page says where to go, and offers no file.
    page = (ROOT / "apk-web" / "index.html").read_text(encoding="utf-8")
    assert GOOGLE_PLAY in page
    assert "releases" not in page and ".apk" not in page.replace("-apk.vercel.app", "")


def test_the_console_sends_installation_to_google_play() -> None:
    config = json.loads((ROOT / "admin-web" / "vercel.json").read_text(encoding="utf-8"))
    assert {
        "source": "/installation",
        "destination": GOOGLE_PLAY,
        "permanent": False,
    } in config["redirects"]


def test_nothing_leads_to_the_old_download_page() -> None:
    said = [
        *(ROOT / "app").rglob("*.py"),
        *(ROOT / "admin-web" / "src").rglob("*.js*"),
        ROOT / "admin-web" / "vercel.json",
        *(ROOT / "residents-web").glob("*.html"),
    ]
    assert len(said) > 100
    assert [f.name for f in said if "reportwhatslit-apk" in f.read_text("utf-8")] == []
    citizens = (ROOT / "residents-web" / "index.html").read_text(encoding="utf-8")
    assert f'<a href="{GOOGLE_PLAY}">' in citizens
