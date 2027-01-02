"""News for every citizen (v1.12.74): that a fire is verified, and that its alarm
was raised.

18 Nov 2026: "even outside of 100m everyone get notified". Each citizen had an entry
of their own in their list of alerts: with 100,000 of them 62 MB for one fire, and
after seven the database was full. It is one entry now (public.citizen_news), which
every citizen's list shows in the language they read the app in, and their phones
are told at once (app/services/citizen_phones.py).

Whoever it is not for does not see it: a fire's own reporters, and those who were
asked about it, hear of it in other words.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection
from dataclasses import dataclass
from uuid import UUID

from app.core.logging import get_logger
from app.db.session import Database
from app.integrations.fcm import PushService, SoundCategory
from app.services import citizen_phones
from app.services.citizen_copy import Language

log = get_logger(__name__)

FIRE_VERIFIED = "fire_verified"


@dataclass(frozen=True)
class News:
    """``copy`` is its title and text in a language, ``voice`` the recording it
    plays; without one it only vibrates. ``tag``: later news with the same one takes
    its place on the phone."""

    type: str
    area_id: UUID
    copy: Callable[[Language], tuple[str, str]]
    data: dict[str, str]
    tag: str
    voice: Callable[[Language], SoundCategory] | None = None


async def tell_everyone(
    db: Database, news: News, *, but: Collection[UUID] = (), push: PushService | None = None
) -> int:
    """Tell every citizen of the fire's world but the people ``but``; the number of
    phones, 0 when they were told of it before."""
    practice = bool(
        await db.fetchval("select is_practice from public.areas where id = $1", news.area_id)
    )
    if not await _write_down(db, news, practice, but):
        return 0
    phones = await citizen_phones.tell(
        db,
        push or PushService(),
        practice=practice,
        copy=news.copy,
        data=news.data,
        tag=news.tag,
        voice=news.voice,
        but=but,
    )
    log.info("citizens_told", type=news.type, area_id=str(news.area_id), phones=phones)
    return phones


async def everyone_was_told(db: Database, area_id: UUID) -> bool:
    """Whether every citizen heard of this fire, and so hears how it goes on."""
    return bool(
        await db.fetchval(
            "select exists (select 1 from public.citizen_news where area_id = $1 and type = $2)",
            area_id,
            FIRE_VERIFIED,
        )
    )


async def _write_down(
    db: Database, news: News, practice: bool, but: Collection[UUID]
) -> bool:
    """The entry in everyone's list; False if it is there. One that could not be
    written keeps nobody from being told."""
    (title_en, body_en), (title_tl, body_tl) = news.copy("en"), news.copy("tl")
    try:
        async with db.acquire() as conn, conn.transaction():
            news_id = await conn.fetchval(
                """
                insert into public.citizen_news
                    (area_id, is_practice, type, title_en, body_en, title_tl, body_tl, data)
                values ($1, $2, $3, $4, $5, $6, $7, $8::jsonb)
                on conflict do nothing
                returning id
                """,
                news.area_id,
                practice,
                news.type,
                title_en,
                body_en,
                title_tl,
                body_tl,
                json.dumps(news.data),
            )
            if news_id is None:
                return False
            if but:
                await conn.execute(
                    "insert into public.citizen_news_marks (news_id, user_id, mark) "
                    "select $1, u.id, 'not_theirs' from public.users u "
                    "where u.id = any($2::uuid[])",
                    news_id,
                    list(but),
                )
    except Exception:
        log.error("citizen_news_not_written", type=news.type, exc_info=True)
    return True
