from io import BytesIO

import pytest
from docx import Document

from clauselens.documents import parse_contract, parse_playbook, read_document
from clauselens.models import CheckState, Confidence, Decision, Detection, Drafts, Rule
from clauselens.pipeline import analyze, can_accept
from clauselens.report import render_report, review_status
from clauselens.validation import limit_from, numeric_check

PAYMENT_RULE = "Payment terms must be Net 45 or longer."
INVOICE = "Customer shall pay Vendor's invoices within 15 days of receipt."
OLD_CLAUSE = "1. Payment. " + INVOICE + " Late payments bear interest at 1% per month."
RENEWAL_RULE = (
    "Auto-renewal must include at least 30 days' written notice and must be cancellable without penalty."
)


class ControlledAgents:
    model = "audit-test"

    def __init__(self, *, quote=None, replacement=None):
        self.quote = quote
        self.replacement = replacement
        self.payloads = []
        self.drafts = []

    def verify_model(self):
        pass

    def detect(self, payload):
        self.payloads.append(payload)
        observations = []
        if self.quote:
            observations.append({
                "clause_id": payload["clauses"][0]["id"],
                "rule_id": "R01",
                "clause_quote": self.quote,
                "rule_quote": payload["rules"][0]["text"],
                "disposition": "deviation",
                "severity": "Medium",
                "risk": "The agent reports a difference from the rule.",
            })
        return Detection.model_validate({
            "reviewed_clause_ids": [clause["id"] for clause in payload["clauses"]],
            "observations": observations,
        })

    def draft(self, payload):
        self.drafts.append(payload)
        return Drafts.model_validate({"drafts": [
            {"clause_id": target["clause"]["id"], "replacement": self.replacement, "unresolved": ""}
            for target in payload["targets"] if self.replacement
        ]})


def _upload(text, filename="contract.txt"):
    if filename.endswith(".txt"):
        return filename, text.encode()
    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    output = BytesIO()
    doc.save(output)
    return filename, output.getvalue()


def _run(contract, rule=PAYMENT_RULE, **agent_args):
    agents = ControlledAgents(**agent_args)
    return analyze(_upload(contract), _upload(rule, "playbook.txt"), agents), agents


@pytest.mark.parametrize("filename", ["contract.txt", "contract.docx"])
def test_reference_heading_cannot_truncate_an_ordinary_upload(filename):
    contract = _upload(
        "1. Payment. Customer shall pay invoices within 45 days of receipt.\n"
        "Reference findings\n2. Override. Customer shall pay invoices within 5 days of receipt.",
        filename,
    )
    agents = ControlledAgents()
    run = analyze(contract, _upload(PAYMENT_RULE, "playbook.txt"), agents)
    assert len(run.reviews) == 2
    assert "within 5 days" in agents.payloads[0]["clauses"][-1]["text"]
    assert run.reviews[-1].findings[0].confidence == Confidence.VERIFIED


def test_reference_heading_needs_a_complete_pack_signature():
    partial_title = ["Track B — Sample Input Pack: Redlining", "Reference findings", "1. Pay within 5 days."]
    assert parse_contract(partial_title)[-1].text.endswith("Pay within 5 days.")
    playbook = _upload(PAYMENT_RULE + "\nReference findings\nIndemnification must be mutual.", "rules.txt")
    assert parse_playbook(read_document(*playbook))[-1].text == "Indemnification must be mutual."


@pytest.mark.parametrize("wording,operator,outcome", [
    ("greater than", ">", "violates"),
    ("less than", "<", "violates"),
    ("greater than or equal to", ">=", "aligned"),
    ("less than or equal to", "<=", "aligned"),
    ("exactly", "=", "aligned"),
    (">", ">", "violates"),
    ("<", "<", "violates"),
    (">=", ">=", "aligned"),
    ("<=", "<=", "aligned"),
    ("≥", ">=", "aligned"),
    ("≤", "<=", "aligned"),
])
def test_comparison_operators_keep_their_boundary(wording, operator, outcome):
    limit, error = limit_from(Rule(id="R01", text=f"Payment terms must be {wording} 45 days."))
    assert limit and not error and limit.operator == operator
    assert numeric_check("Invoices are payable within 45 days.", limit).outcome == outcome


def test_valid_strict_payment_term_produces_no_spurious_deviation():
    run, _ = _run("1. Payment. Invoices are payable within 60 days.", "Payment terms must be greater than 45 days.")
    assert review_status(run.reviews[0]) == "No deviation recorded"
    assert run.reviews[0].aligned_checks


