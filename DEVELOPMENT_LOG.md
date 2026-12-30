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
