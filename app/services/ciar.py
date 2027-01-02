"""Writing the CIAR and locking it, which closes the incident (v1.12.57).

Once every team that went has sent its Post-Incident Report, or was let off
(app/services/pir_queue.py), the server gathers the records
(app/services/ai_summary.py), asks DeepSeek for the narrative, and stores it with
the other five parts (app/services/ciar_parts.py) in public.ai_summaries. The
incident closes in the same transaction: "closes when the CIAR is attached" (Figma
ADM-63, COO-14).

A locked CIAR is never edited or written again. What turns out to be wrong in it
is put right by a correction on record beside it (app/services/corrections.py).

A try that fails is made again every ten minutes by app/workers/ciar.py, which
also finds the ones a restart interrupted. A server with no AI key writes none:
there the last report closes the incident, as before v1.12.57.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID

from app.core.config import get_settings
from app.core.exceptions import ConflictError, NotFoundError
from app.core.logging import get_logger
from app.db.session import Database, database
from app.integrations.deepseek_ai import DeepSeekClient, SummaryResult
from app.services.ai_summary import (
    IncidentFacts,
    gather_incident_facts,
    note_started,
    row_to_dict,
    summary_state,
)
from app.services.audit import record_audit
from app.services.ciar_parts import build_parts
from app.services.incident_records import CIAR_LOCKED
from app.services.pir_queue import (
    let_off_overdue,
    pir_progress,
    reports_complete_sql,
    write_down_suspended,
)

log = get_logger(__name__)

# How the stored parts are laid out, should that ever change.
_VERSION = 1

# The incidents whose CIAR this process is writing, and those whose last try
# failed. Forgotten on a restart, which the worker makes up for.
_running: set[UUID] = set()
_failed: set[UUID] = set()

_STORED_COLS = """id, area_id, model, summary_text, structured_report,
                  prompt_tokens, completion_tokens, cached_tokens, total_tokens,
                  cost_usd, provider_request_id, generated_at"""


@contextmanager
def _writing(area_id: UUID) -> Iterator[None]:
    """One writer at a time for an incident, and how it went."""
    if area_id in _running:
        raise ConflictError("The CIAR is being written.", error_code="ciar_in_progress")
    _running.add(area_id)
    _failed.discard(area_id)
    note_started(area_id)
    try:
        yield
    except Exception:
        _failed.add(area_id)
        raise
    finally:
        _running.discard(area_id)


async def write_ciar(db: Database, client: DeepSeekClient, area_id: UUID) -> dict[str, Any]:
    """Write the CIAR, lock it and close the incident; the stored row.

    The caller has checked that no report is waited for. One that comes in while
    DeepSeek is writing sends it back to the records once more.
    """
    with _writing(area_id):
        for _ in range(2):
            facts = await gather_incident_facts(db, area_id)
            result = await client.summarize_incident(facts.facts_text)
            result = replace(result, summary_text=facts.codes.put_back(result.summary_text))
            locked = await _lock(db, area_id, facts, result)
            if locked is not None:
                row, closed = locked
                break
        else:
            raise ConflictError("Reports kept coming in while the CIAR was being written.")
    if closed:
        await _announce_closed(db, area_id)
    return row


async def _lock(
    db: Database, area_id: UUID, facts: IncidentFacts, result: SummaryResult
) -> tuple[dict[str, Any], bool] | None:
    """Store the CIAR and close the incident, together. None when a report came
    in that ``facts`` does not have; else the row, and whether this closed it."""
    async with db.acquire() as conn, conn.transaction():
        status = await conn.fetchval(
            "select status::text from public.areas where id = $1 for update", area_id
        )
        if status is None:
            raise NotFoundError("Incident not found.")
        filed = await conn.fetchrow(
            """
            select count(*) as reports, max(submitted_at) as last_at,
                   (array_agg(filed_by order by submitted_at desc))[1] as last_by
              from public.post_incident_reports
             where area_id = $1
            """,
            area_id,
        )
        if filed["reports"] != len(facts.structured["post_incident_reports"]):
            return None
        # One already covers every report (another server wrote it meanwhile):
        # that is the CIAR, and this narrative is dropped.
        row = await conn.fetchrow(
            f"""
            select {_STORED_COLS} from public.ai_summaries
             where area_id = $1 and generated_at >= coalesce($2::timestamptz, '-infinity')
             order by generated_at desc limit 1
            """,
            area_id,
            filed["last_at"],
        )
        written = row is None
        if written:
            structured = {
                **facts.structured,
                "ciar": {
                    "version": _VERSION,
                    "parts": build_parts(facts.structured, result.summary_text),
                },
            }
            row = await conn.fetchrow(
                f"""
                insert into public.ai_summaries
                    (area_id, model, prompt, prompt_tokens, completion_tokens, cached_tokens,
                     total_tokens, cost_usd, summary_text, structured_report, provider_request_id)
                values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb, $11)
                returning {_STORED_COLS}
                """,
                area_id,
                result.model,
                facts.facts_text,
                result.prompt_tokens,
                result.completion_tokens,
                result.cached_tokens,
                result.total_tokens,
                result.cost_usd,
                result.summary_text,
                json.dumps(structured),
                result.request_id,
            )
        closing = (
            status == "post_incident_report" and (await pir_progress(conn, area_id)).complete
        )
        if closing:
            await write_down_suspended(conn, area_id)
            await _close(conn, area_id, filed["last_by"])
        if written or closing:
            await record_audit(
                conn,
                None,
                None,
                action=CIAR_LOCKED,
                entity_type="area",
                entity_id=area_id,
                area_id=area_id,
                before_state={"status": status},
                after_state={"status": "closed" if closing else status},
                metadata={
                    "reference": facts.structured.get("reference"),
                    "designation": facts.structured["designation"],
                    "closed_the_incident": closing,
                },
            )
    assert row is not None
    return row_to_dict(row), closing


async def _close(conn: Any, area_id: UUID, closed_by: UUID | None) -> None:
    """Closed by whoever sent the last report, which is what it waited for; by
    nobody if none came."""
    await conn.execute(
        "update public.areas set status = 'closed', closed_by = $2 where id = $1",
        area_id,
        closed_by,
    )


async def _announce_closed(db: Database, area_id: UUID) -> None:
    """Tell the staff's screens and the reporters. The CIAR stands either way."""
    # Here, not above: the routes import this module.
    from app.api.routes.incidents import finish_incident_change

    try:
        await finish_incident_change(db, area_id, "incident_closed")
    except Exception:
        log.error("ciar_close_not_announced", incident_id=str(area_id), exc_info=True)


