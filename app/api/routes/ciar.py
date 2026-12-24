"""An incident's CIAR, and corrections of it (v1.12.57; Figma ADM-62 to 66).

Read by whoever may read its Post-Incident Reports. The server writes it once
every team that joined has filed, and the incident closes with it
(app/services/ciar.py). Nobody edits it: an Admin puts a correction on record
beside it.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Request, status

from app.api.deps import DatabaseDep, StaffUser
from app.core.exceptions import ForbiddenError
from app.core.logging import get_logger
from app.schemas.ciar import CiarCorrection, CiarResponse, CorrectionCreate
from app.services.access import admin_access
from app.services.ai_summary import claim_summary
from app.services.ciar import document, read_ciar, summarize_in_background
from app.services.ciar_parts import correctable
from app.services.corrections import add_correction, list_corrections
from app.services.incident import assert_incident_visible, assert_responded

log = get_logger(__name__)

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get(
    "/{incident_id}/ciar",
    response_model=CiarResponse,
    summary="An incident's CIAR, its corrections, or where it stands",
)
async def get_ciar(
    incident_id: UUID, user: StaffUser, db: DatabaseDep, background: BackgroundTasks
) -> CiarResponse:
    """The six parts once it is locked. Until then ``state`` says what it waits
    for, and opening it starts one that is due and was not tried lately."""
    await assert_incident_visible(db, incident_id, user)
    await assert_responded(db, incident_id, user)
    ciar = await read_ciar(db, incident_id)
    if (
        ciar["state"] in ("writing", "failed")
        and ciar["reason"] != "no_ai_key"
        and claim_summary(incident_id)
    ):
        background.add_task(summarize_in_background, incident_id)
        ciar.update(state="writing", reason=None)
    may_correct = admin_access(user) is not None and ciar["reports_filed"] > 0
    parts = ciar["parts"]
    if may_correct and not parts:
        parts = (await document(db, incident_id))["parts"]
    return CiarResponse.model_validate(
        {
            **ciar,
            "corrections": await list_corrections(db, incident_id),
            "can_correct": may_correct,
            "correctable": correctable(parts) if may_correct else [],
        }
    )


@router.post(
    "/{incident_id}/corrections",
    response_model=CiarCorrection,
    status_code=status.HTTP_201_CREATED,
    summary="Put a correction of the CIAR on record (Admin)",
)
async def correct_ciar(
    incident_id: UUID,
    payload: CorrectionCreate,
    request: Request,
    user: StaffUser,
    db: DatabaseDep,
) -> CiarCorrection:
    """An audit entry beside the CIAR, which stays as it is. For the Admin of an
    organization that took part, and the Admins who read every record."""
    if admin_access(user) is None:
        raise ForbiddenError("Your Admin puts corrections on record.")
    await assert_incident_visible(db, incident_id, user)
    await assert_responded(db, incident_id, user)
    correction = await add_correction(db, request, user, incident_id, payload)
    log.info(
        "ciar_corrected",
        incident_id=str(incident_id),
        field=payload.field,
        user_id=str(user.id),
    )
    return correction
