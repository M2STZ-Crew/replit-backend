"""Corrections of a CIAR, on record beside it (v1.12.57; Figma ADM-65, ADM-66).

"The CIAR doesn't change. This entry sits beside it in the audit log." A
correction is an audit entry, which nothing edits or deletes: the field, what the
CIAR says, what is right, and why. Whoever reads the CIAR, on the console, in the
app or as a PDF, reads its corrections with it.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import Request

from app.core.exceptions import BadRequestError, ConflictError
from app.db.session import Database
from app.schemas.auth import AuthenticatedUser
from app.schemas.ciar import CiarCorrection, CorrectionCreate
from app.services.audit import record_audit
from app.services.ciar import document
from app.services.ciar_parts import correctable
from app.services.incident_records import CORRECTION


def _same(one: str, other: str) -> bool:
    return " ".join(one.split()).casefold() == " ".join(other.split()).casefold()


async def list_corrections(db: Any, area_id: UUID) -> list[CiarCorrection]:
    """The incident's corrections, in the order they were made."""
    rows = await db.fetch(
        """
        select l.id, l.created_at, l.actor_role::text as by_role, l.metadata,
               u.full_name as by_name, o.name as organization
          from public.audit_logs l
          left join public.users u on u.id = l.actor_user_id
          left join public.organizations o on o.id = u.primary_org_id
         where l.area_id = $1 and l.action = $2
         order by l.created_at, l.id
        """,
        area_id,
        CORRECTION,
    )
    corrections = []
    for row in rows:
        said = row["metadata"]
        said = json.loads(said) if isinstance(said, str) else said
        corrections.append(
            CiarCorrection(
                id=row["id"],
                at=row["created_at"],
                by_name=row["by_name"],
                by_role=row["by_role"],
                organization=row["organization"],
                field=said["field"],
                label=said["label"],
                was=said.get("was"),
                now=said["now"],
                reason=said["reason"],
            )
        )
    return corrections


async def add_correction(
    db: Database,
    request: Request,
    user: AuthenticatedUser,
    area_id: UUID,
    payload: CorrectionCreate,
) -> CiarCorrection:
    """Put a correction on record. What it corrects is read here, never taken
    from the caller, so an entry cannot misquote the CIAR."""
    doc = await document(db, area_id)
    facts = doc["facts"]
    if not facts["post_incident_reports"]:
        raise ConflictError(
            "There is nothing to correct until a Post-Incident Report is sent.",
            error_code="no_report",
        )
    field = next((f for f in correctable(doc["parts"]) if f["field"] == payload.field), None)
    if field is None:
        raise BadRequestError("Choose a field of the CIAR.", error_code="unknown_field")
    standing = field["value"]
    for earlier in await list_corrections(db, area_id):
        if earlier.field == payload.field:
            standing = earlier.now
    if standing is not None and _same(standing, payload.value):
        raise BadRequestError("That is what is on record already.", error_code="same_value")
    async with db.acquire() as conn, conn.transaction():
        await record_audit(
            conn,
            request,
            user,
            action=CORRECTION,
            entity_type="area",
            entity_id=area_id,
            area_id=area_id,
            metadata={
                "field": payload.field,
                "label": field["label"],
                "was": field["value"],
                "now": payload.value,
                "reason": payload.reason,
                "reference": facts.get("reference"),
                "designation": facts["designation"],
            },
        )
        corrections = await list_corrections(conn, area_id)
    return next(
        c for c in reversed(corrections) if (c.field, c.now) == (payload.field, payload.value)
    )
