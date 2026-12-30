# ClauseLens

**A playbook-driven contract redlining workspace for procurement teams.**

ClauseLens compares a counterparty agreement with your negotiation playbook. It shows why a clause was flagged, cites the source language, and proposes an edit you can review side by side with the original. Reviewers can revise a proposal, fill in missing terms, and record their decision in a Word report.

Built for the Zycus Product Management internship assignment, Track B.

[Quick start](#quick-start) · [Demo walkthrough](#demo-walkthrough) · [Architecture](#architecture) · [Deploy](#deploy-to-streamlit-community-cloud)

## Quick start

Use Python 3.12 or newer and a Groq API key. From the repository root, create a virtual environment and install the dependencies.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

**macOS and Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

If you already have an `.env` file, edit it directly and skip the copy command. Set `GROQ_API_KEY` to your key. `GROQ_MODEL` defaults to `openai/gpt-oss-20b`. ClauseLens checks that the configured model is available to your key before sending document text for analysis. For an alternative model, choose an active Groq chat model with JSON Object Mode. [Groq model card](https://console.groq.com/docs/model/openai/gpt-oss-20b)

Start the app with the command for your platform.

```text
Windows       .\.venv\Scripts\python.exe -m streamlit run app.py
macOS/Linux   .venv/bin/python -m streamlit run app.py
```

Open [localhost:8501](http://localhost:8501), select **Use demo documents**, and click **Run review**. You can also upload separate DOCX or TXT files for the contract and playbook. Number the contract clauses where possible. Put each playbook rule on its own line, in a bulleted list, or in the first column of a DOCX rules table.

## Demo walkthrough

The built-in [vendor agreement](examples/vendor_agreement.txt) and [procurement playbook](examples/procurement_playbook.txt) are synthetic and included in the repository.

| Show | What to look for |
| --- | --- |
| **Processing record** | Clause extraction, deviation detection, local validation, drafting, and the final draft checks appear as separate stages. |
| **Term and termination** | The contract gives 7 days’ notice for termination and 10 days for non-renewal. The playbook requires at least 30 days for each and penalty-free cancellation of renewal. The findings come together in one replacement clause. |
| **Payment** | The 15-day deadline falls short of the Net 30 minimum and triggers the playbook’s escalation flag. In a payment proposal, use **Edit replacement** and **Apply to redline** to see how a 20-day draft fails validation and how a 45-day draft can pass the threshold check. Show that updating a previously accepted draft clears its decision. |
| **Limitation of liability** | The original three-month cap is within the twelve-month maximum on the stated fees-paid basis. Open the clause to see the comparison. |
| **Governing law** | The playbook calls for a neutral or customer-favorable venue. A reviewer can enter the selected venue in the replacement or fill a bracketed placeholder if present, then record the basis in **Reviewer-provided context**. The venue judgment stays in **Needs review**. |
| **Decision and export** | Accept an eligible draft, then download the DOCX. Show the original text, cited evidence, original AI proposal, any reviewer revision and notes, validation results, and recorded decision. |

Live proposals can vary. The source obligations and local threshold checks are the anchors for the demo. If you have the original Track B sample pack, upload the same DOCX in both slots. ClauseLens extracts the relevant section for each input and excludes reference findings from recognized packs.

## Architecture

Both agents use the same configured Groq model through separate calls with different prompts and response schemas. Python orchestrates the handoff and runs the checks that determine whether an edit can be accepted.

```mermaid
flowchart TD
    A["Contract and playbook uploads"] --> B["Parse clauses and rules"]
    B --> C["Agent 1 · Detect deviations and cite sources"]
    C --> D["Local checks · Evidence, obligation scope, thresholds, consistency"]
    D --> E["Agent 2 · Draft eligible replacements"]
    D --> F["Surface findings and coverage gaps for review"]
    E --> G["Local draft checks · Thresholds and preservation"]
    G --> H["Streamlit · Compare, edit, accept, reject, or queue"]
    F --> H
    H -->|"Reviewer applies an edit"| G
    H --> I["DOCX review report"]
```

1. **Extract source text.** The parser keeps source numbering where available and assigns stable clause and rule IDs within a run. Uploaded text is supplied to the agents as untrusted data.
2. **Find deviations.** Agent 1 reviews clauses in batches and returns a disposition, exact quotations, risk explanation, and business-impact severity. Pydantic validates the response before the application uses it.
3. **Validate the findings.** Python checks quote existence and relevance, rule scope, parties, timing, and supported numeric thresholds. It also looks for incompatible timing terms across the document and flags rules whose coverage could not be established.
4. **Draft and check replacements.** Agent 2 receives findings eligible for drafting. Local checks verify supported terms and look for changes to unrelated language or party roles. Eligible validation failures can trigger one repair pass.
5. **Record the human decision.** Applying an edit updates the redline and reruns checks against the original contract and playbook. Wording changes reset the prior decision. The report keeps the AI proposal, reviewer revision, and reviewer-provided facts distinct.

### How to read the results

| Label | Meaning |
| --- | --- |
| **Severity** | Potential business impact of the finding. |
| **Deterministically verified** | A supported local check independently established the deviation. |
| **Evidence supported** | Source quotations and recognized rule scope support the finding. Interpretation still requires judgment. |
| **Needs verification** | Evidence, scope, or coverage is incomplete, ambiguous, or inconsistent. |
| **No deviation recorded** | The run recorded no finding for that clause. It is a reporting status. |

Acceptance belongs to the reviewer. A failed deterministic check blocks acceptance. Reviewer notes document judgment, and the app keeps unresolved qualitative terms or external approval questions in human review.

### Stack and repository

| Used | Role |
| --- | --- |
| Python and Streamlit | Pipeline, dashboard, and review session |
| Groq Python SDK | Detection and drafting calls |
| Pydantic | Structured agent responses and review state |
| python-docx | DOCX input parsing and Word review reports |
| python-dotenv | Local environment configuration |
| pytest and Streamlit AppTest | Pipeline, regression, and UI workflow tests |

| Path | Responsibility |
| --- | --- |
| [`app.py`](app.py) | Uploads, review dashboard, redline editor, and download |
| [`documents.py`](clauselens/documents.py) | Document extraction and clause and playbook parsing |
| [`agents.py`](clauselens/agents.py) and [`models.py`](clauselens/models.py) | Groq adapter and typed data models |
| [`pipeline.py`](clauselens/pipeline.py) | Stage orchestration, validation handoff, and reviewer revisions |
| [`validation.py`](clauselens/validation.py) and [`obligations.py`](clauselens/obligations.py) | Evidence, numeric, consistency, and preservation checks |
| [`report.py`](clauselens/report.py) | Word report generation |
| [`tests/`](tests/) | Unit, adversarial regression, and Streamlit workflow coverage |

## Testing

Run the suite from the repository root. Automated tests use controlled Groq responses and work without an API key.

```text
Windows       .\.venv\Scripts\python.exe -m pytest -q
macOS/Linux   .venv/bin/python -m pytest -q
```

Coverage includes threshold boundaries, wrong-party evidence, contradictory obligations, malformed model responses, rejection of unsafe edits, decision reset, and Streamlit upload-to-export flows. The [development log](DEVELOPMENT_LOG.md) records reproduced failures, fixes, and results from a live Track B run.

## Deploy to Streamlit Community Cloud

1. Push the project files to GitHub. Keep `.env`, `.streamlit/secrets.toml`, and generated reports out of the repository.
2. In Streamlit Community Cloud choose **Create app**, select the repository and branch, and set the main file path to `app.py`.
3. Open **Advanced settings** and set the app secrets.

   ```toml
   GROQ_API_KEY = "your-key-here"
   GROQ_MODEL = "openai/gpt-oss-20b"
   ```

4. Deploy and run the built-in demo. Check that the model is available, an eligible draft can be accepted, and the DOCX opens.

[Community Cloud deployment](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [Community Cloud secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)

## Scope and data handling

- **Inputs.** Up to 2 MB per file, 40 contract sections, and 24 playbook rules. Text limits are 17,000 contract characters and 7,000 playbook characters. DOCX support covers main-body text and tables. Use a text excerpt for scans, tracked-change markup, or complex layouts.
- **Local checks.** Numeric automation covers common payment, liability-cap, termination-notice, and renewal-notice terms. Conditional language, cross-references, and paraphrased contradictions may need manual review. Substantial rewrites can stay blocked when preservation cannot be established.
- **Review records.** Edits and decisions live in the current Streamlit session. Export the Word review report to keep a copy. It includes the review record with side-by-side language and decisions.
- **Data sent to Groq.** Live analysis sends extracted contract and playbook text to Groq, including when the app runs locally. Use the synthetic examples or documents you are authorized to share.
