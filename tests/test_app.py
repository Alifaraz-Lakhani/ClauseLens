from hashlib import sha256
from pathlib import Path

from streamlit.testing.v1 import AppTest

from clauselens import report
from clauselens.models import Clause, ClauseReview, Confidence, Finding, Run, Severity


def test_review_controls_and_filters_without_calling_groq():
    root = Path(__file__).resolve().parents[1]
    app = AppTest.from_file(str(root / "app.py"))
    app.run()
    app.radio[0].set_value("Use demo documents").run()
    files = ("vendor_agreement.txt", "procurement_playbook.txt")
    app.session_state["fingerprint"] = tuple(
        (name, sha256((root / "examples" / name).read_bytes()).digest()) for name in files
    )
    app.session_state["run"] = Run(
        contract_name=files[0], playbook_name=files[1], model="test",
        rules=[], reviews=[
            ClauseReview(
                clause=Clause(id="C01", number="1", text="1. Payment. The invoice is due in 15 days."),
                findings=[Finding(risk="Shorter payment period.", severity=Severity.HIGH, confidence=Confidence.VERIFIED, checks=[])],
                replacement="1. Payment. The invoice is due in 30 days.",
            ),
            ClauseReview(clause=Clause(id="C02", number="2", text="2. General. These terms apply.")),
        ],
    )
    app.run()
    assert not app.exception
    app.button(key="accept-0-C01").click().run()
    assert any("Accepted" in expander.label for expander in app.expander)
    app.selectbox[1].set_value("Accepted").run()
    assert [expander.label for expander in app.expander] == [
        "1. Payment. The invoice is due in 15 days.  ·  High  ·  Accepted",
    ]
    app.selectbox[0].set_value("Low").run()
    assert not app.expander
    assert any("No clauses match" in info.value for info in app.info)
    app.selectbox[0].set_value("All severities").run()
    app.button(key="reject-0-C01").click().run()
    app.selectbox[1].set_value("Rejected").run()
    assert len(app.expander) == 1 and "Rejected" in app.expander[0].label
    assert not app.exception


def test_report_generation_error_leaves_the_review_dashboard_available(monkeypatch):
    def fail_export(run):
        raise RuntimeError("simulated Word writer failure")

    monkeypatch.setattr(report, "render_report", fail_export)
    root = Path(__file__).resolve().parents[1]
    app = AppTest.from_file(str(root / "app.py"))
    app.run()
    app.radio[0].set_value("Use demo documents").run()
    files = ("vendor_agreement.txt", "procurement_playbook.txt")
    app.session_state["fingerprint"] = tuple(
        (name, sha256((root / "examples" / name).read_bytes()).digest()) for name in files
    )
    app.session_state["run"] = Run(
        contract_name=files[0], playbook_name=files[1], model="test", rules=[],
        reviews=[ClauseReview(clause=Clause(id="C01", number="1", text="1. Payment terms."))],
    )
    app.run()
    assert not app.exception
    assert any("Word report could not be generated" in warning.value for warning in app.warning)
    assert any("Payment terms" in expander.label for expander in app.expander)
