from __future__ import annotations

import io
from html import escape
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    HRFlowable, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from app.reporting.graph_drawing import relationship_drawing


_BLUE = colors.HexColor("#173fad")
_LIGHT = colors.HexColor("#eaf0ff")
_BORDER = colors.HexColor("#cbd5e1")
_TEXT = colors.HexColor("#172033")
_MUTED = colors.HexColor("#475569")


def _paragraph(value: Any, style: ParagraphStyle) -> Paragraph:
    text = escape(str(value if value is not None else "—")).replace("\n", "<br/>")
    return Paragraph(text, style)


def _table_style(header: bool = True) -> TableStyle:
    commands = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.35, _BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]
    if header:
        commands.extend([
            ("BACKGROUND", (0, 0), (-1, 0), _LIGHT),
            ("TEXTCOLOR", (0, 0), (-1, 0), _BLUE),
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, _BLUE),
        ])
    return TableStyle(commands)


def _on_page(canvas, doc) -> None:
    canvas.saveState()
    page_width, page_height = letter
    canvas.setStrokeColor(_BORDER)
    canvas.setLineWidth(0.5)
    canvas.line(0.65 * inch, 0.52 * inch, page_width - 0.65 * inch, 0.52 * inch)
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(_MUTED)
    canvas.drawString(0.65 * inch, 0.34 * inch, "TRACEPOINT  |  Investigation report")
    canvas.drawRightString(page_width - 0.65 * inch, 0.34 * inch, f"Page {doc.page}")
    canvas.restoreState()


