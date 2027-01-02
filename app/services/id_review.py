"""The review of a citizen's National ID (v1.12.75).

Whoever approves an ID approves the photos, the name and the birth date they had in
front of them. New photos took the place of the old ones while a reviewer looked, and
the approval was for photos nobody had seen; a name could be changed after it. So each
submission's photos lie in a folder of their own, a decision names what was looked at,
and nothing is decided once that is no longer what is there.

The photos are deleted right after the decision. What that leaves behind, and what
nobody looked at within KEPT_DAYS, goes once a day.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from asyncpg import Record

from app.core.exceptions import ConflictError, ExternalServiceError, NotFoundError
from app.core.logging import get_logger
from app.db.session import Database
from app.integrations.supabase_storage import SupabaseStorageClient
from app.services.citizen_copy import NATIONAL_ID_UNSEEN, language_of
from app.services.national_id import BUCKET, notify_review_decided, remove_photos
from app.services.practice import recipients_sql

log = get_logger(__name__)

KEPT_DAYS = 30
_PHOTOS = ("id_path", "selfie_path", "qr_path")

# What a reviewer has in front of them. Other photos, another name or another birth
# date make it another.
_SEEN = (
    "md5(concat_ws('|', extract(epoch from uv.submitted_at), "
    "coalesce(u.full_name, ''), coalesce(u.date_of_birth::text, '')))"
)


def _waiting(practice: bool) -> str:
    """Who waits: real people for a real reviewer, and nobody whose account is
    frozen for deletion (v1.12.35)."""
    return f"""
        public.user_verifications uv
        join public.users u on u.id = uv.user_id
        where uv.status = 'manual_review' and {recipients_sql(practice)}
          and (to_jsonb(u) ->> 'deletion_requested_at') is null
    """


async def waiting(
    db: Database, *, practice: bool, limit: int, offset: int
) -> tuple[int, list[Record]]:
    """How many wait, and so many of them, the longest waiting first."""
    who = _waiting(practice)
    total = await db.fetchval(f"select count(*) from {who}")
    rows = await db.fetch(
        f"""
        select uv.id, uv.user_id, u.full_name, uv.type::text as type, uv.submitted_at
          from {who}
         order by uv.submitted_at, uv.id limit $1 offset $2
        """,
        limit,
        offset,
    )
    return int(total or 0), rows


async def one(db: Database, verification_id: UUID, *, practice: bool) -> Record:
    """Everything a reviewer needs about one person, and what their decision names."""
    row = await db.fetchrow(
        f"""
        select uv.id, uv.user_id, u.email, u.full_name, u.date_of_birth,
               uv.type::text as type, uv.status::text as status, uv.provider,
               uv.submitted_at, {_SEEN} as seen,
               uv.metadata->>'id_path' as id_path,
               uv.metadata->>'selfie_path' as selfie_path,
               uv.metadata->>'qr_path' as qr_path
          from {_waiting(practice)} and uv.id = $1
        """,
        verification_id,
    )
    if row is None:
        raise NotFoundError("This ID is no longer waiting for a review.")
    return row


async def decide(
    db: Database,
    storage: SupabaseStorageClient,
    verification_id: UUID,
    *,
    practice: bool,
    seen: str | None,
    reviewer: UUID,
    percent: int,
    notes: str | None,
    philsys_result: str | None,
) -> Record:
    """Approve (``percent`` above 0) or refuse what the reviewer saw; the person's
    id, percent and badge afterwards."""
    async with db.acquire() as conn, conn.transaction():
        # Nobody sends other photos or changes their name while this is decided:
        # both take the same lock first.
        user_id = await conn.fetchval(
            f"select u.id from {_waiting(practice)} and uv.id = $1 for update of u",
            verification_id,
        )
        now = await one(conn, verification_id, practice=practice)
        if now["seen"] != seen:
            raise ConflictError(
                "New photos came in, or the name or birth date changed. Look again.",
                error_code="look_again",
            )
        await conn.execute(
            """
            update public.user_verifications
               set status = case when $2::int > 0 then 'verified' else 'rejected' end
                            ::public.verification_status,
                   percent_awarded = $2,
                   verified_at = case when $2::int > 0 then now() end,
                   reviewed_by = $3, reviewed_at = now(), review_notes = $4,
                   metadata = (metadata - $6::text[])
                              || jsonb_strip_nulls(jsonb_build_object('philsys_result', $5::text))
             where id = $1
            """,
            verification_id,
            percent,
            reviewer,
            notes,
            philsys_result,
            list(_PHOTOS),
        )
        person = await conn.fetchrow(
            "select id, verified_percent, badge::text as badge from public.users where id = $1",
            user_id,
        )
    try:
        await remove_photos(storage, [now[path] for path in _PHOTOS])
    except ExternalServiceError:
        # tidy_up tries again.
        log.warning("id_photos_left_behind", verification_id=str(verification_id))
    return person


async def tidy_up(db: Database, storage: SupabaseStorageClient) -> dict[str, int]:
    """Once a day (app/workers/housekeeping.py): whoever nobody looked at is asked to
    send them again, and photos that no waiting review names are deleted."""
    return {"asked_again": await _ask_again(db), "photos": await _delete_left(db, storage)}


async def _ask_again(db: Database) -> int:
    due = await db.fetch(
        """
        select uv.id, uv.user_id, u.language
          from public.user_verifications uv join public.users u on u.id = uv.user_id
         where uv.type = 'national_id' and uv.status = 'manual_review' and not u.is_practice
           and uv.submitted_at < now() - make_interval(days => $1::int)
         order by uv.submitted_at limit 500
        """,
        KEPT_DAYS,
    )
    asked = 0
    for row in due:
        title, body = NATIONAL_ID_UNSEEN[language_of(row["language"])]
        async with db.acquire() as conn, conn.transaction():
            await conn.execute(
                "select 1 from public.users where id = $1 for update", row["user_id"]
            )
            done = await conn.execute(
                """
                update public.user_verifications
                   set status = 'rejected', percent_awarded = 0, reviewed_by = null,
                       reviewed_at = now(), review_notes = $2, metadata = metadata - $3::text[]
                 where id = $1 and status = 'manual_review'
                   and submitted_at < now() - make_interval(days => $4::int)
                """,
                row["id"],
                body,
                list(_PHOTOS),
                KEPT_DAYS,
            )
        if done.endswith(" 0"):
            continue
        asked += 1
        try:
            await notify_review_decided(
                db, row["user_id"], approved=False, title=title, notes=body, silent=True
            )
        except Exception:
            log.error("id_sender_untold", user_id=str(row["user_id"]), exc_info=True)
    return asked


async def _delete_left(db: Database, storage: SupabaseStorageClient) -> int:
    """Left by a storage that did not answer, by a submission that broke off or was
    followed by another, or by an account that is gone."""
    left: list[Any] = await db.fetch(
        """
        with named as (
            select unnest(array[metadata->>'id_path', metadata->>'selfie_path',
                                metadata->>'qr_path']) as name
              from public.user_verifications
             where type = 'national_id' and status = 'manual_review'
        )
        select o.name from storage.objects o
          left join named on named.name = o.name
         where o.bucket_id = $1 and named.name is null
           -- Younger ones may be of a submission on its way.
           and o.created_at < now() - interval '1 hour'
         order by o.created_at limit 1000
        """,
        BUCKET,
    )
    await remove_photos(storage, [row["name"] for row in left])
    return len(left)
