"""The incident report PDF, built with reportlab (Phase 14).

The CIAR as a report a fire coordinator or the BFP could file (six parts since
v1.12.57):

    title block and key facts, with the reference
    corrections on record       beside the CIAR, which they do not change
    Incident                    the place, and the location
    Part I to Part VI           app/services/ciar_parts.py, as the console and
                                the app show them; one subsection of Part V for
                                each responding team's report

A locked CIAR is printed as it was locked. Before that the parts are built from
what is on record so far, and the title block says it is not locked yet. Times
are printed in Philippine time - the facts hold UTC, which reads eight hours off
to anyone who was at the fire.

Pure and synchronous: build the bytes and hand them to a Response. It reads the
facts exactly as gather_incident_facts builds them.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from io import BytesIO
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.schemas.ciar import CiarCorrection
from app.services.ai_summary import ph_time
from app.services.ciar_parts import NARRATIVE, build_parts

_ACCENT = colors.HexColor("#C8400A")
_INK = colors.HexColor("#1A1A1A")
_MUTED = colors.HexColor("#666666")
_RULE = colors.HexColor("#D9D4CE")
_BAND = colors.HexColor("#F4F0EB")
_WARN = colors.HexColor("#9A3412")

_MARGIN = 18 * mm
# SimpleDocTemplate's frame pads its content 6pt a side. Tables are sized to the
# width paragraphs actually get, so headings and table edges line up.
_PAD = 6
_WIDTH = A4[0] - 2 * _MARGIN - 2 * _PAD

_AGENCY = {
    "fire_volunteer": "Fire Volunteers",
    "bfp": "Bureau of Fire Protection",
    "police": "Police",
    "medical": "Medical",
    "barangay": "Barangay",
}

_STATUS = {
    "reported": "Reported",
    "verified": "Verified",
    "en_route": "Responders on the way",
    "arrived": "Responders on scene",
    "fire_out": "Fire out",
    "post_incident_report": "Fire out - report pending",
    "closed": "Closed",
    "rejected": "Not confirmed",
    "declined": "Declined - no fire found",
    "merged": "Merged into another incident",
}


def _esc(text: object) -> str:
    """Escape the reportlab Paragraph markup characters."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _plain(text: str) -> str:
    """The built-in fonts have no arrow: "80% \u2192 20%" is "80% to 20%"."""
    return text.replace("\u2192", "to")


def _label(value: str | None) -> str:
    """'first_alarm' -> 'First alarm'."""
    if not value:
        return "None"
    return value.replace("_", " ").capitalize()


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()["BodyText"]
    body = ParagraphStyle(
        "body", parent=base, fontName="Helvetica", fontSize=9.5, leading=14, textColor=_INK
    )
    return {
        "body": body,
        "eyebrow": ParagraphStyle(
            "eyebrow", parent=body, fontName="Helvetica-Bold", fontSize=8, leading=10,
            textColor=_ACCENT,
        ),
        "title": ParagraphStyle(
            "title", parent=body, fontName="Helvetica-Bold", fontSize=22, leading=26
        ),
        "subtitle": ParagraphStyle(
            "subtitle", parent=body, fontSize=12, leading=16, textColor=_MUTED
        ),
        "h2": ParagraphStyle(
            "h2", parent=body, fontName="Helvetica-Bold", fontSize=12.5, leading=16,
            spaceBefore=4, spaceAfter=4,
        ),
        "h3": ParagraphStyle(
            "h3", parent=body, fontName="Helvetica-Bold", fontSize=10.5, leading=14
        ),
        "muted": ParagraphStyle(
            "muted", parent=body, fontSize=8.5, leading=12, textColor=_MUTED
        ),
        "key": ParagraphStyle(
            "key", parent=body, fontSize=8.5, leading=12, textColor=_MUTED
        ),
        "cell": ParagraphStyle("cell", parent=body, fontSize=9.5, leading=13),
        "head": ParagraphStyle(
            "head", parent=body, fontName="Helvetica-Bold", fontSize=8.5, leading=11,
            textColor=_MUTED,
        ),
        "warn": ParagraphStyle(
            "warn", parent=body, fontName="Helvetica-Bold", fontSize=9.5, leading=13,
            textColor=_WARN,
        ),
        "right": ParagraphStyle(
            "right", parent=body, fontSize=8.5, leading=12, textColor=_MUTED,
            alignment=TA_RIGHT,
        ),
    }


