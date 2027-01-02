"""Post-incident AI summary endpoints (Phase 11, Section 3.6).

Since v1.12.57 the summary is Part VI of the CIAR (GET /incidents/{id}/ciar);
these stay for the apps before it. Asking for one writes the CIAR when it is due
and returns it when it is locked. Asking is restricted to sub-admins/admin with
agency visibility; the incident must be resolved.

v1.12.5 adds the coordinators' AI summaries list (``GET /ai-summaries``): every
incident a team has filed a report for, with its newest summary. Summaries are
written automatically when a report is filed; the list writes any that are
missing — incidents from before the AI key was set, or a write that failed — so
nobody has to ask for one.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Query

from app.api.deps import DatabaseDep, DeepSeekClientDep, StaffUser
from app.core.config import get_settings
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.db.session import Database
from app.schemas.ai import AISummaryResponse, SummarizedIncident
from app.schemas.auth import AuthenticatedUser
from app.services.access import ALL_RECORDS, admin_access
from app.services.ai_summary import (
    BACKFILL_PER_LOAD,
    claim_summary,
    list_incident_summaries,
    list_summarized_incidents,
    summary_state,
)
from app.services.ciar import read_ciar, summarize_in_background, write_ciar
from app.services.incident import (
    assert_coordinator,
    assert_responded,
    responded_params,
    visible_agencies,
)
from app.services.pir_queue import pir_progress
from app.services.practice import same_world_sql

log = get_logger(__name__)

router = APIRouter(prefix="/incidents", tags=["ai"])
# Not under /incidents: GET /incidents/{incident_id} would take the word as an id.
summaries_router = APIRouter(prefix="/ai-summaries", tags=["ai"])


async def _assert_visible(db: Database, area_id: UUID, user: AuthenticatedUser) -> None:
    """Raise 403 unless the incident is visible to the caller's agency (admin: always)."""
    agencies = visible_agencies(user)
    if agencies is None:
        return
    if not agencies:
        raise ForbiddenError("This incident is not visible to your agency.")
    visible = await db.fetchval(
        """
        select exists (
            select 1 from public.area_reports ar
            join public.reports r on r.id = ar.report_id
            where ar.area_id = $1
              and r.selected_agencies && $2::public.agency_type[]
        )
        """,
        area_id,
        agencies,
    )
    if not visible:
        raise ForbiddenError("This incident is not visible to your agency.")


@router.post(
    "/{incident_id}/summary",
    response_model=AISummaryResponse,
    summary="Generate a post-incident fire-out summary (DeepSeek)",
)
async def generate_summary(
    incident_id: UUID,
    user: StaffUser,
    db: DatabaseDep,
    client: DeepSeekClientDep,
) -> AISummaryResponse:
    """Generate and store a fire-out report for a resolved incident (coordinator only)."""
    assert_coordinator(user, "generate incident summaries")
    # A fire of the other kind, practice or real (v1.12.54), is not there.
    status_val = await db.fetchval(
        "select status::text from public.areas where id = $1 "
        f"and {same_world_sql(user.is_practice, '')}",
        incident_id,
    )
    if status_val is None:
        raise NotFoundError("Incident not found.")
    await _assert_visible(db, incident_id, user)
    await assert_responded(db, incident_id, user)
    # Fire out passes through 'fire_out' into the Post-Incident Report step and
    # then 'closed' (v11 Section 2.5); each of them is after the fire.
    if status_val not in ("fire_out", "post_incident_report", "closed"):
        raise ConflictError(
            "A fire-out report can only be generated once the fire is out.",
            details={"current_status": status_val},
        )
    # The CIAR waits until every team that went has filed its Post-Incident Report
    # or was let off (12 Nov 2026): written before, it would leave some of them out.
    progress = await pir_progress(db, incident_id)
    if not progress.complete:
        raise ConflictError(
            "The CIAR is written once every team that went to this fire has filed "
            "its Post-Incident Report.",
            error_code="pir_pending",
            details={
                "teams_expected": len(progress.expected),
                "teams_filed": len(progress.filed),
                "waiting_on": list(progress.waiting_names),
            },
        )
    # A locked CIAR is never written again: asking for it returns it.
    if (await read_ciar(db, incident_id))["state"] == "ready":
        return AISummaryResponse.model_validate(
            (await list_incident_summaries(db, incident_id))[0]
        )
    row = await write_ciar(db, client, incident_id)
    log.info("ai_summary_generated", incident_id=str(incident_id), user_id=str(user.id))
    return AISummaryResponse.model_validate(row)


@router.get(
    "/{incident_id}/summaries",
    response_model=list[AISummaryResponse],
    summary="List stored AI summaries for an incident",
)
async def list_summaries(
    incident_id: UUID, user: StaffUser, db: DatabaseDep
) -> list[AISummaryResponse]:
    """List prior fire-out summaries for an incident (visibility-checked)."""
    exists = await db.fetchval(
        "select 1 from public.areas where id = $1 "
        f"and {same_world_sql(user.is_practice, '')}",
        incident_id,
    )
    if exists is None:
        raise NotFoundError("Incident not found.")
    await _assert_visible(db, incident_id, user)
    await assert_responded(db, incident_id, user)
    rows = await list_incident_summaries(db, incident_id)
    return [AISummaryResponse.model_validate(r) for r in rows]


@summaries_router.get(
    "",
    response_model=list[SummarizedIncident],
    summary="The AI summaries list: every incident a team has filed a report for",
)
async def list_summarized(
    user: StaffUser,
    db: DatabaseDep,
    background: BackgroundTasks,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SummarizedIncident]:
    """Coordinators' list, newest first, each with its newest summary.

    An incident whose summary is missing, or older than its newest report, is
    returned as "writing" and its summary is started after the response — at
    most BACKFILL_PER_LOAD per load, and once per incident in ten minutes.
    """
    access = admin_access(user)
    if access is None:
        assert_coordinator(user, "read the AI summaries")
    rows = await list_summarized_incidents(
        db,
        visible_agencies(user),
        limit=limit,
        practice=user.is_practice,
        responder=None if access is not None else responded_params(user),
        # An organisation's Admin: the incidents its organisation took part in.
        organization=(
            access.organization_id
            if access is not None and not access.can(ALL_RECORDS)
            else None
        ),
    )
    configured = get_settings().deepseek_configured
    started: list[str] = []
    items: list[SummarizedIncident] = []
    for row in rows:
        state = summary_state(row, configured=configured)
        if (
            state == "writing"
            and len(started) < BACKFILL_PER_LOAD
            and claim_summary(row["area_id"])
        ):
            background.add_task(summarize_in_background, row["area_id"])
            started.append(str(row["area_id"]))
        items.append(
            SummarizedIncident.model_validate(
                {**row, "teams": list(row["teams"] or []), "state": state}
            )
        )
    if started:
        log.info("ai_summary_backfill", incidents=started, user_id=str(user.id))
    return items
