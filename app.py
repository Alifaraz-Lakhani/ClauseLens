from difflib import SequenceMatcher
from hashlib import sha256
from html import escape
from pathlib import Path
import re

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from clauselens.agents import AgentError, GroqAgents, configuration
from clauselens.documents import DocumentError
from clauselens.models import Check, CheckState, Confidence, Decision, Run, Severity, Stage
from clauselens.pipeline import PLACEHOLDER, analyze, can_accept, revise_clause
from clauselens.report import render_report, review_status

APP_DIR = Path(__file__).resolve().parent
EXAMPLES = APP_DIR / "examples"
SEVERITIES = [Severity.HIGH, Severity.MEDIUM, Severity.LOW, Severity.UNASSESSED]
STATUS_MARKS = {"Complete": "✓", "Attention": "!", "Skipped": "–"}
CHECK_MARKS = {CheckState.PASSED: "✓", CheckState.FAILED: "✕", CheckState.REVIEW: "!"}

st.set_page_config(
    page_title="ClauseLens | Contract Review",
    page_icon=str(APP_DIR / "assets" / "favicon.png"),
    layout="wide",
)
st.markdown(
    """
    <style>
    .stMainBlockContainer { padding-top: 2.5rem; max-width: 1240px; }
    [data-testid="stSidebar"] { border-right: 1px solid #d9e5e2; }
    [data-testid="stMetric"] { background: #fff; border: 1px solid #d9e5e2;
       border-radius: 10px; padding: .75rem 1rem; }
    [data-testid="stMetricValue"] { font-size: 1.9rem; font-weight: 650; }
    .cl-hero { background: linear-gradient(116deg,#112d2a,#175b50); color: #fff;
       border-radius: 14px; padding: 1.7rem 2.05rem; margin-bottom: 1.15rem; }
    .cl-hero h1 { color: #fff; margin: 0; padding: 0; font-size: 2.25rem; letter-spacing: -.035em; }
    .cl-hero p { color: #d3ebe6; margin: .45rem 0 0; }
    .cl-copy { white-space: pre-wrap; overflow-wrap: anywhere; margin: 0; background: #fff;
       border: 1px solid #d9e5e2; border-radius: 8px; padding: .8rem; font-size: .92rem; line-height: 1.6; }
    .cl-copy del { text-decoration: line-through; color: #8c322e; background: #fae5e2; }
    .cl-copy ins { text-decoration: none; color: #14513c; background: #d7efe5; }
    .cl-check { margin: 0 0 .32rem; font-size: .9rem; overflow-wrap: anywhere; }
    </style>
    <div class="cl-hero"><h1>ClauseLens</h1>
    <p>Review counterparty contracts against your negotiation playbook.</p></div>
    """,
    unsafe_allow_html=True,
)


def _source(upload):
    return (upload.name, upload.getvalue()) if upload else None


def _example(filename):
    return filename, (EXAMPLES / filename).read_bytes()


def _fingerprint(*sources):
    return tuple((name, sha256(data).digest()) for name, data in sources)


def _severity(review):
    values = {finding.severity for finding in review.findings}
    return next((item for item in SEVERITIES if item in values), Severity.UNASSESSED)


def _check(check: Check):
    st.markdown(
        f'<p class="cl-check"><strong>{CHECK_MARKS[check.state]} {escape(check.name)} · '
        f'{escape(check.state)}</strong> — {escape(check.detail)}</p>',
        unsafe_allow_html=True,
    )


def _clause_text(text, prefix=""):
    content = f"{prefix}{escape(text)}"
    st.markdown(f'<p class="cl-copy">{content}</p>', unsafe_allow_html=True)


def _comparisons(original, proposed):
    if not proposed:
        return escape(original), "No replacement available."
    left = re.findall(r"\s+|\w+|[^\w\s]", original)
    right = re.findall(r"\s+|\w+|[^\w\s]", proposed)
    before, after = [], []
    for op, i, j, k, m in SequenceMatcher(None, left, right).get_opcodes():
        previous = escape("".join(left[i:j]))
        replacement = escape("".join(right[k:m]))
        before.append(f"<del>{previous}</del>" if previous and op in {"delete", "replace"} else previous)
        after.append(f"<ins>{replacement}</ins>" if replacement and op in {"insert", "replace"} else replacement)
    return "".join(before), "".join(after)


def _change_decision(run: Run, clause_id: str, decision: Decision):
    review = next(item for item in run.reviews if item.clause.id == clause_id)
    if decision != Decision.ACCEPTED or can_accept(review):
        review.decision = decision


