"""Every two minutes: the CIARs that are still owed (v1.12.57).

An incident closes when its CIAR is attached, so one whose write failed, or was
cut off by a restart, must be picked up again without anyone asking: the design
gives nobody a button for it (Figma ADM-63b, COO-14b). Each is tried once in ten
minutes (app/services/ai_summary.py, SUMMARY_RETRY_AFTER). A report that has not
come a week after the fire was out is no longer waited for (v1.12.74).
"""

from __future__ import annotations

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import database
from app.services.ai_summary import claim_summary
from app.services.ciar import (
    awaiting_ciar,
    close_without_ciar,
    let_go_overdue,
    summarize_in_background,
)

log = get_logger(__name__)

_scheduler: AsyncIOScheduler | None = None

# How many are looked at, and how many are written, each time.
_LOOK_AT = 50
_PER_TICK = 3


async def ciar_tick() -> None:
    """One run: write what is owed, or close it where the server writes none."""
    if not database.is_connected:
        return
    await let_go_overdue(database)
    try:
        owed = await awaiting_ciar(database, limit=_LOOK_AT)
        if not get_settings().deepseek_configured:
            for area_id in owed:
                if await close_without_ciar(database, area_id):
                    log.warning("incident_closed_without_ciar", incident_id=str(area_id))
            return
    except Exception:
        log.error("ciar_tick_failed", exc_info=True)
        return
    written = 0
    for area_id in owed:
        if written == _PER_TICK:
            break
        if claim_summary(area_id):
            await summarize_in_background(area_id)
            written += 1


def start_ciar_scheduler() -> None:
    """Start the scheduler (idempotent)."""
    global _scheduler
    if _scheduler is not None:
        return
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        ciar_tick,
        trigger="interval",
        minutes=2,
        id="ciar",
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    log.info("ciar_scheduler_started")


def shutdown_ciar_scheduler() -> None:
    """Stop the scheduler (idempotent)."""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
