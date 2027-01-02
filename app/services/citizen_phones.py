"""Every citizen's phone, told at once (v1.12.74).

Each phone was sent a message of its own. With 100,000 citizens that is more than
an hour of the server's work for one fire, and new reports waited meanwhile. Up to
``_ONE_BY_ONE`` phones it is still the way: quicker, as Google says itself, and
Google answers which phones are gone. Above that the server sends one message to
each of Google's topics, lists of phones that Google keeps, and only the phones in
none of them are told one by one.

What the phones of a topic have in common is what an alert depends on: the world
(real or testing), the language, and whether the app has the recording of a far
fire, "citizens.tl.voice". :func:`settle` keeps the topics right, every five
minutes (app/workers/housekeeping.py). ``device_tokens.topic`` says where a phone
is, and is written after Google has done it: a phone told twice is better than one
not told at all.

A testing fire goes by topic however few the testing phones are, so this way has
been tried many times before a whole city needs it.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from typing import Any
from uuid import UUID

from app.core.logging import get_logger
from app.db.session import Database
from app.integrations.fcm import (
    FAR_VOICE_SINCE,
    PushService,
    SoundCategory,
    token_versions,
)
from app.services.citizen_copy import Language, language_of
from app.services.push_tokens import retire_tokens

log = get_logger(__name__)

_ONE_BY_ONE = 1000
_PAGE = 500
# Google moves no more phones than this in one request.
_MOVED_AT_ONCE = 1000
# When this many phones in a row cannot be told, Google is not to be reached.
_ENOUGH = 30
# Whoever some news is not for is out of the topic for so long: Google takes a
# moment to pass the news on.
_STAY_OUT_S = 120

_LANGUAGES: tuple[Language, ...] = ("en", "tl")
_FIRST = UUID(int=0)

# settle() does nothing before this moment (time.monotonic()).
_settle_from = float("-inf")

# The phones of every citizen of the world $1 but the people $2.
_PHONES = """
  from public.device_tokens d
  join public.users u on u.id = d.user_id
 where d.is_active
   and u.role::text = 'general_user'
   and u.deletion_requested_at is null
   and u.is_practice = $1
   and u.id <> all($2::uuid[])
"""


def _topic(practice: bool, language: Language, voice: bool) -> str:
    return f"{'testing' if practice else 'citizens'}.{language}.{'voice' if voice else 'quiet'}"


# As _topic, for the phone ``d`` of the person ``u``; null: it belongs in none. An
# app says which version it is itself, so a number may be of any size.
_BELONGS_IN = f"""
case when d.is_active and u.role::text = 'general_user' and u.deletion_requested_at is null then
  case when u.is_practice then 'testing' else 'citizens' end
  || case when u.language = 'tl' then '.tl' else '.en' end
  || case when case when split_part(d.app_version, ' ', 1)
                         ~ '^[0-9]{{1,4}}[.][0-9]{{1,4}}[.][0-9]{{1,4}}$'
                    then string_to_array(split_part(d.app_version, ' ', 1), '.')::int[]
                         >= '{{{",".join(map(str, FAR_VOICE_SINCE))}}}'::int[]
               end
          then '.voice' else '.quiet' end
end"""

_UNSETTLED = f"""
select id, fcm_token, topic, wanted
  from (select d.id, d.fcm_token, d.topic, {_BELONGS_IN} as wanted
          from public.device_tokens d
          join public.users u on u.id = d.user_id
         where d.id > $1) phones
 where topic is distinct from wanted
 order by id
 limit {_MOVED_AT_ONCE}
"""

# Where these phones are now. One that was signed out meanwhile has no row any
# more, and has to leave the topic it was just put into.
_WRITE_DOWN = """
with moved as (
  select * from unnest($1::text[], $2::text[]) as m(token, topic)
), kept as (
  update public.device_tokens d set topic = moved.topic
    from moved where d.fcm_token = moved.token
  returning d.fcm_token
)
insert into public.topic_leavers (fcm_token, topic)
select token, topic from moved
 where topic is not null and token not in (select fcm_token from kept)
