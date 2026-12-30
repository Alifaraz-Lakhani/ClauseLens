from collections import defaultdict
import re
from collections.abc import Callable, Iterable
from typing import Protocol, TypeVar

from .agents import AgentError
from .documents import parse_contract, parse_playbook, read_document
from .models import (
    Check, CheckState as State, Clause, ClauseReview, Confidence, Decision, Detection, Draft, Drafts,
    Finding, Observation, ReviewerRevision, Rule, Run, Stage,
)
from .validation import (
    applicability, assess_pair, check_replacement, document_conflicts, limit_from, numeric_check, numeric_edit_guidance,
)

T = TypeVar("T")


class Agents(Protocol):
    model: str

    def verify_model(self) -> None: ...
    def detect(self, payload: dict) -> Detection: ...
    def draft(self, payload: dict) -> Drafts: ...


def _batches(items: Iterable[T], size: int):
    batch = []
    for item in items:
        batch.append(item)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


def _flag(detail: str, name: str, rule=None) -> Finding:
    return Finding(
        rule_id=rule.id if rule else None, rule_quote=rule.text if rule else "", risk=detail,
        confidence=Confidence.REVIEW, checks=[Check(name=name, state=State.REVIEW, detail=detail)],
    )


def _repair_checks(review: ClauseReview) -> list[Check]:
    numeric_draft = any(check.name.startswith("Draft threshold") for check in review.draft_checks)
    return [
        check for check in review.draft_checks
        if check.state != State.PASSED and (
            check.name.startswith(("Draft threshold", "Draft cancellation"))
            or (numeric_draft and check.name == "Draft preservation")
        )
    ]


def _target(review: ClauseReview, repair: bool, rules: dict[str, Rule]) -> dict:
    target = {
        "clause": review.clause.model_dump(),
        "validated_issues": [
            finding.model_dump(mode="json") for finding in review.findings if finding.draft_eligible
        ],
        "outstanding_review": [
            {"rule_id": finding.rule_id, "risk": finding.risk}
            for finding in review.findings if not finding.draft_eligible
        ],
    }
    guidance = [
        edit for finding in review.findings
        if finding.draft_eligible and finding.confidence == Confidence.VERIFIED and finding.rule_id in rules
        if (edit := numeric_edit_guidance(review.clause, rules[finding.rule_id]))
    ]
    if guidance:
        target["checked_quantity_edits"] = guidance
    if repair:
        target["previous_draft"] = review.replacement
        target["validation_feedback"] = [check.model_dump(mode="json") for check in _repair_checks(review)]
    return target


def _evaluate_draft(review: ClauseReview, draft: Draft, rules: list[Rule], clauses: list[Clause]) -> None:
    review.replacement = draft.replacement
    targeted = {finding.rule_id for finding in review.findings if finding.draft_eligible}
    review.draft_checks = check_replacement(review.clause, draft.replacement, rules, targeted)
    if draft.unresolved:
        review.draft_checks.append(Check(name="Drafting context", state=State.REVIEW, detail=draft.unresolved))
    if draft.replacement and (review.revision or can_accept(review)):
        substituted = [
            clause.model_copy(update={"text": draft.replacement}) if clause.id == draft.clause_id else clause
            for clause in clauses
        ]
        review.draft_checks.extend(document_conflicts(substituted).get(draft.clause_id, []))