def _kv_table(rows: list[tuple[str, Any]], st: dict[str, ParagraphStyle]) -> Table:
    """Label on the left, value on the right, a hairline under each row."""
    data = [
        [
            Paragraph(_esc(key), st["key"]),
            value if not isinstance(value, str) else Paragraph(_esc(_plain(value)), st["cell"]),
        ]
        for key, value in rows
    ]
    # A row may be longer than a page (100 people, 100 items), and a filed report can't
    # be shortened: it goes on over the next one (v1.12.75).
    table = Table(data, colWidths=[44 * mm, _WIDTH - 44 * mm], hAlign="LEFT", splitInRow=1)
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LINEBELOW", (0, 0), (-1, -1), 0.4, _RULE),
            ]
        )
    )
    return table


def _section(*parts: Any) -> KeepTogether:
    """A heading and its table on one page, so neither is left behind by a break."""
    return KeepTogether(list(parts))


def _key_facts(facts: dict[str, Any], st: dict[str, ParagraphStyle]) -> Table:
    """The four facts a reader looks for first, in a shaded band under the title."""
    ts = facts["timestamps"]
    reports = facts.get("post_incident_reports") or []
    cells = [
        ("STATUS", _STATUS.get(str(facts["status"]), _label(str(facts["status"])))),
        ("REPORTED", ph_time(ts.get("reported_at"))),
        ("FIRE OUT", ph_time(ts.get("fire_out_at"))),
        ("TEAM REPORTS FILED", str(len(reports))),
    ]
    data = [
        [Paragraph(label, st["head"]) for label, _ in cells],
        [Paragraph(_esc(value), st["h3"]) for _, value in cells],
    ]
    table = Table(data, colWidths=[_WIDTH / 4] * 4, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), _BAND),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, 0), 8),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 1),
                ("TOPPADDING", (0, 1), (-1, 1), 1),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 9),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return table


def _part_flow(part: dict[str, Any], st: dict[str, ParagraphStyle]) -> list[Any]:
    """One of the six parts: its heading, its rows, then each group's."""
    flow: list[Any] = []
    heading = [
        Paragraph(_esc(f"PART {part['numeral']}"), st["eyebrow"]),
        Paragraph(_esc(part["heading"]), st["h2"]),
    ]
    rows = [(r["label"], r["text"]) for r in part["rows"]]
    if rows:
        flow.append(_section(*heading, _kv_table(rows, st)))
    else:
        flow += heading
    for number, group in enumerate(part["groups"], start=1):
        # Part V has one for each team's report, numbered as "5.1", "5.2".
        title = f"5.{number}  {group['title']}" if part["key"] == "resources" else group["title"]
        flow.append(Spacer(1, 4 * mm))
        flow.append(
            _section(
                Paragraph(_esc(title), st["h3"]),
                *([Paragraph(_esc(group["sub"]), st["muted"])] if group.get("sub") else []),
                Spacer(1, 1.5 * mm),
                _kv_table([(r["label"], r["text"]) for r in group["rows"]], st),
            )
        )
    return flow


def _narrative(text: str | None, model: str | None, st: dict[str, ParagraphStyle]) -> list[Any]:
    """Part VI: the AI's paragraphs, labelled as such."""
    if not (text and text.strip()):
        return [
            Paragraph(
                "Not written yet. It is written once every team that joined this incident has "
                "sent its Post-Incident Report.",
                st["muted"],
            )
        ]
    flow: list[Any] = []
    for para in text.split("\n\n"):
        cleaned = para.replace("\n", " ").strip()
        if cleaned:
            flow.append(Paragraph(_esc(_plain(cleaned)), st["body"]))
            flow.append(Spacer(1, 2 * mm))
    by = f" ({model})" if model else ""
    credit = f"Written by AI{by} from parts I to V of this report."
    flow.append(Paragraph(_esc(credit), st["muted"]))
    return flow


