from io import BytesIO

from docx import Document

from clauselens.agents import AgentError
from clauselens.models import CheckState, Confidence, Decision, Detection, Drafts, Severity
from clauselens.pipeline import analyze, can_accept
from clauselens.report import render_report

PAYMENT = "1. Payment. Customer shall pay outstanding invoices within 15 days of receipt."
RULE = "Payment terms must be Net 30 or longer."
REPLACEMENT = PAYMENT.replace("15 days", "30 days")
CONTRACT = (
    "contract.txt",
    (f"Track B — Sample Input Pack: Redlining\n2. Standard contract playbook\n{RULE}\n"
     f"3. Sample counterparty-proposed contract\n{PAYMENT}\n"
     "4. Reference findings\nSecret expected result.").encode(),
)
PLAYBOOK = ("playbook.txt", RULE.encode())


class TestAgents:
    __test__ = False
    model = "test-model"

    def __init__(self, *, quote=None, replacement=REPLACEMENT, failure=None, disposition="deviation"):
        self.calls = []
        self.quote = quote or PAYMENT
        self.replacement = replacement
        self.failure = failure
        self.disposition = disposition

    def verify_model(self):
        self.calls.append("verify")
        if self.failure == "verify":
            raise AgentError("Model unavailable.")

    def detect(self, payload):
        self.calls.append("detect")
        assert "Secret expected result" not in str(payload)
        if self.failure == "detect":
            raise AgentError("Groq returned incomplete or invalid structured JSON after a retry.")
        if self.failure == "omitted":
            return Detection(reviewed_clause_ids=[], observations=[])
        return Detection.model_validate({
            "reviewed_clause_ids": ["C01"],
            "observations": [{
                "clause_id": "C01", "rule_id": "R01", "clause_quote": self.quote, "rule_quote": RULE,
                "disposition": self.disposition, "severity": "Medium", "risk": "Earlier cash outflow.",
            }],
        })

    def draft(self, payload):
        self.calls.append("draft")
        if self.failure == "draft":
            raise AgentError("Groq rate limit reached.")
        assert payload["targets"][0]["validated_issues"][0]["confidence"] == Confidence.VERIFIED
        return Drafts.model_validate({
            "drafts": [{"clause_id": "C01", "replacement": self.replacement, "unresolved": ""}],
        })


def test_multistage_end_to_end_and_export():
    agents = TestAgents()
    stages = []
    run = analyze(CONTRACT, PLAYBOOK, agents, notify=stages.append)
    assert agents.calls == ["verify", "detect", "draft"]
    assert [stage.label for stage in stages] == [stage.label for stage in run.stages]
    review = run.reviews[0]
    assert review.findings[0].confidence == Confidence.VERIFIED
    assert review.findings[0].severity == Severity.MEDIUM
    assert review.replacement == REPLACEMENT and can_accept(review)
    assert review.decision == Decision.PENDING
    review.decision = Decision.ACCEPTED
    report = Document(BytesIO(render_report(run)))
    assert any("Accepted" in paragraph.text for paragraph in report.paragraphs)
    assert report.tables[0].cell(1, 0).text == PAYMENT
    assert report.tables[0].cell(1, 1).text == REPLACEMENT


def test_invalid_evidence_blocks_drafting():
    agents = TestAgents(quote="Payment within 9 days.")
    review = analyze(CONTRACT, PLAYBOOK, agents).reviews[0]
    assert review.decision == Decision.REVIEW
    assert review.findings[0].checks[0].state == CheckState.FAILED
    assert review.findings[0].clause_quote != agents.quote
    assert agents.calls == ["verify", "detect"]


def test_model_and_arithmetic_conflict_blocks_drafting():
    agents = TestAgents(disposition="aligned")
    review = analyze(CONTRACT, PLAYBOOK, agents).reviews[0]
    assert review.decision == Decision.REVIEW
    assert any(check.name == "Consistency" for check in review.findings[0].checks)
    assert not can_accept(review)


def test_failed_or_missing_detection_never_looks_approved():
    for failure in ("verify", "detect", "omitted"):
        agents = TestAgents(failure=failure)
        run = analyze(CONTRACT, PLAYBOOK, agents)
        assert run.reviews[0].decision == Decision.REVIEW
        assert not can_accept(run.reviews[0])
        assert "draft" not in agents.calls


def test_draft_rate_limit_preserves_finding_and_review_status():
    run = analyze(CONTRACT, PLAYBOOK, TestAgents(failure="draft"))
    assert "rate limit" in run.errors[0]
    assert run.reviews[0].findings[0].confidence == Confidence.VERIFIED
    assert run.reviews[0].decision == Decision.REVIEW
    assert not can_accept(run.reviews[0])


def test_bad_replacement_is_blocked():
    run = analyze(CONTRACT, PLAYBOOK, TestAgents(replacement=PAYMENT.replace("15 days", "20 days")))
    assert run.reviews[0].draft_checks[0].state == CheckState.FAILED
    assert run.reviews[0].decision == Decision.REVIEW
    assert not can_accept(run.reviews[0])


def test_draft_repair_uses_local_feedback_and_revalidates():
    class RepairAgents(TestAgents):
        def draft(self, payload):
            target = payload["targets"][0]
            if "validation_feedback" in target:
                assert target["previous_draft"] == PAYMENT.replace("15 days", "20 days")
                assert target["validation_feedback"][0]["name"] == "Draft threshold · R01"
                self.replacement = REPLACEMENT
            return super().draft(payload)

    agents = RepairAgents(replacement=PAYMENT.replace("15 days", "20 days"))
    run = analyze(CONTRACT, PLAYBOOK, agents)
    assert agents.calls == ["verify", "detect", "draft", "draft"]
    assert can_accept(run.reviews[0])
    assert run.reviews[0].replacement == REPLACEMENT
    assert any(stage.label == "Agent 2 · repair checked drafts" for stage in run.stages)


def test_missing_playbook_topic_surfaces_document_level_review():
    run = analyze(CONTRACT, ("playbook.txt", f"{RULE}\nInsurance must be adequate.".encode()), TestAgents())
    assert [finding.rule_id for finding in run.coverage] == ["R02"]