on conflict (fcm_token) do nothing
"""


async def tell(
    db: Database,
    push: PushService,
    *,
    practice: bool,
    copy: Callable[[Language], tuple[str, str]],
    data: dict[str, str],
    tag: str,
    voice: Callable[[Language], SoundCategory] | None = None,
    but: Collection[UUID] = (),
) -> int:
    """Tell every citizen of one world but the people ``but``; the number of phones.

    ``voice`` is the recording it plays, which apps before FAR_VOICE_SINCE do not
    have; they vibrate, as every phone does without one.
    """
    phones = int(
        await db.fetchval(f"select count(*) {_PHONES}", practice, list(but)) or 0
    )
    if not phones or not push.is_available:
        return phones
    told: list[str] = []
    if practice or phones > _ONE_BY_ONE:
        await _step_out(db, push, but)
        for language in _LANGUAGES:
            title, body = copy(language)
            for has_it in (True, False):
                topic = _topic(practice, language, has_it)
                if await push.send_to_topic(
                    topic=topic,
                    title=title,
                    body=body,
                    data=data,
                    sound=voice(language) if voice is not None and has_it else None,
                    tag=tag,
                ):
                    told.append(topic)
    await _one_by_one(db, push, practice, copy, data, tag, voice, but, told)
    return phones


async def _one_by_one(
    db: Database,
    push: PushService,
    practice: bool,
    copy: Callable[[Language], tuple[str, str]],
    data: dict[str, str],
    tag: str,
    voice: Callable[[Language], SoundCategory] | None,
    but: Collection[UUID],
    told: Sequence[str],
) -> None:
    """The phones in none of the topics ``told``."""
    last = _FIRST
    while rows := await db.fetch(
        f"""
        select d.id, d.fcm_token, d.app_version, u.language {_PHONES}
           and coalesce(d.topic, '') <> all($3::text[])
           and d.id > $4
         order by d.id
         limit {_PAGE}
        """,
        practice,
        list(but),
        list(told),
        last,
    ):
        last = rows[-1]["id"]
        for language in _LANGUAGES:
            phones = [row for row in rows if language_of(row["language"]) == language]
            if not phones:
                continue
            title, body = copy(language)
            result = await push.send_to_tokens(
                tokens=[row["fcm_token"] for row in phones],
                title=title,
                body=body,
                data=data,
                sound=voice(language) if voice is not None else None,
                silent=voice is None,
                tag=tag,
                versions=token_versions(phones),
            )
            await retire_tokens(db, result.invalid_tokens)
            if result.undelivered and len(phones) >= _ENOUGH:
                log.error("citizens_not_told", type=data.get("type"), from_phone=str(last))
                return


async def _step_out(db: Database, push: PushService, people: Collection[UUID]) -> None:
    """Take these people's phones out of their topics: what is said next is not for
    them. Written down first, so :func:`settle` puts them back whatever happens."""
    global _settle_from
    _settle_from = time.monotonic() + _STAY_OUT_S
    if not people:
        return
    rows = await db.fetch(
        """
        with theirs as (
          select id, topic from public.device_tokens
           where user_id = any($1::uuid[]) and topic is not null
             for update
        )
        update public.device_tokens d set topic = null
          from theirs where d.id = theirs.id
        returning d.fcm_token, theirs.topic
        """,
        list(people),
    )
    for topic, tokens in _grouped(rows, "topic"):
        await push.leave_topic(topic, tokens)


async def settle(db: Database, push: PushService) -> int:
    """Put every citizen's phone into its topic, and take the others out of theirs;
    how many were moved. What Google does not do now, it is asked again next time."""
    if not push.is_available or time.monotonic() < _settle_from:
        return 0
    moved = 0
    # First those that left: the same phone may be back with another account.
    leavers = await db.fetch(
        f"select fcm_token, topic from public.topic_leavers limit {_MOVED_AT_ONCE}"
    )
    for topic, tokens in _grouped(leavers, "topic"):
        if await push.leave_topic(topic, tokens) is None:
            return moved
        await db.execute(
            "delete from public.topic_leavers where fcm_token = any($1::text[]) and topic = $2",
            tokens,
            topic,
        )
        moved += len(tokens)
    last = _FIRST
    while rows := await db.fetch(_UNSETTLED, last):
        last = rows[-1]["id"]
        now, gone, reached = await _move(push, rows)
        await db.execute(_WRITE_DOWN, list(now), list(now.values()))
        await retire_tokens(db, gone)
        moved += len(now)
        if not reached:
            break
    if moved:
        log.info("phones_in_their_topics", moved=moved)
    return moved


async def _move(
    push: PushService, rows: Sequence[Mapping[str, Any]]
) -> tuple[dict[str, str | None], list[str], bool]:
    """Where each of these phones is now, those that are gone, and whether Google
    answered. Into the new topic first, then out of the old one; a phone in both is
    still written down as in the old one, and moved again next time."""
    now: dict[str, str | None] = {}
    gone: list[str] = []
    reached = True
    for topic, tokens in _grouped(rows, "wanted"):
        change = await push.join_topic(topic, tokens)
        if change is None:
            reached = False
            break
        now.update(dict.fromkeys(change.done, topic))
        gone += change.gone
    leaving = [r for r in rows if r["wanted"] is None or r["fcm_token"] in now]
    for topic, tokens in _grouped(leaving, "topic"):
        reached = reached and await push.leave_topic(topic, tokens) is not None
        for token in tokens:
            if reached:
                now.setdefault(token, None)
            else:
                now.pop(token, None)
    return now, gone, reached


def _grouped(rows: Iterable[Mapping[str, Any]], by: str) -> Iterator[tuple[str, list[str]]]:
    """The phones of each topic, no more at once than Google moves."""
    groups: dict[str, list[str]] = {}
    for row in rows:
        if row[by] is not None:
            groups.setdefault(row[by], []).append(row["fcm_token"])
    for topic, tokens in groups.items():
        for start in range(0, len(tokens), _MOVED_AT_ONCE):
            yield topic, tokens[start : start + _MOVED_AT_ONCE]