def build_pdf(
    *,
    title: str,
    case: dict[str, Any],
    sections: list[dict[str, Any]],
    graph: dict[str, Any],
    source_snapshot: dict[str, Any],
) -> bytes:
    """Build a self-contained PDF from database-derived report data."""
    output = io.BytesIO()
    doc = SimpleDocTemplate(
        output, pagesize=letter, rightMargin=0.62 * inch, leftMargin=0.62 * inch,
        topMargin=0.72 * inch, bottomMargin=0.72 * inch,
        title=title, author="TRACEPOINT", subject=f"Investigation {case['case_number']}",
    )
    base = getSampleStyleSheet()
    styles = {
        "title": ParagraphStyle("TPTitle", parent=base["Title"], fontName="Helvetica-Bold",
                                fontSize=22, leading=27, alignment=TA_LEFT, textColor=_TEXT, spaceAfter=8),
        "subtitle": ParagraphStyle("TPSubtitle", parent=base["Normal"], fontSize=10, leading=14,
                                   textColor=_MUTED, spaceAfter=12),
        "h1": ParagraphStyle("TPH1", parent=base["Heading1"], fontName="Helvetica-Bold",
                             fontSize=15, leading=19, textColor=_BLUE, spaceBefore=13, spaceAfter=6,
                             keepWithNext=True),
        "h2": ParagraphStyle("TPH2", parent=base["Heading2"], fontName="Helvetica-Bold",
                             fontSize=10, leading=13, textColor=_TEXT, spaceBefore=8, spaceAfter=4,
                             keepWithNext=True),
        "body": ParagraphStyle("TPBody", parent=base["BodyText"], fontSize=8.5, leading=12,
                               textColor=_TEXT, spaceAfter=5),
        "cell": ParagraphStyle("TPCell", parent=base["BodyText"], fontSize=6.6, leading=8.2,
                               textColor=_TEXT, wordWrap="CJK"),
        "cell_head": ParagraphStyle("TPCellHead", parent=base["BodyText"], fontName="Helvetica-Bold",
                                    fontSize=6.7, leading=8.4, textColor=_BLUE, wordWrap="CJK"),
        "label": ParagraphStyle("TPLabel", parent=base["BodyText"], fontName="Helvetica-Bold",
                                fontSize=7.2, leading=9, textColor=_MUTED),
    }
    usable_width = letter[0] - doc.leftMargin - doc.rightMargin
    story: list[Any] = [
        Spacer(1, 0.25 * inch),
        Paragraph("TRACEPOINT", ParagraphStyle("Brand", parent=styles["h2"], fontSize=9, textColor=_BLUE)),
        Paragraph(escape(title), styles["title"]),
        Paragraph(f"{escape(case['case_number'])} · {escape(case['title'])}", styles["subtitle"]),
        HRFlowable(width="100%", thickness=1.1, color=_BLUE, spaceAfter=12),
        Paragraph("Report purpose and provenance", styles["h2"]),
        Paragraph(
            "This document presents records stored for the investigation at generation time. "
            "It distinguishes recorded facts from investigator assessments and heuristic relationships; "
            "it does not independently establish cause, intent, or culpability. "
            "Long table cells are limited to 1,800 characters; consult the underlying record for full text.", styles["body"]
        ),
        Paragraph(f"Report ID: {escape(case['report_id'])}", styles["body"]),
        Paragraph(f"Generated at (UTC): {escape(source_snapshot['generated_at'])}", styles["body"]),
        PageBreak(),
    ]

    for section in sections:
        story.append(Paragraph(escape(section["title"]), styles["h1"]))
        story.append(Paragraph(escape(section["description"]), styles["body"]))
        for line in section.get("body", []):
            story.append(Paragraph(escape(str(line)).replace("\n", "<br/>"), styles["body"]))

        columns = section.get("columns", [])
        rows = section.get("rows", [])
        if rows and columns:
            if len(columns) > 6:
                # Wide provenance records are rendered as labeled field/value pairs to keep type readable.
                for index, row in enumerate(rows, 1):
                    story.append(Paragraph(f"Record {index}", styles["h2"]))
                    pairs = [[_paragraph(label, styles["label"]), _paragraph(value, styles["cell"])]
                             for label, value in zip(columns, row)]
                    detail_table = Table(pairs, colWidths=[1.35 * inch, usable_width - 1.35 * inch],
                                         hAlign="LEFT")
                    detail_table.setStyle(_table_style(header=False))
                    story.append(detail_table)
                    story.append(Spacer(1, 4))
            else:
                table_data = [[_paragraph(value, styles["cell_head"]) for value in columns]]
                table_data.extend([[_paragraph(value, styles["cell"]) for value in row] for row in rows])
                widths = [usable_width / len(columns)] * len(columns)
                table = LongTable(table_data, colWidths=widths, repeatRows=1, splitByRow=1,
                                  hAlign="LEFT")
                table.setStyle(_table_style())
                story.append(table)
        elif not rows:
            story.append(Paragraph("No matching records were stored for this section.", styles["body"]))

        if section["id"] == "relationship_analysis":
            drawing = relationship_drawing(graph, width=usable_width, height=250)
            if drawing is not None:
                story.extend([Spacer(1, 8), Paragraph("Recorded relationship overview", styles["h2"]), drawing])
                story.append(Paragraph(
                    "Green: verified basis. Amber: inferred basis. Slate: manually recorded basis. "
                    "The full relationship register above is authoritative; the diagram omits nodes beyond its display limit.",
                    styles["body"],
                ))
        if section["id"] == "audit_and_limitations":
            story.append(Paragraph("Report source snapshot", styles["h2"]))
            chains = source_snapshot.get("chains", {})
            for name in ("custody", "audit"):
                item = chains.get(name, {})
                story.append(Paragraph(
                    f"{name.title()} chain — valid: {item.get('valid')}; entries checked: "
                    f"{item.get('entries_checked')}; head sequence: {item.get('head_seq')}; "
                    f"head hash: {item.get('head_hash') or 'No entries'}.", styles["body"]
                ))
            counts = source_snapshot.get("row_counts", {})
            story.append(Paragraph("Row counts: " + escape(", ".join(
                f"{key}={value}" for key, value in sorted(counts.items())
            )), styles["body"]))

    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)
    return output.getvalue()
