from datetime import UTC, datetime
from io import BytesIO

from docx import Document
from docx.shared import RGBColor

from .models import ClauseReview, Decision, Run
from .text import xml_text


def review_status(review: ClauseReview) -> str:
    if not review.findings and not review.replacement:
        return "No deviation recorded"
    return review.decision.value


def render_report(run: Run) -> bytes:
    document = Document()
    document.core_properties.title = "ClauseLens Contract Review"
    document.core_properties.author = "ClauseLens"
    document.add_heading("ClauseLens Contract Review", 0)
    document.add_paragraph(xml_text(f"{run.contract_name} · {run.playbook_name}"), style="Subtitle")
    document.add_paragraph(xml_text(f"{datetime.now(UTC):%Y-%m-%d %H:%M UTC}  |  Groq model: {run.model}"))
    document.add_paragraph(
        f"{len(run.reviews)} sections reviewed or queued for review  |  "
        f"{sum(review.decision == Decision.ACCEPTED for review in run.reviews)} accepted  |  "
        f"{sum(review.decision == Decision.REJECTED for review in run.reviews)} rejected"
    )
    document.add_heading("Processing record", 1)
    for stage in run.stages:
        document.add_paragraph(xml_text(f"{stage.label} · {stage.state} — {stage.detail}"), style="List Bullet")
    for error in run.errors:
        document.add_paragraph(xml_text(error), style="List Bullet")
    if run.coverage:
        document.add_heading("Playbook coverage questions", 1)
        for finding in run.coverage:
            document.add_paragraph(xml_text(f"{finding.rule_id} · {finding.rule_quote}"))
            document.add_paragraph(xml_text(finding.risk))

    document.add_heading("Clause review", 1)
    for review in run.reviews:
        document.add_heading(xml_text(f"{review.clause.number}  ·  {review_status(review)}"), 2)
        table = document.add_table(rows=2, cols=2)
        table.style = "Light Shading Accent 1"
        table.cell(0, 0).text = "Original language"
        table.cell(0, 1).text = "Proposed language"
        table.cell(1, 0).text = xml_text(review.clause.text)
        table.cell(1, 1).text = xml_text(review.replacement) or "No replacement available."
        if review.replacement:
            table.cell(1, 1).paragraphs[0].runs[0].font.color.rgb = RGBColor.from_string("155F4B")
        for finding in review.findings:
            summary = document.add_paragraph()
            summary.add_run(xml_text(f"{finding.rule_id or 'Review item'} · {finding.severity} risk · {finding.confidence}")).bold = True
            document.add_paragraph(xml_text(finding.risk))
            if finding.clause_quote:
                document.add_paragraph(xml_text(f"Clause evidence: “{finding.clause_quote}”"))
            if finding.rule_quote:
                document.add_paragraph(xml_text(f"Playbook evidence: “{finding.rule_quote}”"))
            for check in finding.checks:
                document.add_paragraph(xml_text(f"{check.state} · {check.name} — {check.detail}"), style="List Bullet")
        for check in [*review.aligned_checks, *review.draft_checks]:
            document.add_paragraph(xml_text(f"{check.state} · {check.name} — {check.detail}"), style="List Bullet")
    output = BytesIO()
    document.save(output)
    return output.getvalue()