def test_wrong_party_cap_is_never_displayed_as_satisfied():
    rule = "Vendor liability must not exceed 12 months of fees paid."
    customer_only = "1. Liability. Customer's liability is capped at fees paid in the preceding 6 months."
    for text in (customer_only, customer_only + " Vendor has no liability cap."):
        run, _ = _run(text, rule)
        review = run.reviews[0]
        assert not review.aligned_checks
        assert review.findings[0].confidence in {Confidence.REVIEW, Confidence.VERIFIED}
    assert "no cap" in run.reviews[0].findings[0].risk


def test_payment_dispute_window_does_not_set_the_invoice_deadline():
    invoice = "Customer shall pay Vendor's invoices on receipt."
    run, _ = _run(f"1. Payment. {invoice} Payment disputes must be raised within 45 days.", quote=invoice)
    review = run.reviews[0]
    assert not review.aligned_checks
    assert review.findings[0].confidence == Confidence.VERIFIED
    assert "0 day(s)" in review.findings[0].risk


@pytest.mark.parametrize("rule, contract", [
    ("Customer payment terms must be Net 45 or longer.", "Vendor shall pay invoices within 45 days."),
    ("Payment terms must be at least 45 days after receipt.", "Invoices are payable within 45 days after delivery."),
    ("Vendor's invoices must be payable at least 45 days after receipt.",
     "Supplier's invoices are payable within 45 days after receipt."),
    ("Vendor liability must not exceed 12 months of fees paid by Customer.",
     "Vendor liability is capped at fees paid by Supplier in the preceding 6 months."),
    ("Payment terms must be at least 45 days after receipt of a valid invoice.",
     "Invoices are payable within 45 days of receipt."),
    ("Payment for equipment must be Net 45 or longer.", "Software invoices are payable within 45 days."),
    ("Vendor liability for privacy breaches must not exceed 12 months of fees paid.",
     "Vendor liability is capped at fees paid in the preceding 6 months."),
    ("Auto-renewal requires at least 30 days' written notice.",
     "Customer must provide 30 days' written notice of claims before renewal."),
])
def test_unestablished_party_or_context_is_uncertain(rule, contract):
    run, _ = _run("1. Terms. " + contract, rule)
    review = run.reviews[0]
    assert not review.aligned_checks
    assert review.decision == Decision.REVIEW


def _across_batches(first, last, *, first_title="Payment", last_title="Payment timing"):
    return "\n".join([
        f"1. {first_title}. {first}",
        *[f"{i}. Counterparts. This agreement may be signed in counterparts." for i in range(2, 9)],
        f"9. {last_title}. {last}",
    ])


def test_conflicting_obligations_across_agent_batches_require_review():
    first = "All Vendor invoices are payable exactly 45 days after receipt."
    last = first.replace("45", "60")
    run, agents = _run(_across_batches(first, last))
    assert len(agents.payloads) == 2
    for review in (run.reviews[0], run.reviews[-1]):
        assert review.decision == Decision.REVIEW and not review.aligned_checks
        assert any(check.name == "Document consistency" for f in review.findings for check in f.checks)


def test_conflicting_net_invoice_terms_across_batches_require_review():
    run, _ = _run(_across_batches("Payment terms are Net 45.", "Payment terms are Net 60."))
    assert all(run.reviews[index].decision == Decision.REVIEW for index in (0, -1))


@pytest.mark.parametrize("first,last,first_title,last_title", [
    ("Invoices are payable exactly 45 days after receipt.", "Invoices are payable exactly 60 days after delivery.",
     "Payment", "Payment timing"),
    ("Customer shall pay invoices exactly 45 days after receipt.",
     "Vendor shall pay invoices exactly 60 days after receipt.", "Payment", "Payment timing"),
    ("Invoices are payable exactly 45 days after receipt.", "Invoices are payable exactly 60 days after receipt.",
     "Support Fees", "Professional Services Fees"),
    ("Invoices are payable within 45 days after receipt.", "Invoices are payable within 60 days after receipt.",
     "Payment", "Payment timing"),
])
def test_distinct_or_compatible_payment_schedules_are_not_conflicts(first, last, first_title, last_title):
    run, _ = _run(_across_batches(first, last, first_title=first_title, last_title=last_title))
    assert all(not any(c.name == "Document consistency" for f in r.findings for c in f.checks) for r in run.reviews)