def _slot_key(key, label):
    return f"input-{key}-{sha256(label.encode()).hexdigest()}"


def _commit_edit(run, clause_id, key):
    template = st.session_state.get(f"language-{key}")
    if template is None:
        st.warning("Open the replacement editor and try applying your edit again.")
        return
    inputs = {
        label: st.session_state.get(_slot_key(key, label), "")
        for label in PLACEHOLDER.findall(template)
    }
    revise_clause(run, clause_id, template, inputs, st.session_state.get(f"basis-{key}", ""))


def _editor(run, review, key):
    if not st.checkbox("Edit replacement", key=f"edit-{key}"):
        return
    revision = review.revision
    callback = dict(on_change=_commit_edit, args=(run, review.clause.id, key))
    template = st.text_area(
        "Replacement language", value=revision.template if revision else review.replacement,
        key=f"language-{key}", max_chars=9000, height=140,
        help="Changes update the redline and rerun validation. A change resets the previous decision.", **callback,
    )
    for label in dict.fromkeys(PLACEHOLDER.findall(template)):
        st.text(f"Value for [{label}]")
        st.text_input(
            "Reviewer-provided value", value=revision.inputs.get(label, "") if revision else "",
            key=_slot_key(key, label), max_chars=500, label_visibility="collapsed", **callback,
        )
    st.text_area(
        "Reviewer-provided context", value=revision.note if revision else "", key=f"basis-{key}",
        help="Record the missing information and how you confirmed it against the playbook.",
        max_chars=1500, **callback,
    )
    st.button("Apply to redline", key=f"apply-{key}", on_click=_commit_edit, args=(run, review.clause.id, key))
    st.caption("The redline compares the replacement with the original contract. Reviewer context appears in the Word report.")


def _results(run):
    finding_reviews = [review for review in run.reviews if review.findings]
    needs_review = sum(review.decision == Decision.REVIEW for review in run.reviews) + len(run.coverage)
    cards = st.columns(4)
    cards[0].metric("Contract sections", len(run.reviews))
    cards[1].metric("Sections flagged", len(finding_reviews))
    cards[2].metric("High-risk sections", sum(_severity(review) == Severity.HIGH for review in finding_reviews))
    cards[3].metric("Needs human review", needs_review)

    state = "error" if any(stage.state == "Attention" for stage in run.stages) else "complete"
    with st.status("Processing record", state=state, expanded=False):
        for stage in run.stages:
            st.text(f"{STATUS_MARKS[stage.state]}  {stage.label} · {stage.state}\n    {stage.detail}")
    for error in run.errors:
        st.warning(error)
    if run.coverage:
        with st.expander(f"Playbook coverage questions ({len(run.coverage)})"):
            for finding in run.coverage:
                st.text(f"{finding.rule_id} · {finding.rule_quote}")
                _check(finding.checks[0])

    heading, download = st.columns([3, 1], vertical_alignment="center")
    heading.subheader("Clause review")
    try:
        report = render_report(run)
    except Exception:
        download.warning("The Word report could not be generated. Review results are still available below.")
    else:
        download.download_button(
            "Download DOCX report", data=report, file_name="ClauseLens-review.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            use_container_width=True, on_click="ignore",
        )
    left, right = st.columns(2)
    severity = left.selectbox("Severity", ["All severities", *[item.value for item in SEVERITIES]])
    status = right.selectbox("Review status", [
        "All statuses", *[item.value for item in Decision], "No deviation recorded",
    ])
    visible = [
        review for review in run.reviews
        if (severity == "All severities" or _severity(review) == severity)
        and (status == "All statuses" or review_status(review) == status)
    ]
    if not visible:
        st.info("No clauses match these filters.")
    expanded_review = next((review for review in visible if review.findings), visible[0] if visible else None)
    for review in visible:
        clause = review.clause
        first_line = clause.text.splitlines()[0]
        label = first_line if len(first_line) <= 74 else first_line[:73] + "…"
        label = re.sub(r"([\\\[\]()*_~\x60])", r"\\\1", label)
        with st.expander(
            f"{label}  ·  {_severity(review).value}  ·  {review_status(review)}",
            expanded=review is expanded_review,
        ):
            previous, replacement = _comparisons(clause.text, review.replacement)
            original_col, proposed_col = st.columns(2)
            with original_col:
                st.markdown("**Original language**")
                st.markdown(f'<p class="cl-copy">{previous}</p>', unsafe_allow_html=True)
            with proposed_col:
                st.markdown("**Reviewer revision**" if review.revision else "**AI-proposed language**")
                st.markdown(f'<p class="cl-copy">{replacement}</p>', unsafe_allow_html=True)
            key = f"{st.session_state.get('run_number', 0)}-{clause.id}"
            if review.revision:
                st.markdown("**Original AI proposal**")
                _clause_text(review.revision.ai_language)
                if review.revision.note:
                    st.text(f"Reviewer context · {review.revision.note}")
                for check in review.revision.ai_checks:
                    if check.name == "Drafting context":
                        st.text(f"Original AI question · {check.detail}")
            if review.replacement or review.revision:
                _editor(run, review, key)
            if review.findings:
                st.markdown("**Evidence and validation**")
            for finding in review.findings:
                st.text(f"{finding.rule_id or 'Review item'} · {finding.severity.value} risk · {finding.confidence.value}")
                _clause_text(finding.risk)
                if finding.clause_quote:
                    _clause_text(finding.clause_quote, "<strong>Contract</strong> · ")
                if finding.rule_quote:
                    _clause_text(finding.rule_quote, "<strong>Playbook</strong> · ")
                for check in finding.checks:
                    _check(check)
                st.markdown("")
            for check in review.aligned_checks:
                _check(check)
            if review.draft_checks:
                st.markdown("**Revised clause validation**" if review.revision else "**Replacement validation**")
                for check in review.draft_checks:
                    _check(check)
                if review.revision and not can_accept(review):
                    st.caption("Needs human review. Acceptance is blocked until the revised clause clears the checks above.")
            if review.replacement:
                accept, reject, queue, _ = st.columns([1, 1, 1.4, 2])
                accept.button(
                    "Accept", key=f"accept-{key}", disabled=not can_accept(review) or review.decision == Decision.ACCEPTED,
                    type="primary", on_click=_change_decision, args=(run, clause.id, Decision.ACCEPTED),
                )
                reject.button(
                    "Reject", key=f"reject-{key}", disabled=review.decision == Decision.REJECTED,
                    on_click=_change_decision, args=(run, clause.id, Decision.REJECTED),
                )
                queue.button(
                    "Needs review", key=f"review-{key}", disabled=review.decision == Decision.REVIEW,
                    on_click=_change_decision, args=(run, clause.id, Decision.REVIEW),
                )