async def summarize_in_background(area_id: UUID) -> None:
    """Write the CIAR after the request that filed the last report.

    A background task, so that filing never waits on DeepSeek, and on the shared
    pool, because that request has finished. Nothing here may surface as a failed
    filing: the reports are stored either way. A failure is otherwise invisible,
    so it is logged as an error, and a missing API key as a warning: when this
    was first checked, eight incidents had passed fire out and not one had a
    summary, and nothing anywhere had said so.
    """
    if not get_settings().deepseek_configured:
        log.warning("incident_summary_skipped", incident_id=str(area_id), reason="no_api_key")
        return
    if area_id in _running:
        return
    try:
        await write_ciar(database, DeepSeekClient(), area_id)
        log.info("incident_summary_generated", incident_id=str(area_id))
    except Exception:
        log.error("incident_summary_failed", incident_id=str(area_id), exc_info=True)


# --------------------------------------------------------------------------- #
# The incidents that wait only for it
# --------------------------------------------------------------------------- #
async def let_go_overdue(db: Database) -> None:
    """A week after a fire is out its CIAR no longer waits for a report. Never raises:
    the CIARs that are due are written all the same."""
    try:
        teams = await let_off_overdue(db)
        if teams:
            log.warning("reports_overdue", teams=teams)
    except Exception:
        log.error("overdue_reports_failed", exc_info=True)


async def is_locked(db: Database, area_id: UUID) -> bool:
    """Closed, with its CIAR: a report that comes in later is on record beside it."""
    return bool(
        await db.fetchval(
            "select exists (select 1 from public.areas a join public.ai_summaries s "
            "on s.area_id = a.id where a.id = $1 and a.status = 'closed')",
            area_id,
        )
    )


async def awaiting_ciar(db: Database, *, limit: int) -> list[UUID]:
    """Fire out, no report to wait for, and still open: the CIAR is all that is left."""
    rows = await db.fetch(
        f"""
        select a.id from public.areas a
         where a.status = 'post_incident_report' and {reports_complete_sql('a.id')}
         order by a.post_incident_report_at
         limit $1
        """,
        limit,
    )
    return [r["id"] for r in rows]


async def close_without_ciar(db: Database, area_id: UUID) -> bool:
    """Close an incident whose reports are all in on a server that writes no
    CIAR (its AI key was taken away), so that it does not stay open for good."""
    async with db.acquire() as conn, conn.transaction():
        status = await conn.fetchval(
            "select status::text from public.areas where id = $1 for update", area_id
        )
        if status != "post_incident_report" or not (await pir_progress(conn, area_id)).complete:
            return False
        last_by = await conn.fetchval(
            "select filed_by from public.post_incident_reports where area_id = $1 "
            "order by submitted_at desc limit 1",
            area_id,
        )
        await write_down_suspended(conn, area_id)
        await _close(conn, area_id, last_by)
        await record_audit(
            conn,
            None,
            None,
            action="incident.close",
            entity_type="area",
            entity_id=area_id,
            area_id=area_id,
            before_state={"status": status},
            after_state={"status": "closed"},
            metadata={"reason": "no_ai_key"},
        )
    await _announce_closed(db, area_id)
    return True