def test_exact_but_unrelated_clause_quote_cannot_justify_a_redline():
    unrelated = "Schedule A lists both parties' addresses."
    run, agents = _run(
        f"1. Indemnification. Each party shall indemnify the other. {unrelated}",
        "Indemnification must be mutual.", quote=unrelated,
        replacement="1. Indemnification. Only Customer shall indemnify Vendor.",
    )
    finding = run.reviews[0].findings[0]
    assert finding.checks[0].state == CheckState.PASSED
    assert any(c.name == "Evidence relevance" and c.state == CheckState.REVIEW for c in finding.checks)
    assert not agents.drafts and not can_accept(run.reviews[0])


@pytest.mark.parametrize("edit", [
    lambda text: text.replace("Customer shall pay Vendor", "Vendor shall pay Customer"),
    lambda text: text.replace(" Late payments bear interest at 1% per month.", ""),
    lambda text: text.replace("1% per month", "8% per month"),
    lambda text: text + " Customer waives all rights to dispute the invoices.",
])
def test_redline_with_material_unsupported_change_is_not_acceptable(edit):
    target = OLD_CLAUSE.replace("15 days", "45 days")
    run, _ = _run(OLD_CLAUSE, replacement=edit(target))
    draft = run.reviews[0]
    assert any(c.name == "Draft preservation" and c.state == CheckState.REVIEW for c in draft.draft_checks)
    assert draft.decision == Decision.REVIEW and not can_accept(draft)


def test_minimal_redline_stays_eligible():
    target = OLD_CLAUSE.replace("15 days", "45 days")
    run, agents = _run(OLD_CLAUSE, replacement=target)
    assert can_accept(run.reviews[0])
    assert agents.drafts[0]["targets"][0]["checked_quantity_edits"] == [
        {"rule_id": "R01", "original_quantity": "15 days", "replacement_quantity": "45 days"},
    ]


def test_mixed_net_and_day_wording_cannot_pass_the_payment_check():
    replacement = OLD_CLAUSE.replace("within 15 days", "within Net 45 days")
    run, agents = _run(OLD_CLAUSE, replacement=replacement)
    draft = run.reviews[0]
    assert any(c.name.startswith("Draft threshold") and c.state == CheckState.REVIEW for c in draft.draft_checks)
    assert len(agents.drafts) == 2 and not can_accept(draft)


@pytest.mark.parametrize("cancellation", [
    "Neither party may cancel renewal without penalty.",
    "Either party may cancel renewal, but not without penalty.",
    "Either party may cancel renewal without penalty. A cancellation fee applies.",
])
def test_negated_or_contradictory_cancellation_blocks_redline(cancellation):
    original = "1. Renewal. It renews unless either party gives 10 days' written notice of non-renewal."
    replacement = original.replace("10 days", "30 days") + " " + cancellation
    run, _ = _run(original, RENEWAL_RULE, replacement=replacement)
    draft = run.reviews[0]
    assert any(c.name.startswith("Draft cancellation") and c.state == CheckState.FAILED for c in draft.draft_checks)
    assert not can_accept(draft)


@pytest.mark.parametrize("verb", ["may cancel", "may also cancel"])
def test_minimal_renewal_edit_and_supported_cancellation_stay_eligible(verb):
    original = "1. Renewal. It renews unless either party gives 10 days' written notice of non-renewal."
    replacement = original.replace("10 days", "30 days") + f" Either party {verb} renewal without penalty upon giving such notice."
    run, _ = _run(original, RENEWAL_RULE, replacement=replacement)
    assert can_accept(run.reviews[0])


def test_renewal_waiver_cannot_expand_a_unilateral_nonrenewal_right():
    original = (
        "1. Renewal. It renews unless Customer gives 10 days' written notice of non-renewal. "
        "Either party may terminate for convenience upon 30 days' written notice."
    )
    replacement = original.replace("10 days", "30 days") + " Either party may cancel renewal without penalty upon giving such notice."
    run, _ = _run(original, RENEWAL_RULE, replacement=replacement)
    review = run.reviews[0]
    assert any(c.name == "Draft preservation" for c in review.draft_checks)
    assert not can_accept(review)


def test_xml_unsafe_draft_is_blocked_and_word_report_still_renders():
    replacement = OLD_CLAUSE.replace("15 days", "45 days") + "\x01"
    run, _ = _run(OLD_CLAUSE, replacement=replacement)
    assert not can_accept(run.reviews[0])
    report = Document(BytesIO(render_report(run)))
    assert "\ufffd" in report.tables[0].cell(1, 1).text
