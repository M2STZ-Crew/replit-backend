"""National ID photos are held for one review and no longer.

Each submission has a folder of its own (v1.12.75): under one name, new photos took the
place of those a reviewer was looking at (app/services/id_review.py).
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID, uuid4

from app.core.exceptions import ExternalServiceError
from app.core.logging import get_logger
from app.db.session import Database
from app.integrations.fcm import PushService, SoundCategory, token_versions
from app.integrations.supabase_storage import SupabaseStorageClient
from app.services.citizen_copy import NATIONAL_ID_APPROVED, NATIONAL_ID_RETRY, languages_of
from app.services.notification_inbox import record_inbox
from app.services.push_tokens import retire_tokens

log = get_logger(__name__)

BUCKET = "national-ids"


def photo_paths(user_id: UUID) -> dict[str, str]:
    """Where one submission's photos go, under the metadata key that records each."""
    folder = f"{user_id}/{uuid4().hex}"
    return {
        "id_path": f"{folder}/national_id",
        "selfie_path": f"{folder}/selfie",
        "qr_path": f"{folder}/national_id_qr",
    }


async def photos_of(db: Database, user_id: UUID) -> list[str]:
    """Every photo of one person that is there."""
    rows = await db.fetch(
        "select name from storage.objects where bucket_id = $1 and starts_with(name, $2)",
        BUCKET,
        f"{user_id}/",
    )
    return [row["name"] for row in rows]


async def remove_photos(storage: SupabaseStorageClient, paths: Iterable[str | None]) -> None:
    """Delete the photos at ``paths``. One that is already gone is not an error, and one
    that stays does not keep the others: it is raised after them."""
    failed: ExternalServiceError | None = None
    for path in paths:
        if path:
            try:
                await storage.remove(bucket=BUCKET, path=path)
            except ExternalServiceError as problem:
                failed = problem
    if failed is not None:
        raise failed


async def notify_review_decided(
    db: Database,
    user_id: UUID,
    *,
    approved: bool,
    notes: str | None = None,
    title: str | None = None,
    silent: bool = False,
) -> int:
    """Tell the resident how their review went (inbox + push).

    Their photos are gone by now, so someone asked to try again has to hear it
    and has to read why. ``silent``: nobody reviewed it, so neither recording is
    true. Best-effort; returns the devices sent to.
    """
    language = (await languages_of(db, [user_id])).get(user_id, "en")
    if approved:
        heading, body = NATIONAL_ID_APPROVED[language]
    else:
        heading, fallback = NATIONAL_ID_RETRY[language]
        # The reviewer's own words, as they wrote them, when there are any.
        body = notes or fallback
    title = title or heading
    # Its own recording, verified or not (v1.12.33: "custom national id
    # verified sound (id verified and rejected)"; it had the phone's tone).
    # The inbox row names it too, for the iPhone, which hears its inbox.
    sound: SoundCategory | None = "id_verified" if approved else "id_rejected"
    data = {"type": "national_id_reviewed"}
    if silent:
        sound = None
    else:
        data["sound_category"] = str(sound)
    await record_inbox(db, [user_id], "national_id_reviewed", title, body, data)
    token_rows = await db.fetch(
        "select fcm_token, app_version from public.device_tokens "
        "where user_id = $1 and is_active",
        user_id,
    )
    tokens = [t["fcm_token"] for t in token_rows]
    if not tokens:
        return 0
    result = await PushService().send_to_tokens(
        tokens=tokens,
        title=title,
        body=body,
        data={"type": "national_id_reviewed"},
        sound=sound,
        silent=silent,
        tag="national-id-review",
        versions=token_versions(token_rows),
    )
    await retire_tokens(db, result.invalid_tokens)
    log.info("national_id_review_notified", user_id=str(user_id), devices=len(tokens))
    return len(tokens)
