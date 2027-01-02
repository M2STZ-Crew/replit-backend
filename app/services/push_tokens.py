"""The phones that alerts are sent to (public.device_tokens)."""

from __future__ import annotations

from collections.abc import Sequence

from app.core.logging import get_logger
from app.db.session import Database

log = get_logger(__name__)

# Whether a new incident would ring for the person in ``u`` (public.users), as an
# Admin's lists say (v1.12.74): on a signed-in phone ('rings'), on none of theirs
# because its alerts are off ('quiet'), or they have none ('none'). Every one of the
# first 19 coordinators and responders had none, and nobody knew.
PHONE = """(
    select case when count(*) = 0 then 'none'
                when bool_or(dt.alerts_on is not false) then 'rings'
                else 'quiet' end
      from public.device_tokens dt
     where dt.user_id = u.id and dt.is_active
) as phone"""


async def retire_tokens(db: Database, tokens: Sequence[str]) -> None:
    """Switch off the tokens Google no longer knows (``PushResult.invalid_tokens``):
    the app was removed there, or has a new one. They are in no topic either.
    Best-effort: an alert has more phones to reach, and the next one finds the same
    tokens again."""
    if not tokens:
        return
    try:
        await db.execute(
            "update public.device_tokens set is_active = false, topic = null "
            "where fcm_token = any($1::text[])",
            list(tokens),
        )
    except Exception:
        log.warning("tokens_not_retired", tokens=len(tokens), exc_info=True)
