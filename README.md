# ClauseLens

ClauseLens reviews a counterparty contract against a procurement playbook. It shows the source evidence beside each proposed replacement, checks supported numeric thresholds locally, and records a human decision in a downloadable Word report.

## Run locally

Use Python 3.12 or later.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Add your Groq key to `.env`. Skip the copy command if you have an existing `.env`. `GROQ_MODEL` is optional and defaults to the live-tested `openai/gpt-oss-20b`. Process environment variables take precedence over `.env` and Streamlit secrets. The app verifies the model on Groq's active model list before sending either document to a completion.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m streamlit run app.py
```

On macOS or Linux, use `.venv/bin/python`. Open `http://localhost:8501`. Select **Use demo documents** and **Run review**, or upload a DOCX or UTF-8 TXT for each input. The packaged demo is synthetic. You can also upload the Zycus Track B sample pack in both upload slots. The parser selects the relevant section for each role and drops the pack's reference findings section before either agent call.

## Review workflow

1. **Parse** extracts clauses and keeps source numbering when present. Write playbook rules on separate lines, as bullets, or in the first column of a DOCX rules table.
2. **Agent 1** compares clauses to playbook rules. It returns source IDs, exact evidence, a disposition, a business-risk explanation, and a severity in a Pydantic-validated response.
3. **Local validation** checks the quotes and their relevance, binds supported numeric terms to their stated obligations, and compares matching timing obligations across the whole document. It records mismatches, ambiguities, and rules without a located clause.
4. **Agent 2** receives the validated findings and drafts one complete replacement per eligible clause. A clause with multiple related findings receives one combined draft.
5. **Draft validation and review** recheck supported thresholds, including ones that were already satisfied, and flag unresolved drafting inputs. Agent 2 gets one repair attempt when a numeric or renewal-cancellation check flags its draft. The user accepts or rejects eligible drafts, queues work for review, and exports a DOCX report containing the evidence, checks, and decisions.

Severity describes business impact. Confidence describes what the system could establish. **Deterministically verified** means the local numeric check confirmed the cited deviation. **Evidence supported** means the quotations and recognized rule scope checked out and the interpretation still needs a person. **Needs verification** means evidence, applicability, or coverage is incomplete or inconsistent. Missing model coverage flags the clause for review. **No deviation recorded** is a reporting status.

For the original Track B sample, a three-month liability cap satisfies the playbook's twelve-month maximum on the stated fees-paid basis. The review record shows the actual comparison. The same run separately tests the termination notice, renewal notice, and payment terms.

### MVP scope

- The app accepts up to 2 MB per file, 40 contract sections, 24 playbook rules, 17,000 contract characters, and 7,000 playbook characters. It handles main-body DOCX text and tables. Use a plain-text excerpt for scanned documents, redline revision markup, or complex layouts.
- Numeric automation covers the four documented subjects and common day, month, and Net payment expressions. Conditional terms, cross-references, conflicting quantities, and unrecognized scopes can require manual review. Drafts that change wording beyond verifiable edits remain available for inspection with acceptance blocked.
- The Word export is a review report with original and proposed clause language and the human decision. Decisions live in the Streamlit session.
- The server sends extracted review text to Groq. Keep interviews and public deployments on synthetic data.

## Deploy to Streamlit Community Cloud

1. Push the project to a GitHub repository you can deploy from. Run `git status --short` and `git check-ignore .env .streamlit/secrets.toml` before pushing. Keep local `.env`, secrets, generated reports, and `.venv` outside the commit.
2. Sign in to Streamlit Community Cloud with GitHub and choose **Create app**. Select your repository and branch, then set the main file path to `app.py`.
3. Open **Advanced settings**. Select Python 3.12 or later and enter the following in **Secrets**.

   ```toml
   GROQ_API_KEY = "your-key-here"
   GROQ_MODEL = "openai/gpt-oss-20b"
   ```

4. Deploy. Open the resulting URL, run the packaged demo, accept one draft, and download the Word report.
5. Use the app logs for startup or dependency errors. If the model becomes unavailable, change `GROQ_MODEL` in the app's secrets to an active Groq chat model that supports JSON Object Mode and rerun.

[Streamlit deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [Streamlit secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management) · [Groq model card](https://console.groq.com/docs/model/openai/gpt-oss-20b)

## Interview walkthrough

In a clause with a proposal, select **Edit replacement** to revise its wording, fill bracketed placeholders, or record the basis for a reviewer-supplied value. Committing a change resets the clause decision and reruns the local checks against the original contract and playbook. Qualitative judgments and external approval questions stay in human review. The Word report includes the AI proposal, current revision, reviewer inputs, validation results, and final decision. Edits live in the current Streamlit session.

Open the term and termination clause and show how two findings produce one replacement. Open payment to show why a verified finding can still require escalation. Then open liability to show the upper-bound comparison and governing law to show the unresolved venue. Accept a usable edit and download the report. [Development log](DEVELOPMENT_LOG.md)
