"""What the server tidies up by itself (v1.12.74).

- Every five minutes, every citizen's phone is put into its topic at Google's
  (app/services/citizen_phones.py).
- Once a day, and a while after each start, old entries are deleted
  (app/services/clean_up.py), and photos of IDs that no review waits for
  (app/services/id_review.py, v1.12.75).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.logging import get_logger
from app.db.session import database
from app.integrations.fcm import PushService
from app.integrations.supabase_storage import SupabaseStorageClient
from app.services.citizen_phones import settle
from app.services.clean_up import delete_old
from app.services.id_review import tidy_up

log = get_logger(__name__)

_scheduler: AsyncIOScheduler | None = None


async def phones_tick() -> None:
    """One run: every citizen's phone in its topic."""
    if not database.is_connected:
        return
    try:
        await settle(database, PushService())
    except Exception:
        log.error("phones_not_settled", exc_info=True)


async def clean_up_tick() -> None:
    """One run: what is old goes."""
    if not database.is_connected:
        return
    await delete_old(database)
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
            done = await tidy_up(database, SupabaseStorageClient(client))
        if any(done.values()):
            log.info("national_ids_tidied", **done)
    except Exception:
        log.error("national_ids_not_tidied", exc_info=True)


def start_housekeeping_scheduler() -> None:
    """Start the scheduler (idempotent)."""
    global _scheduler
    if _scheduler is not None:
        return
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        phones_tick,
        trigger="interval",
        minutes=5,
        id="citizen_phones",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        clean_up_tick,
        trigger="interval",
        days=1,
        next_run_time=datetime.now(UTC) + timedelta(minutes=15),
        id="clean_up",
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    log.info("housekeeping_scheduler_started")


def shutdown_housekeeping_scheduler() -> None:
    """Stop the scheduler (idempotent)."""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        log.info("housekeeping_scheduler_stopped")
