import pytest

from clauselens.models import CheckState, Rule
from clauselens.validation import applicability, check_replacement, limit_from, numeric_check
from clauselens.models import Clause


@pytest.mark.parametrize("rule,clause,outcome", [
    ("Liability must not exceed 12 months of fees paid.",
     "Vendor's total liability shall not exceed fees paid in the three (3) months preceding the claim.", "aligned"),
    ("Liability must not exceed 12 months of fees paid.",
     "Vendor's liability is capped at fees paid in the 2 years preceding the claim.", "violates"),
    ("Liability must not exceed 12 months of fees paid.",
     "Vendor's liability is capped at fees paid in the three (12) months preceding the claim.", "unclear"),
    ("Payment terms should be Net 30 or longer.",
     "Customer shall pay invoices within 15 days of receipt. Late interest is 1% per month.", "violates"),
    ("Payment terms must be Net 30 or longer.",
     "Invoices are payable within thirty (30) days.", "aligned"),
    ("Payment terms must be Net 20 or longer.",
     "Invoices are payable within twenty-five days.", "aligned"),
    ("Payment terms must be Net 90 or longer.",
     "Invoices are payable within one hundred and thirty days.", "aligned"),
    ("Payment terms must be Net 30 or longer.",
     "Invoices are payable within 25 business days.", "unclear"),
    ("Termination for convenience requires at least 30 days' written notice.",
     "Either party may terminate for convenience on 7 days' written notice.", "violates"),
    ("Termination for convenience requires at least 30 days' written notice.",
     "Either party may terminate for cause on 7 days' written notice.", "unclear"),
    ("Auto-renewal requires at least 30 days' written notice.",
     "It renews for 30 days unless either party provides written notice of non-renewal at least 10 days before expiry.", "violates"),
])
def test_numeric_polarity_context_and_units(rule, clause, outcome):
    limit, ambiguity = limit_from(Rule(id="R01", text=rule))
    assert limit is not None, ambiguity
    assert numeric_check(clause, limit).outcome == outcome


def test_conditional_rule_is_not_verified():
    limit, ambiguity = limit_from(Rule(id="R01", text="Payment terms must be Net 30 or longer unless exempted."))
    assert limit is None and ambiguity


def test_regression_check_catches_changes_to_previously_aligned_thresholds():
    rule = Rule(id="R01", text="Payment terms must be Net 30 or longer.")
    original = Clause(id="C01", number="1", text="1. Payment. Invoices are payable within 30 days.")
    checks = check_replacement(original, "1. Payment. Invoices are payable within 10 days.", [rule], set())
    assert checks[0].state == CheckState.FAILED


def test_indemnity_losses_are_not_a_liability_cap():
    rule = Rule(id="R01", text="Liability must not exceed 12 months of fees paid.")
    state, _ = applicability("Customer shall indemnify Vendor against claims and liabilities.", rule)
    assert state == CheckState.FAILED


def test_numeric_renewal_fix_still_requires_penalty_free_cancellation():
    rule = Rule(id="R01", text="Auto-renewal must include at least 30 days' written notice and must be cancellable without penalty.")
    original = Clause(
        id="C01", number="1",
        text="The term renews automatically unless either party gives written notice of non-renewal at least 10 days before expiry.",
    )
    notice_only = original.text.replace("10 days", "30 days")
    checks = check_replacement(original, notice_only, [rule], {"R01"})
    assert [check.state for check in checks] == [CheckState.REVIEW, CheckState.PASSED]
    complete = notice_only + " Either party may cancel renewal without penalty."
    assert all(check.state == CheckState.PASSED for check in check_replacement(original, complete, [rule], {"R01"}))


def test_open_venue_requires_human_selection():
    rule = Rule(id="R01", text="Governing law and jurisdiction must be mutually neutral or Customer-favorable.")
    original = Clause(id="C01", number="1", text="The agreement is governed by the laws of Vendor's home jurisdiction.")
    checks = check_replacement(original, "The agreement is governed by Delaware law.", [rule], {"R01"})
    assert any(check.name == "Draft venue · R01" and check.state == CheckState.REVIEW for check in checks)