def analyze(
    contract: tuple[str, bytes], playbook: tuple[str, bytes], agents: Agents,
    notify: Callable[[Stage], None] | None = None,
) -> Run:
    clauses = parse_contract(read_document(*contract))
    rules = parse_playbook(read_document(*playbook))
    run = Run(
        contract_name=contract[0], playbook_name=playbook[0], model=agents.model,
        rules=rules, reviews=[ClauseReview(clause=clause) for clause in clauses],
    )

    def stage(label, detail, state="Complete"):
        event = Stage(label=label, detail=detail, state=state)
        run.stages.append(event)
        if notify:
            notify(event)

    stage("Parse contract and playbook", f"{len(clauses)} sections and {len(rules)} rules extracted.")
    try:
        agents.verify_model()
    except AgentError as exc:
        run.errors.append(str(exc))
        stage("Verify Groq model", "Model availability could not be confirmed.", "Attention")
        for review in run.reviews:
            review.findings.append(_flag("This clause was not analyzed.", "Detection coverage"))
            review.decision = Decision.REVIEW
        for label in ("Agent 1 · detect deviations", "Deterministic validation", "Agent 2 · draft replacements", "Validate replacements"):
            stage(label, "The review stopped at model verification.", "Skipped")
        return run
    stage("Verify Groq model", f"{agents.model} is available.")

    rule_map = {rule.id: rule for rule in rules}
    local_scope = {
        (clause.id, rule.id): applicability(clause.text, rule)[0]
        for clause in clauses for rule in rules
    }
    serialized_rules = [rule.model_dump() for rule in rules]
    observations: dict[tuple[str, str], list[Observation]] = defaultdict(list)
    analyzed: set[str] = set()
    suspect_clauses: set[str] = set()
    for batch in _batches(clauses, 8):
        expected = {clause.id for clause in batch}
        try:
            result = agents.detect({
                "clauses": [clause.model_dump() for clause in batch], "rules": serialized_rules,
            })
        except AgentError as exc:
            run.errors.append(f"Detection ({batch[0].id}–{batch[-1].id}) · {exc}")
            if "rate limit" in str(exc).lower():
                break
            continue
        returned = set(result.reviewed_clause_ids)
        analyzed.update(expected.intersection(returned))
        if returned - expected or len(returned) != len(result.reviewed_clause_ids):
            suspect_clauses.update(expected)
        for obs in result.observations:
            if obs.clause_id not in expected:
                suspect_clauses.update(expected)
            elif obs.rule_id not in rule_map:
                suspect_clauses.add(obs.clause_id)
            else:
                observations[obs.clause_id, obs.rule_id].append(obs)
    detection_ok = len(analyzed) == len(clauses) and not suspect_clauses
    stage(
        "Agent 1 · detect deviations",
        f"Coverage returned for {len(analyzed)} of {len(clauses)} sections. "
        f"{sum(map(len, observations.values()))} clause-rule observations received."
        + (" Some returned IDs were invalid." if suspect_clauses else ""),
        "Complete" if detection_ok else "Attention",
    )

    contradictions = document_conflicts(clauses)
    stage(
        "Document consistency",
        f"Local timing checks flagged {len(contradictions)} sections with incompatible obligations.",
        "Attention" if contradictions else "Complete",
    )
    located_rules = set()
    for review in run.reviews:
        clause = review.clause
        if clause.id not in analyzed:
            review.findings.append(_flag("Agent 1 did not return a complete review for this clause.", "Detection coverage"))
        if clause.id in suspect_clauses:
            review.findings.append(_flag("Agent 1 returned invalid or conflicting identifiers.", "Source lookup"))
        for check in contradictions.get(clause.id, []):
            review.findings.append(Finding(
                clause_id=clause.id, risk="Confirm which of the conflicting terms governs before drafting.",
                confidence=Confidence.REVIEW, checks=[check],
            ))
        for rule in rules:
            source = observations.get((clause.id, rule.id), [])
            scope = local_scope[clause.id, rule.id]
            if not source and scope == State.FAILED:
                continue
            if not source and scope == State.REVIEW and applicability(clause.text, rule)[1].startswith("This rule"):
                continue  # A rule with unknown scope gets one document-level coverage entry.
            if scope == State.PASSED or (
                source and scope != State.FAILED and source[0].clause_quote in clause.text
                and source[0].rule_quote in rule.text
            ):
                located_rules.add(rule.id)
            finding = assess_pair(clause, rule, source[0] if source else None, duplicate=len(source) > 1)
            if finding:
                review.findings.append(finding)
            elif not source and scope == State.PASSED:
                limit, _ = limit_from(rule)
                only_numeric = limit and numeric_check(clause.text, limit).outcome == "aligned"
                if not only_numeric or limit.topic == "renewal":
                    review.findings.append(_flag("Agent 1 did not assess this applicable rule.", "Rule assessment", rule))
            if (scope == State.PASSED and clause.id not in contradictions
                    and (not finding or finding.confidence != Confidence.REVIEW)):
                limit, _ = limit_from(rule)
                if limit:
                    comparison = numeric_check(clause.text, limit)
                    if comparison.outcome == "aligned":
                        review.aligned_checks.append(Check(
                            name=f"Threshold satisfied · {rule.id}", state=State.PASSED,
                            detail=f"“{comparison.quote}” — {comparison.detail}",
                        ))
        if any(
            finding.confidence == Confidence.REVIEW
            or any(check.name in {"Playbook escalation", "Penalty-free cancellation"} and check.state == State.REVIEW
                   for check in finding.checks)
            for finding in review.findings
        ):
            review.decision = Decision.REVIEW
    for rule in rules:
        if rule.id not in located_rules:
            run.coverage.append(_flag(
                "No applicable clause was established. Confirm whether the rule applies or a term is missing.",
                "Playbook coverage", rule,
            ))
    findings = [finding for review in run.reviews for finding in review.findings]
    count_verified = sum(finding.confidence == Confidence.VERIFIED for finding in findings)
    count_review = sum(
        finding.confidence == Confidence.REVIEW or any(check.state == State.REVIEW for check in finding.checks)
        for finding in findings
    ) + len(run.coverage)
    stage(
        "Deterministic validation",
        f"{count_verified} numeric deviations verified. {count_review} items require verification. "
        "Evidence, rule scope and supported quantities checked locally.",
        "Attention" if count_review else "Complete",
    )

    targets = [
        review for review in run.reviews
        if review.clause.id in analyzed and review.clause.id not in suspect_clauses
        and review.clause.id not in contradictions
        and any(finding.draft_eligible for finding in review.findings)
    ]
    if not targets:
        stage("Agent 2 · draft replacements", "No verified or evidence-supported findings were ready to draft.", "Skipped")
        stage("Validate replacements", "No replacements were received.", "Skipped")
        return run

    preamble = next((clause.text for clause in clauses if clause.number == "Preamble"), "")
    def draft_targets(requested, *, repair=False):
        prepared = {}
        for batch in _batches(requested, 5):
            expected = {review.clause.id for review in batch}
            try:
                result = agents.draft({
                    "party_context": preamble, "rules": serialized_rules,
                    "targets": [_target(review, repair, rule_map) for review in batch],
                })
            except AgentError as exc:
                phase = "Draft repair" if repair else "Drafting"
                run.errors.append(f"{phase} ({batch[0].clause.id}–{batch[-1].clause.id}) · {exc}")
                if "rate limit" in str(exc).lower():
                    break
                continue
            ids = [draft.clause_id for draft in result.drafts]
            if set(ids) - expected or len(set(ids)) != len(ids):
                run.errors.append("Agent 2 returned unknown or duplicate clause IDs. Its batch was omitted.")
                continue
            prepared.update({draft.clause_id: draft for draft in result.drafts})
        return prepared

    prepared = draft_targets(targets)
    stage(
        "Agent 2 · draft replacements", f"Draft responses for {len(prepared)} of {len(targets)} target clauses.",
        "Complete" if len(prepared) == len(targets) else "Attention",
    )

    for review in targets:
        draft = prepared.get(review.clause.id)
        if not draft:
            review.decision = Decision.REVIEW
            review.draft_checks.append(Check(
                name="Draft coverage", state=State.REVIEW, detail="A valid draft response was not available.",
            ))
            continue

        _evaluate_draft(review, draft, rules, clauses)
    repairable = [review for review in targets if _repair_checks(review)]
    if repairable:
        repairs = draft_targets(repairable, repair=True)
        improved = 0
        for review in repairable:
            repair = repairs.get(review.clause.id)
            if repair:
                candidate = review.model_copy()
                _evaluate_draft(candidate, repair, rules, clauses)
                if can_accept(candidate):
                    review.replacement = candidate.replacement
                    review.draft_checks = candidate.draft_checks
                    improved += 1
        stage(
            "Agent 2 · repair checked drafts",
            f"{improved} of {len(repairable)} flagged drafts cleared the local checks after one repair attempt.",
            "Complete" if improved == len(repairable) else "Attention",
        )
    for review in targets:
        if any(check.state != State.PASSED for check in review.draft_checks):
            review.decision = Decision.REVIEW
    accept_ready = sum(can_accept(review) for review in targets)
    stage(
        "Validate replacements",
        f"{accept_ready} of {len(targets)} target clauses have drafts available for a human decision.",
        "Attention" if accept_ready != len(targets) else "Complete",
    )
    return run