with st.sidebar:
    st.header("Review inputs")
    mode = st.radio("Source", ["Upload documents", "Use demo documents"])
    if mode == "Upload documents":
        contract = _source(st.file_uploader("Counterparty contract", type=["docx", "txt"]))
        playbook = _source(st.file_uploader("Contract playbook", type=["docx", "txt"]))
    else:
        contract = _example("vendor_agreement.txt")
        playbook = _example("procurement_playbook.txt")
        st.caption("Vendor Services Agreement + Procurement Playbook")
    try:
        api_key, model = configuration(st.secrets.to_dict())
    except StreamlitSecretNotFoundError:
        api_key, model = configuration()
    st.caption(f"Groq model · {model}")
    if not api_key:
        st.info("Set GROQ_API_KEY in .env or Streamlit secrets to enable analysis.")
    start = st.button("Run review", type="primary", use_container_width=True, disabled=not (contract and playbook and api_key))
    st.caption("Review sends contract and playbook text to Groq. Use sample data for the demo.")

fingerprint = _fingerprint(contract, playbook) if contract and playbook else None
if start:
    st.session_state.pop("run", None)
    with st.status("Review in progress", expanded=True) as progress:
        def _show(stage: Stage):
            st.text(f"{STATUS_MARKS[stage.state]}  {stage.label} · {stage.state}\n    {stage.detail}")

        try:
            run = analyze(contract, playbook, GroqAgents(api_key, model), notify=_show)
        except (DocumentError, AgentError) as exc:
            progress.update(label="Review could not start", state="error")
            st.error(str(exc))
        else:
            st.session_state.run = run
            st.session_state.fingerprint = fingerprint
            st.session_state.run_number = st.session_state.get("run_number", 0) + 1
            progress.update(label="Review processed", state="complete", expanded=False)
    if "run" in st.session_state:
        st.rerun()
elif "run" in st.session_state and st.session_state.get("fingerprint") == fingerprint:
    _results(st.session_state.run)
else:
    with st.container(border=True):
        st.subheader("Start a contract review")
        st.write("Add a DOCX or TXT contract and a separate playbook, then run the review.")
        st.caption("Use one rule per line, a bulleted list, or a DOCX table headed Rule.")
