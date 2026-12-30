from io import BytesIO
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
from docx import Document
from streamlit.testing.v1 import AppTest

from clauselens import agents, models, report
from clauselens.models import Check, CheckState, Decision, Detection, Drafts
from clauselens.pipeline import analyze, can_accept, revise_clause

CONTRACT = (
    "1. Payment. Customer shall pay Vendor's invoices within 15 days of receipt.\n"
    "2. Governing Law. This agreement is governed by the laws of Vendor's home jurisdiction."
)
PLAYBOOK = (
    "Payment terms must be Net 30 or longer.\n"
    "Governing law and jurisdiction must be mutually neutral or Customer-favorable."
)
PAYMENT = CONTRACT.splitlines()[0].replace("15 days", "30 days")
VENUE = "2. Governing Law. This agreement is governed by the laws of [jurisdiction]."


class ReviewAgents:
    model = "test"

    def verify_model(self):
        pass

    def detect(self, payload):
        return Detection.model_validate({
            "reviewed_clause_ids": ["C01", "C02"],
            "observations": [{
                "clause_id": clause["id"], "rule_id": rule["id"],
                "clause_quote": clause["text"], "rule_quote": rule["text"],
                "disposition": "deviation", "risk": "The stated term departs from the policy.",
                "severity": "Medium",
            } for clause, rule in zip(payload["clauses"], payload["rules"], strict=True)],
        })

    def draft(self, payload):
        return Drafts.model_validate({"drafts": [
            {"clause_id": "C01", "replacement": PAYMENT, "unresolved": ""},
            {"clause_id": "C02", "replacement": VENUE, "unresolved": "Confirm the parties' intended jurisdiction."},
        ]})


@pytest.fixture
def run():
    return analyze(("contract.txt", CONTRACT.encode()), ("playbook.txt", PLAYBOOK.encode()), ReviewAgents())


@pytest.mark.parametrize("decision", [Decision.ACCEPTED, Decision.REJECTED])
def test_edit_resets_final_decision_and_rechecks_original_terms(run, decision):
    review = run.reviews[0]
    review.decision = decision
    revise_clause(run, "C01", PAYMENT.replace("30 days", "45 days"), {}, "")
    assert review.decision == Decision.PENDING and can_accept(review)
    assert review.revision.ai_language == PAYMENT
    assert "45 day(s)" in review.draft_checks[0].detail
    revise_clause(run, "C01", PAYMENT.replace("Customer shall pay Vendor", "Vendor shall pay Customer"), {}, "")
    assert not can_accept(review) and review.decision == Decision.REVIEW
    assert any(c.name == "Draft preservation" for c in review.draft_checks)


def test_empty_draft_can_be_repaired_and_values_do_not_override_failed_checks(run):
    review = run.reviews[0]
    revise_clause(run, "C01", "", {}, "")
    assert not can_accept(review)
    template = PAYMENT.replace("30 days", "[days] days")
    revise_clause(run, "C01", template, {"days": "5"}, "Reviewer confirmed.")
    assert any(c.state == CheckState.FAILED for c in review.draft_checks)
    assert not can_accept(review)
    revise_clause(run, "C01", template, {"days": "35"}, "Approved payment window.")
    assert can_accept(review)


def test_manual_input_revalidation_checks_other_contract_sections(run):
    other = run.reviews[1].clause
    other.text = "2. Payment timing. Customer shall pay Vendor's invoices exactly 45 days after receipt."
    review = run.reviews[0]
    review.clause.text = "1. Payment. Customer shall pay Vendor's invoices exactly 15 days after receipt."
    revise_clause(run, "C01", review.clause.text.replace("15 days", "35 days"), {}, "")
    assert any(c.name == "Document consistency" for c in review.draft_checks)
    assert not can_accept(review)


def test_reviewer_note_cannot_clear_a_separate_external_approval_question(run):
    review = run.reviews[0]
    review.draft_checks.append(Check(
        name="Drafting context", state=CheckState.REVIEW, detail="Confirm approval under the side agreement.",
    ))
    revise_clause(run, "C01", PAYMENT.replace("30 days", "[days] days"), {"days": "45"}, "Chosen period.")
    assert any(c.name == "Drafting context" and "side agreement" in c.detail for c in review.draft_checks)
    assert review.decision == Decision.REVIEW and not can_accept(review)


