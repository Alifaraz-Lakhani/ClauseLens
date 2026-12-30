# ClauseLens development log

| Failure observed | Diagnosis and fix |
| --- | --- |
| Both `python` and `py` failed to start from PowerShell. | `Get-Command` resolved both to WindowsApps aliases. I found the installed Python executable under `AppData/Local/Python/pythoncore-3.14-64` and used it to create `.venv`. |
| Dependency installation failed with Windows socket error 10013. | Pip was running inside the restricted network sandbox. It installed successfully into `.venv` after I reran the same install with network access. |
| The initial Groq model failed the availability check. | The live model list returned for the existing key did not include `llama-3.3-70b-versatile`. I selected the active `openai/gpt-oss-20b`, repeated the availability check, and then ran both agents against the Track B DOCX. |
| The live run incorrectly triggered a liability check on the indemnity clause. | The keyword pattern matched “liabilities” in a list of indemnified losses. I narrowed the cap subject check and added a regression test using the same type of language. |
| The renewal draft increased the notice period but left penalty-free cancellation unstated. | The validator only checked the duration. I surfaced the separate cancellation requirement and made its absence block acceptance. A regression test covers both the notice-only and complete versions. |
| The first browser review put the penalty waiver on convenience termination instead of renewal. | The cancellation gate correctly blocked acceptance. I clarified the drafting instruction and added one feedback-driven repair attempt for failed renewal and numeric checks. The revised draft passes the same checks before it can be accepted. |
| The venue draft inferred a location from the customer's incorporation. | The playbook leaves venue selection open. I changed the drafting instructions to request the missing input and added a local acceptance gate for playbooks that do not specify a venue. |
| “Twenty-five days” was compared as five days in a local check. | The amount pattern matched the last word of an unsupported compound. I added compound and hundred-based number parsing and tested both against payment thresholds. |
| Groq throttled a back-to-back demo after the successful Track B browser run. | The browser showed an actionable rate-limit message and marked every unprocessed clause for review. The Track B run had already exercised live drafting, successful repair, acceptance, rejection, and Word download. |

## Adversarial audit fixes

| Failure reproduced | Fix and regression coverage |
| --- | --- |
| A standalone document lost all terms after a reference-answer heading. | Answer stripping now requires the pack title and both ordered section headings. Tests preserve later clauses in both TXT and DOCX uploads and still exclude the answers from a recognized pack. |
| A customer cap satisfied a vendor rule, and a dispute period satisfied a payment rule. | The numerical check now ties a duration to an identified obligation, the relevant party and known timing qualifiers. A wrong or unestablished scope goes to review. Tests cover payers, fee bases, events and the unrelated dispute window. |
| “Greater than 45” was treated as “equal to 45.” | The comparator parser distinguishes strict, inclusive and exact requirements. Boundary tests cover words and symbols. |
| Two incompatible invoice deadlines passed when they fell in separate agent batches. | A local contract-wide pass compares incompatible timing bounds only for matching obligation contexts. Tests contrast conflicting terms with distinct payment triggers, parties, and fee schedules. |
| The acceptance button allowed a reversed payer, deleted interest terms and accepted negated cancellation. | Draft validation limits eligible edits to locally checked term changes and a narrow penalty-free renewal addition. It blocks unsupported wording and contradictory cancellation language. Tests retain valid minimal drafts and block changes to roles and unrelated terms. |
| An unrelated but verbatim quote backed a false indemnity finding. | Evidence now needs to address the same obligation as the cited rule. The regression test confirms that a quotation can pass the verbatim check while remaining ineligible for drafting. |
| A provider response with null choices raised an uncaught exception. | The completion envelope is checked before reading content. Repeated invalid responses now leave the clause in review after the bounded retry. |
| A control character in a structured draft stopped the entire dashboard during export. | The draft fails validation, the serializer replaces XML-incompatible characters in report text, and export errors leave review results visible. Both the serializer and dashboard are covered by tests. |
| The first live audit-fix run drafted “within Net 30 days.” | The wording failed preservation but initially passed the arithmetic check. The timing check now flags mixed Net and duration notation directly, and the repair prompt asks the model to retain the original format. |
| Later live drafts rewrote or restated the renewal notice, and one repair request was rate limited. | The acceptance gate held those drafts for review. I passed the existing verified amount and a format-preserving candidate value to Agent 2, and specified a standalone penalty waiver that refers to the already-stated notice. The final live run passed both renewal and payment drafts without a repair call. |

The complete suite passed 81 tests. The final live run on the original Track B DOCX used the verified openai/gpt-oss-20b model, found three numeric deviations, and kept the three-month liability cap within the stated twelve-month maximum. Two of five drafts were eligible for acceptance. I accepted the term and termination edit through Streamlit's review control and reopened the exported Word report to verify the decision.
