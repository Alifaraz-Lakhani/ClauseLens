from io import BytesIO

import pytest
from docx import Document

from clauselens.documents import DocumentError, parse_contract, parse_playbook, read_document


def test_real_docx_pack_extraction_ignores_reference_and_formatting():
    doc = Document()
    doc.add_heading("Track B — Sample Input Pack: Redlining")
    doc.add_heading("2. Standard contract playbook")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Rule"
    table.cell(0, 1).text = "Why it matters"
    table.cell(1, 0).text = "Payment must be Net 60."
    table.cell(1, 1).text = "Internal rationale"
    doc.add_heading("3. Sample counterparty-proposed contract")
    p = doc.add_paragraph("1. Payment. Customer pays within 15 days.")
    p.runs[0].bold = True
    doc.add_paragraph("1.1. Invoice requirements.")
    doc.add_heading("4. What your agent should catch (for your own reference)")
    doc.add_paragraph("1. Private expected findings.")
    stream = BytesIO()
    doc.save(stream)

    lines = read_document("input.DOCX", stream.getvalue())
    assert [clause.number for clause in parse_contract(lines)] == ["1", "1.1"]
    assert [rule.text for rule in parse_playbook(lines)] == ["Payment must be Net 60."]
    assert "Private" not in str(parse_contract(lines) + parse_playbook(lines))


@pytest.mark.parametrize("filename,data", [
    ("contract.docx", b"not a word document"),
    ("contract.txt", b"\x00a\x0c"),
    ("contract.txt", b" \r\n"),
    ("contract.pdf", b"unknown"),
])
def test_invalid_inputs_are_reported(filename, data):
    with pytest.raises(DocumentError):
        read_document(filename, data)


def test_unformatted_and_numbered_txt():
    assert [clause.text for clause in parse_contract(["Payment", "Governing Law"])] == ["Payment", "Governing Law"]
    assert parse_contract(["Intro", "Page 1", "1. Payment", "Due in 15 days"])[1].text.endswith("Due in 15 days")
    assert len(parse_playbook(["Escalation rules", "- Use appropriate insurance.", "- Mutual indemnification."])) == 2


def test_txt_playbook_ignores_rationale_lines():
    data = (
        b"1. Payment must be Net 60.\n"
        b"Rationale: Align payment with the billing cycle.\n"
        b"2. Indemnification must be mutual.\n"
        b"  rationale: Both parties share responsibility.\n"
    )
    rules = parse_playbook(read_document("playbook.txt", data))

    assert [(rule.id, rule.text) for rule in rules] == [
        ("R01", "Payment must be Net 60."),
        ("R02", "Indemnification must be mutual."),
    ]