def _corrections(
    corrections: Sequence[CiarCorrection], st: dict[str, ParagraphStyle]
) -> list[Any]:
    """What an Admin has put right, before the document it is about."""
    flow: list[Any] = [Paragraph("Corrections on record", st["h2"])]
    rows: list[tuple[str, Any]] = []
    for c in corrections:
        who = ", ".join(p for p in (c.by_name, c.organization) if p) or "An Admin"
        was = f", not {c.was}" if c.was else ""
        rows.append((ph_time(c.at), f"{c.label} is {c.now}{was}. {c.reason} ({who})"))
    flow.append(_kv_table(rows, st))
    flow.append(Paragraph("The CIAR below is unchanged.", st["muted"]))
    flow.append(Spacer(1, 6 * mm))
    return flow


def build_fire_out_pdf(
    facts: dict[str, Any],
    summary_text: str | None,
    *,
    summary_model: str | None = None,
    parts: list[dict[str, Any]] | None = None,
    locked_at: datetime | None = None,
    corrections: Sequence[CiarCorrection] = (),
    compress: bool = True,
) -> bytes:
    """Build the incident report PDF and return its bytes.

    ``parts`` are the CIAR's as they were locked, at ``locked_at``; without them
    they are built from ``facts`` and ``summary_text``. ``compress=False`` leaves
    the page text readable in the bytes, which is how the tests check what the
    report actually says.
    """
    st = _styles()
    designation = str(facts["designation"])
    generated = ph_time(datetime.now(UTC))
    parts = parts or build_parts(facts, summary_text)
    # The report's own reference; before a report is filed, the Area's number
    # (v1.12.42), kept for this and nowhere on screen.
    reference = str(facts.get("reference") or facts.get("area_code") or "-")

    def _page(canvas: Canvas, doc: SimpleDocTemplate) -> None:
        canvas.saveState()
        canvas.setStrokeColor(_RULE)
        canvas.setLineWidth(0.4)
        canvas.line(_MARGIN + _PAD, 14 * mm, A4[0] - _MARGIN - _PAD, 14 * mm)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(_MUTED)
        canvas.drawString(
            _MARGIN + _PAD,
            9.5 * mm,
            f"RepLiT Fire Incident Report - {designation} - generated {generated}",
        )
        canvas.drawRightString(A4[0] - _MARGIN - _PAD, 9.5 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        title=f"Fire Incident Report - {designation}",
        author="RepLiT",
        leftMargin=_MARGIN,
        rightMargin=_MARGIN,
        topMargin=16 * mm,
        bottomMargin=20 * mm,
        pageCompression=1 if compress else 0,
    )
    flow: list[Any] = []

    # ------------------------------------------------------------ title ---
    flow.append(Paragraph("REPLIT - METRO MANILA", st["eyebrow"]))
    flow.append(Spacer(1, 1.5 * mm))
    flow.append(Paragraph("Fire Incident Report", st["title"]))
    flow.append(Paragraph(_esc(designation), st["subtitle"]))
    flow.append(Spacer(1, 3 * mm))
    flow.append(HRFlowable(width="100%", thickness=1.2, color=_ACCENT, spaceAfter=4 * mm))
    flow.append(_key_facts(facts, st))
    flow.append(Spacer(1, 6 * mm))

    # -------------------------------------------- corrections, incident ---
    if corrections:
        flow += _corrections(corrections, st)
    flow.append(
        _section(
            Paragraph("Incident", st["h2"]),
            _kv_table(
                [
                    ("Reference", reference),
                    # Street, barangay, district and city (v1.12.45).
                    ("Place", str(facts.get("place_line") or designation)),
                    (
                        "Location",
                        f"{facts['centroid']['lat']}, {facts['centroid']['lng']} (lat, lng)",
                    ),
                    (
                        "CIAR",
                        f"Locked {ph_time(locked_at)}, read only"
                        if locked_at
                        else "Not locked yet: this is what is on record so far",
                    ),
                ],
                st,
            ),
        )
    )

    # --------------------------------------------------------- the parts ---
    for part in parts:
        flow.append(Spacer(1, 6 * mm))
        flow += _part_flow(part, st)
        if part["key"] == NARRATIVE:
            flow += _narrative(part["text"], summary_model, st)

    doc.build(flow, onFirstPage=_page, onLaterPages=_page)
    return buffer.getvalue()