# --------------------------------------------------------------------------- #
# Reading it
# --------------------------------------------------------------------------- #
def ciar_state(
    area_id: UUID, row: dict[str, Any], *, configured: bool
) -> tuple[str, str | None]:
    """Where an incident's CIAR stands, and why when it failed. ``row`` is what
    :func:`read_ciar` reads."""
    if row["last_filed_at"] is None and not row.get("reports_complete"):
        return "waiting", None
    state = summary_state(row, configured=configured)
    if state == "unavailable":
        return "failed", "no_ai_key"
    if state == "writing" and area_id in _failed and area_id not in _running:
        return "failed", "ai_error"
    return state, None


async def read_ciar(db: Database, area_id: UUID) -> dict[str, Any]:
    """The incident's CIAR as CiarResponse has it, without the corrections."""
    area = await db.fetchrow(
        """
        select a.designation, a.place_line, a.report_ref as reference,
               a.status::text as status, a.fire_type, a.fire_subtype,
               a.resolved_at as fire_out_at,
               p.reports_filed, p.last_filed_at, p.last_filed_by,
               coalesce(
                   (select o.name from public.area_acceptances x
                      join public.organizations o on o.id = x.organization_id
                     where x.area_id = a.id
                     order by x.is_first desc, x.accepted_at limit 1),
                   (select o.name from public.users u
                      join public.organizations o on o.id = u.primary_org_id
                     where u.id = a.verified_by)) as lead_organization,
               s.generated_at, s.model, s.summary_text,
               s.structured_report -> 'ciar' as ciar
          from public.areas a
          left join lateral (
              select count(*) as reports_filed, max(pr.submitted_at) as last_filed_at,
                     (array_agg(pr.filed_by_name order by pr.submitted_at desc))[1]
                         as last_filed_by
                from public.post_incident_reports pr
               where pr.area_id = a.id
          ) p on true
          left join lateral (
              select x.generated_at, x.model, x.summary_text, x.structured_report
                from public.ai_summaries x
               where x.area_id = a.id
               order by x.generated_at desc
               limit 1
          ) s on true
         where a.id = $1
        """,
        area_id,
    )
    if area is None:
        raise NotFoundError("Incident not found.")
    row = dict(area)
    progress = await pir_progress(db, area_id)
    row["pir_waiting"], row["reports_complete"] = len(progress.waiting), progress.complete
    state, reason = ciar_state(area_id, row, configured=get_settings().deepseek_configured)
    ready = state == "ready"
    return {
        "area_id": area_id,
        "reference": row["reference"],
        "designation": row["designation"],
        "place_line": row["place_line"],
        "status": row["status"],
        "fire_type": row["fire_type"],
        "fire_subtype": row["fire_subtype"],
        "state": state,
        "reason": reason,
        "waiting_on": list(progress.waiting_names) if state == "waiting" else [],
        "fire_out_at": row["fire_out_at"],
        "reports_filed": row["reports_filed"] or 0,
        "report_sent_at": row["last_filed_at"],
        "report_sent_by": row["last_filed_by"],
        "lead_organization": row["lead_organization"],
        "locked_at": row["generated_at"] if ready else None,
        "model": row["model"] if ready else None,
        "parts": (
            await _parts_of(db, area_id, row["ciar"], row["summary_text"]) if ready else []
        ),
    }


async def _parts_of(
    db: Database, area_id: UUID, stored: Any, narrative: str | None
) -> list[dict[str, Any]]:
    """The parts as they were locked. A CIAR from before v1.12.57 is its
    narrative alone: the other five are read from the records, which stopped
    changing when the incident closed."""
    parts = _stored_parts(stored)
    if parts:
        return parts
    facts = await gather_incident_facts(db, area_id)
    return build_parts(facts.structured, narrative)


def _stored_parts(ciar: Any) -> list[dict[str, Any]]:
    """The parts in structured_report's ``ciar``; none before v1.12.57."""
    parsed = json.loads(ciar) if isinstance(ciar, str) else ciar
    return list((parsed or {}).get("parts") or [])


async def document(db: Database, area_id: UUID) -> dict[str, Any]:
    """What the PDF prints and a correction quotes: the locked CIAR, or what is
    on record so far. ``locked_at`` says which."""
    facts = await gather_incident_facts(db, area_id)
    stored = await db.fetchrow(
        """
        select model, summary_text, generated_at, structured_report -> 'ciar' as ciar
          from public.ai_summaries
         where area_id = $1
         order by generated_at desc
         limit 1
        """,
        area_id,
    )
    last_filed = facts.structured.get("last_filed_at")
    if stored is not None and (
        last_filed is None
        or facts.structured.get("status") == "closed"
        or stored["generated_at"] >= datetime.fromisoformat(last_filed)
    ):
        return {
            "facts": facts.structured,
            "parts": _stored_parts(stored["ciar"])
            or build_parts(facts.structured, stored["summary_text"]),
            "model": stored["model"],
            "locked_at": stored["generated_at"],
        }
    return {
        "facts": facts.structured,
        "parts": build_parts(facts.structured, None),
        "model": None,
        "locked_at": None,
    }
