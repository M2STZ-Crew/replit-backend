"""Hourly job: delete for good the accounts frozen 30 days ago (v1.12.35).

See app/services/account_deletion.py. The server stays awake (Supabase pings
/health every 5 minutes since 16 Nov 2026), so an account goes within the hour
its 30 days end.
"""

from __future__ import annotations

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.logging import get_logger
from app.db.session import database
from app.integrations.supabase_auth import SupabaseAuthClient
from app.integrations.supabase_storage import SupabaseStorageClient
from app.services import report_strikes
from app.services.account_deletion import purge_due, purge_unconfirmed

log = get_logger(__name__)

_scheduler: AsyncIOScheduler | None = None


async def account_deletion_tick() -> None:
    """One run: delete the accounts whose 30 days are over, and the new ones
    whose email was never confirmed."""
    if not database.is_connected:
        return
    deleted = 0
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
            auth, storage = SupabaseAuthClient(client), SupabaseStorageClient(client)
            deleted += await purge_due(database, auth, storage)
            # Residents who never confirmed their email (v1.12.38).
            deleted += await purge_unconfirmed(database, auth, storage)
    except Exception:
        log.error("account_deletion_tick_failed", exc_info=True)
    if deleted:
        log.info("account_deletion_purged", count=deleted)
    # Prank-report strikes past their 12 months, and overturned ones after 30
    # days (v1.12.41): kept no longer than they are needed, whatever became of
    # the accounts above.
    try:
        expired = await report_strikes.purge(database)
    except Exception:
        log.error("report_strike_purge_failed", exc_info=True)
        return
    if expired:
        log.info("report_strikes_purged", count=expired)


def start_account_deletion_scheduler() -> None:
    """Start the hourly scheduler (idempotent)."""
    global _scheduler
    if _scheduler is not None:
        return
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        account_deletion_tick,
        trigger="interval",
        hours=1,
        id="account_deletion",
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    log.info("account_deletion_scheduler_started")


def shutdown_account_deletion_scheduler() -> None:
    """Stop the scheduler (idempotent)."""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        log.info("account_deletion_scheduler_stopped")