@pytest.mark.parametrize("already_edited", [False, True])
def test_reviewer_can_apply_after_streamlit_reloads_model_classes(run, already_edited):
    review = run.reviews[0]
    if already_edited:
        revise_clause(run, "C01", PAYMENT.replace("30 days", "35 days"), {}, "")
        review = run.reviews[0]
    spec = spec_from_file_location("reloaded_clauselens_models", models.__file__)
    reloaded = module_from_spec(spec)
    spec.loader.exec_module(reloaded)
    from clauselens import pipeline
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pipeline, "ReviewerRevision", reloaded.ReviewerRevision)
        revise_clause(run, "C01", PAYMENT.replace("30 days", "40 days"), {}, "")
    assert review.replacement == PAYMENT.replace("30 days", "40 days")
    assert review.revision.ai_language == PAYMENT
    assert type(review.revision.ai_checks[0]) is reloaded.Check
    assert can_accept(review)
    review.decision = Decision.ACCEPTED
    revise_clause(run, "C01", review.replacement, {}, "")
    assert review.decision == Decision.ACCEPTED


def test_optional_reviewer_inputs_can_be_unset(run):
    template = PAYMENT.replace("30 days", "[days] days")
    revise_clause(run, "C01", template, {"days": None}, None)
    review = run.reviews[0]
    assert review.replacement == template
    assert review.revision.note == "" and not review.revision.inputs
    assert not can_accept(review)


def test_streamlit_upload_edit_resolve_revalidate_accept_and_export(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(agents, "GroqAgents", lambda key, model: ReviewAgents())
    reports = []
    writer = report.render_report

    def capture(run):
        data = writer(run)
        reports.append(data)
        return data

    monkeypatch.setattr(report, "render_report", capture)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run()
    app.file_uploader[0].set_value(("contract.txt", CONTRACT.encode(), "text/plain"))
    app.file_uploader[1].set_value(("playbook.txt", PLAYBOOK.encode(), "text/plain"))
    app.run()
    next(button for button in app.button if button.label == "Run review").click().run()
    app.button(key="accept-1-C01").click().run()
    app.checkbox(key="edit-1-C01").check().run()
    app.text_area(key="language-1-C01").set_value(PAYMENT.replace("30 days", "12 days")).run()
    assert app.session_state["run"].reviews[0].decision == Decision.REVIEW
    assert app.button(key="accept-1-C01").disabled
    updated_payment = PAYMENT.replace("30 days", "40 days")
    app.text_area(key="language-1-C01").set_value(updated_payment)
    app.button(key="apply-1-C01").click().run()
    assert app.session_state["run"].reviews[0].replacement == updated_payment
    assert any("<ins>40</ins>" in element.value for element in app.markdown)
    app.button(key="accept-1-C01").click().run()
    app.checkbox(key="edit-1-C02").check().run()
    app.text_input[0].set_value("Delaware").run()
    app.text_area(key="basis-1-C02").set_value("Reviewer confirmed this selection with the parties.").run()
    venue = app.session_state["run"].reviews[1]
    assert venue.replacement.endswith("Delaware.") and venue.decision == Decision.REVIEW
    assert any(c.name.startswith("Draft venue") for c in venue.draft_checks)
    assert app.button(key="accept-1-C02").disabled
    doc = Document(BytesIO(reports[-1]))
    paragraphs = "\n".join(p.text for p in doc.paragraphs)
    assert doc.tables[0].cell(1, 1).text == PAYMENT.replace("30 days", "40 days")
    assert doc.tables[1].cell(1, 1).text == venue.replacement
    for recorded in [VENUE, PAYMENT, "[jurisdiction] — Delaware (reviewer supplied)",
                     venue.revision.note, "Final review decision: Accepted", "Final review decision: Needs review",
                     "Draft venue", "Revised clause validation"]:
        assert recorded in paragraphs
    assert not app.exception