def can_accept(review: ClauseReview) -> bool:
    if review.revision and (not review.draft_checks or any(check.state != State.PASSED for check in review.draft_checks)):
        return False
    blocked = {"Draft completeness", "Drafting context", "Replacement language", "Draft preservation", "Document consistency"}
    return bool(review.replacement) and not any(
        check.state == State.FAILED or (check.state == State.REVIEW and (
            check.name in blocked or check.name.startswith(("Draft threshold", "Draft cancellation", "Draft venue"))
        ))
        for check in review.draft_checks
    )


PLACEHOLDER = re.compile(r"\[([^\[\]\r\n]{1,120})\]")


def revise_clause(run: Run, clause_id: str, template: str, inputs: dict[str, str | None], note: str | None) -> None:
    """Commit one reviewer edit and recheck it locally against the original sources."""
    review = next(item for item in run.reviews if item.clause.id == clause_id)
    previous = review.revision
    if previous is None and not review.replacement:
        raise ValueError("A proposed replacement is required before editing.")
    slots = set(PLACEHOLDER.findall(template))
    values = {key: value.strip() for key, value in inputs.items() if key in slots and value and value.strip()}
    language = PLACEHOLDER.sub(lambda match: values.get(match[1], match[0]), template).strip()
    ai_checks = previous.ai_checks if previous else review.draft_checks
    # A Streamlit session can hold checks created before the model module reloaded.
    revision = ReviewerRevision.model_validate({
        "ai_language": previous.ai_language if previous else review.replacement,
        "ai_checks": [check.model_dump(mode="json") for check in ai_checks],
        "template": template,
        "inputs": values,
        "note": note or "",
    })
    if previous and revision.model_dump() == previous.model_dump():
        return
    if not previous and language == review.replacement and not values and not revision.note:
        return
    review.revision = revision
    review.decision = Decision.REVIEW
    review.replacement = language
    review.draft_checks = [Check(name="Replacement language", state=State.REVIEW, detail="Validation is incomplete.")]
    if len(language) > 9000:
        review.draft_checks[0].detail = "Shorten the revised clause to 9,000 characters before validation."
        return
    # Filling a text placeholder resolves that omission. An accompanying free-text
    # question may describe a separate approval or external fact.
    question = next((c.detail for c in revision.ai_checks if c.name == "Drafting context"), "")
    _evaluate_draft(
        review, Draft(clause_id=clause_id, replacement=language, unresolved=""),
        run.rules, [item.clause for item in run.reviews],
    )
    if question:
        detail = question
        if values or revision.note:
            detail = f"Reviewer input recorded. The original context request still requires human judgment: {question}"
        review.draft_checks.append(Check(name="Drafting context", state=State.REVIEW, detail=detail))
    rule_ids = {rule.id for rule in run.rules}
    if not any(f.draft_eligible and f.rule_id in rule_ids for f in review.findings):
        review.draft_checks.append(Check(name="Source findings", state=State.REVIEW,
                                         detail="An eligible finding tied to a playbook rule is required."))
    if can_accept(review):
        review.decision = Decision.PENDING
