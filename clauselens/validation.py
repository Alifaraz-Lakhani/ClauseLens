"""Local evidence, applicability and numeric checks. No network or model calls."""

import re
from dataclasses import dataclass
from decimal import Decimal

from .models import Check, CheckState as State, Clause, Confidence, Finding, Observation, Rule, Severity

TOPICS = {
    "termination": r"\bterminat\w*|\bconvenience\b|\bwithout cause\b",
    "renewal": r"\b(?:auto[- ]?renew\w*|renew\w*|non[- ]renew\w*)\b",
    "payment": r"\b(?:payment|payable|invoic\w*|net[- ]?\d+|pay\b)",
    "liability": r"\b(?:liability|cap on damages|aggregate damages|cap on liabilities)\b",
    "indemnity": r"\b(?:indemn\w*|hold harmless)\b",
    "data ownership": r"\b(?:data ownership|ownership of (?:the )?data|own\w*|property)\b",
    "venue": r"\b(?:jurisdiction|governing law|governed by|venue|forum)\b",
    "confidentiality": r"\bconfidential\w*\b",
    "insurance": r"\binsurance\b",
    "security": r"\b(?:information security|security incident|data breach)\b",
    "assignment": r"\bassign(?:ment|ed|s)?\b",
    "audit": r"\baudit\w*\b",
}
WINDOWS = {
    "termination": r"\bterminat\w*|\bconvenience\b|\bwithout cause\b",
    "renewal": TOPICS["renewal"],
    "payment": TOPICS["payment"],
    "liability": TOPICS["liability"],
}
UNITS = {
    "zero": 0,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9,
}
TEENS = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}
WORD_GAP = r"[\s\-\u2010-\u2015]+"
SMALL_WORDS = "|".join([*TEENS, *UNITS])
NONZERO_UNITS = "|".join(word for word in UNITS if word != "zero")
TENS_WORDS = "|".join(TENS)
BELOW_HUNDRED = rf"(?:(?:{TENS_WORDS})(?:{WORD_GAP}(?:{NONZERO_UNITS}))?|{SMALL_WORDS})"
WORD_NUMBER = rf"(?:(?:{NONZERO_UNITS})\s+hundred(?:\s+(?:and\s+)?{BELOW_HUNDRED})?|{BELOW_HUNDRED})"
DIGITS = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
NUMBER = rf"{DIGITS}|{WORD_NUMBER}"
QUANTITY = re.compile(
    rf"(?<![\w,.])(?:(net)\s*[- ]?\s*({NUMBER})\b|({NUMBER})(?:\s*\(({DIGITS})\))?"
    r"[\s\-\u2010-\u2015]*(?:(business|working|calendar)[\s-]+)?(days?|months?|years?|weeks?)\b)",
    re.I,
)
MINIMUM = r"at least|minimum(?:\s+of)?|no less than|not less than|or longer|or more|>=|≥"
MAXIMUM = r"at most|maximum(?:\s+of)?|not exceed(?:ing)?|no more than|no greater than|or fewer|or less|<=|≤"
EXACT = r"exactly|equal to|must be|shall be"
CANCELLATION = re.compile(r"\b(?:cancel\w*|non[\s\-\u2010-\u2015]?renew\w*|(?:not|decline to) renew)\b", re.I)
PENALTY_FREE = re.compile(
    r"\b(?:without (?:any )?(?:fees?|penalt(?:y|ies)|charges?)|no (?:early )?(?:cancellation |non.renewal )?(?:fees?|penalt(?:y|ies)|charges?)"
    r"|(?:fee|penalty)[-\s]free)\b",
    re.I,
)
SPECIFIED_VENUE = re.compile(
    r"\b(?:governed by (?:the )?laws of|courts of|venue (?:must|shall) be in|jurisdiction (?:must|shall) be in)\s+"
    r"(?:the (?:State|Province|City) of )?([A-Z][a-z]+(?: [A-Z][a-z]+){0,3})(?=[.,;:]|\s+and\b|$)"
)


@dataclass(frozen=True)
class Quantity:
    value: Decimal
    unit: str
    basis: str


@dataclass(frozen=True)
class Limit:
    topic: str
    operator: str
    quantity: Quantity
    written: bool


@dataclass(frozen=True)
class NumericResult:
    outcome: str
    detail: str
    quote: str = ""


def topics(text: str) -> set[str]:
    result = {topic for topic, pattern in TOPICS.items() if re.search(pattern, text, re.I)}
    if not re.search(r"\b(?:data|information|datasets)\b", text, re.I):
        result.discard("data ownership")
    return result


def _sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?;])\s+|\n+", text) if part.strip()]


def _quantities(text: str) -> list[tuple[Quantity, re.Match]]:
    found = []
    for match in QUANTITY.finditer(text):
        net, net_value, raw, parenthetical, basis, unit = match.groups()
        raw = (net_value if net else raw).lower()
        if re.fullmatch(DIGITS, raw):
            value = Decimal(raw.replace(",", ""))
        else:
            words = re.split(WORD_GAP, raw)
            hundreds = 0
            if "hundred" in words:
                hundreds = 100 * UNITS[words[0]]
                words = words[2:]
            word_values = UNITS | TEENS | TENS
            value = Decimal(hundreds + sum(word_values[word] for word in words if word != "and"))
        if value < 0:
            raise ValueError("A negative duration needs interpretation.")
        if parenthetical and value != Decimal(parenthetical.replace(",", "")):
            raise ValueError("The written and parenthetical numbers disagree.")
        unit = "day" if net else unit.lower().rstrip("s")
        basis = {"working": "business"}.get((basis or "").lower(), (basis or "").lower())
        if unit == "year":
            unit, value = "month", value * 12
        if unit == "week":
            unit, value = "day", value * 7
        found.append((Quantity(value, unit, basis), match))
    return found


def limit_from(rule: Rule) -> tuple[Limit | None, str]:
    subject = topics(rule.text)
    supported = subject.intersection(WINDOWS)
    if not supported or not QUANTITY.search(rule.text):
        return None, ""
    if len(supported) != 1:
        return None, "This rule combines multiple numeric subjects."
    topic = next(iter(supported))
    if re.search(r"\b(?:unless|except|either|whichever|conditional on|if)\b", rule.text, re.I):
        return None, "A conditional or alternative threshold requires interpretation."
    try:
        amounts = _quantities(rule.text)
    except ValueError as exc:
        return None, str(exc)
    if len(amounts) != 1:
        return None, "The rule has multiple quantities with an unresolved scope."
    amount, match = amounts[0]
    expected_unit = "month" if topic == "liability" else "day"
    if amount.unit != expected_unit or (topic == "liability" and not re.search(r"\bfees\b", rule.text, re.I)):
        return None, "This rule uses an unsupported threshold unit or liability basis."
    before = rule.text[:match.start()]
    after = rule.text[match.end():]
    if re.search(MAXIMUM, before, re.I) or re.match(rf"\s*(?:{MAXIMUM})", after, re.I):
        operator = "<="
    elif re.search(MINIMUM, before, re.I) or re.match(rf"\s*(?:{MINIMUM})", after, re.I):
        operator = ">="
    elif re.search(EXACT, before, re.I):
        operator = "="
    else:
        return None, "The rule does not specify a supported numeric comparison."
    return Limit(topic, operator, amount, bool(re.search(r"\bwritten notice\b", rule.text, re.I))), ""


def applicability(clause_text: str, rule: Rule) -> tuple[State, str]:
    rule_topics = topics(rule.text)
    shared = rule_topics.intersection(topics(clause_text))
    if not rule_topics:
        return State.REVIEW, "This rule has no locally recognized scope."
    if not shared:
        return State.FAILED, "No shared subject was found in the clause and rule."
    if re.search(r"\b(?:reasonable|appropriate|industry[- ]standard|adequate)\b", rule.text, re.I) and not QUANTITY.search(rule.text):
        return State.REVIEW, "The rule uses a qualitative standard without an objective threshold."
    if shared == {"termination"} and re.search(r"\b(?:for convenience|without cause)\b", rule.text, re.I):
        if not re.search(r"\b(?:for convenience|without cause|for any reason)\b", clause_text, re.I):
            return State.REVIEW, "The text does not establish termination for convenience."
    return State.PASSED, f"Shared subject: {', '.join(sorted(shared))}."


def cancellation_check(text: str, rule: Rule) -> Check | None:
    if "renewal" not in topics(rule.text) or not PENALTY_FREE.search(rule.text) or not CANCELLATION.search(rule.text):
        return None
    for sentence in _sentences(text):
        if CANCELLATION.search(sentence) and PENALTY_FREE.search(sentence):
            return _check("Penalty-free cancellation", State.PASSED, f"Explicit text found: “{sentence}”")
    return _check(
        "Penalty-free cancellation", State.REVIEW,
        "The playbook requires penalty-free cancellation. This clause does not state that right explicitly.",
    )


def numeric_check(clause_text: str, limit: Limit) -> NumericResult:
    matched = []
    for sentence in _sentences(clause_text):
        if not re.search(WINDOWS[limit.topic], sentence, re.I):
            continue
        if limit.topic == "termination":
            if not re.search(r"\b(?:for convenience|without cause|for any reason)\b", sentence, re.I):
                continue
            if not re.search(r"\bnotice\b", sentence, re.I):
                continue
        if limit.topic == "renewal" and not re.search(r"\b(?:notice|cancel\w*)\b", sentence, re.I):
            continue
        if limit.topic == "payment" and not re.search(r"\b(?:within|due|payable|net[- ]?\d+)\b", sentence, re.I):
            continue
        if limit.topic == "liability":
            if re.search(r"\b(?:uncapped|unlimited|no cap)\b", sentence, re.I):
                if limit.operator == "<=" and not re.search(r"\b(?:except|unless|not)\b", sentence, re.I):
                    return NumericResult("violates", "The clause states that liability is uncapped.", sentence)
                return NumericResult("unclear", "The scope of the stated uncapped liability needs review.", sentence)
            if not re.search(r"\bfees (?:actually )?paid\b", sentence, re.I):
                continue
            if not re.search(rf"(?:{MAXIMUM}|limited to|capped at|cap (?:is|of)|shall not exceed)", sentence, re.I):
                continue
        try:
            quantities = _quantities(sentence)
        except ValueError as exc:
            return NumericResult("unclear", str(exc), sentence)
        candidates = [(quantity, match) for quantity, match in quantities if quantity.unit == limit.quantity.unit]
        if limit.topic == "renewal" and len(candidates) > 1:
            # A single sentence can contain both the renewal term and the notice window.
            candidates = [
                (quantity, match) for quantity, match in candidates
                if re.search(r"\b(?:notice|cancel\w*)\b", sentence[:match.start()], re.I)
            ]
        matched.extend((quantity, sentence) for quantity, _ in candidates)
    if not matched:
        return NumericResult("unclear", "No comparable quantity was found in the applicable clause text.")
    if len(matched) != 1:
        return NumericResult("unclear", "Several possible quantities apply. Confirm the intended scope.")
    actual, quote = matched[0]
    expected = limit.quantity
    if re.search(r"\b(?:except|unless otherwise|subject to|not (?:be )?limited to|"
                 r"not (?:be )?capped at|no less than\s+\w+\s+and no more than)\b", quote, re.I):
        return NumericResult("unclear", "An exception, cross-reference or range may change the threshold.", quote)
    if limit.topic in {"termination", "renewal"} and limit.operator == ">=":
        if re.search(r"\b(?:within|no more than|at most)\s+(?:\w+\s+)?\d+\s+days?\b", quote, re.I):
            return NumericResult("unclear", "The notice window may express a maximum instead of a minimum.", quote)
    if actual.basis != expected.basis and "business" in (actual.basis, expected.basis):
        return NumericResult("unclear", "The rule and clause use different business/calendar day bases.", quote)
    if limit.written and not re.search(r"\b(?:written notice|notice in writing)\b", quote, re.I):
        return NumericResult("unclear", "The rule calls for written notice. Confirm the notice method.", quote)
    comparisons = {
        "<=": actual.value <= expected.value,
        ">=": actual.value >= expected.value,
        "=": actual.value == expected.value,
    }
    detail = f"{actual.value} {actual.unit}(s) against {limit.operator} {expected.value} {expected.unit}(s)."
    if limit.topic == "liability":
        detail += " Both values use fees paid."
    return NumericResult("aligned" if comparisons[limit.operator] else "violates", detail, quote)


def _check(name: str, state: State, detail: str) -> Check:
    return Check(name=name, state=state, detail=detail)


def assess_pair(clause: Clause, rule: Rule, obs: Observation | None, duplicate: bool = False) -> Finding | None:
    scope, scope_detail = applicability(clause.text, rule)
    limit, ambiguity = limit_from(rule)
    numeric = numeric_check(clause.text, limit) if limit and scope == State.PASSED else None
    cancellation = cancellation_check(clause.text, rule) if scope == State.PASSED else None
    cancellation_missing = bool(cancellation and cancellation.state == State.REVIEW)
    if not obs and not (numeric or ambiguity or scope == State.REVIEW or cancellation_missing):
        return None
    if not obs and numeric and numeric.outcome == "aligned" and not cancellation_missing:
        return None
    clause_valid = bool(obs and len(obs.clause_quote) >= 8 and obs.clause_quote in clause.text)
    rule_valid = bool(obs and len(obs.rule_quote) >= 8 and obs.rule_quote in rule.text)
    conflict = duplicate or bool(
        obs and numeric and (
            (obs.disposition == "aligned" and numeric.outcome == "violates")
            or (obs.disposition == "deviation" and numeric.outcome == "aligned"
                and limit and limit.topic not in {"renewal"})
        )
    )
    # A renewal rule may contain a separate cancellation obligation in addition to the threshold.
    mixed_renewal = bool(limit and limit.topic == "renewal" and re.search(r"\bpenalt", rule.text, re.I))
    if obs and numeric and obs.disposition == "deviation" and numeric.outcome == "aligned" and not mixed_renewal:
        conflict = True
    if obs and obs.disposition == "aligned" and clause_valid and rule_valid and scope == State.PASSED:
        if not duplicate and not ambiguity and not cancellation_missing and (not numeric or numeric.outcome == "aligned"):
            return None

    checks = [_check("Rule applicability", scope, scope_detail)]
    if obs:
        checks.insert(0, _check(
            "Exact evidence", State.PASSED if clause_valid and rule_valid else State.FAILED,
            "Both quotes appear verbatim at the cited IDs." if clause_valid and rule_valid
            else "At least one quote could not be found verbatim at its cited ID.",
        ))
    if numeric:
        checks.append(_check(
            "Numeric comparison",
            {"aligned": State.PASSED, "violates": State.FAILED, "unclear": State.REVIEW}[numeric.outcome],
            numeric.detail,
        ))
    elif ambiguity:
        checks.append(_check("Threshold interpretation", State.REVIEW, ambiguity))
    if cancellation:
        checks.append(cancellation)
    if conflict:
        checks.append(_check("Consistency", State.REVIEW, "Agent observations disagree with each other or with the numeric check."))
    if (numeric and numeric.outcome == "violates") or (obs and obs.disposition == "deviation"):
        if re.search(r"\bescalat\w*\b", rule.text, re.I):
            checks.append(_check("Playbook escalation", State.REVIEW, "The playbook calls for escalation. Record the policy owner's decision."))

    risk = obs.risk if obs and clause_valid and rule_valid and not conflict else ""
    severity = obs.severity if risk and obs and obs.disposition != "aligned" and scope == State.PASSED else Severity.UNASSESSED
    blocked = (obs and not (clause_valid and rule_valid)) or conflict or scope != State.PASSED or bool(ambiguity)
    needs_context = bool(obs and obs.disposition == "uncertain") or bool(numeric and numeric.outcome == "unclear")
    if numeric and numeric.outcome == "violates" and not blocked and not needs_context:
        confidence = Confidence.VERIFIED
        risk = risk or f"The stated threshold falls outside the playbook requirement. {numeric.detail}"
        draft_eligible = True
    elif obs and obs.disposition == "deviation" and not blocked and not needs_context:
        confidence = Confidence.SUPPORTED
        risk = risk or "The proposed deviation requires interpretation."
        draft_eligible = True
    elif cancellation_missing and not blocked and not needs_context:
        confidence = Confidence.REVIEW
        risk = "Confirm whether cancellation is penalty-free. The clause does not state the playbook right."
        draft_eligible = True
    else:
        confidence = Confidence.REVIEW
        risk = risk or "Confirm the applicable requirement and source language before proposing a change."
        draft_eligible = False
    if obs and obs.disposition == "uncertain":
        checks.append(_check("Interpretation", State.REVIEW, "The detection agent reported missing context or ambiguity."))
    if not obs and numeric and numeric.outcome == "violates":
        checks.insert(0, _check("Exact evidence", State.PASSED, "The local checker extracted this text directly from both sources."))
    return Finding(
        clause_id=clause.id, rule_id=rule.id,
        clause_quote=numeric.quote if numeric and numeric.quote and confidence == Confidence.VERIFIED else
        obs.clause_quote if clause_valid else (numeric.quote if numeric else ""),
        rule_quote=rule.text, risk=risk, severity=severity, confidence=confidence,
        checks=checks, draft_eligible=draft_eligible,
    )


def check_replacement(clause: Clause, replacement: str, rules: list[Rule], targeted_ids: set[str]) -> list[Check]:
    checks = []
    if not replacement or replacement.strip() == clause.text.strip():
        return [_check("Replacement language", State.FAILED, "The draft is empty or identical to the original.")]
    if re.search(r"\[[^\]]+\]|\b(?:TBD|TBC|to be agreed|to be determined|mutually agree[d]? (?:upon )?(?:jurisdiction|venue))\b", replacement, re.I):
        checks.append(_check("Draft completeness", State.REVIEW, "The replacement contains an unresolved term or placeholder."))
    numeric_count = 0
    for rule in rules:
        if applicability(clause.text, rule)[0] != State.PASSED:
            continue
        if rule.id in targeted_ids:
            cancellation = cancellation_check(replacement, rule)
            if cancellation:
                checks.append(cancellation.model_copy(update={"name": f"Draft cancellation · {rule.id}"}))
            if "venue" in topics(rule.text):
                venue = SPECIFIED_VENUE.search(rule.text)
                if not venue:
                    checks.append(_check(
                        f"Draft venue · {rule.id}", State.REVIEW,
                        "The playbook leaves the jurisdiction open. Confirm the parties’ intended venue.",
                    ))
                elif venue[1].casefold() not in replacement.casefold():
                    checks.append(_check(
                        f"Draft venue · {rule.id}", State.FAILED,
                        f"The replacement does not include the playbook venue, {venue[1]}.",
                    ))
        limit, _ = limit_from(rule)
        if not limit:
            continue
        before = numeric_check(clause.text, limit)
        after = numeric_check(replacement, limit)
        if rule.id not in targeted_ids and before.outcome != "aligned":
            continue
        numeric_count += 1
        checks.append(_check(
            f"Draft threshold · {rule.id}",
            {"aligned": State.PASSED, "violates": State.FAILED, "unclear": State.REVIEW}[after.outcome],
            after.detail,
        ))
    if not numeric_count or any(rule.id in targeted_ids and not limit_from(rule)[0] for rule in rules):
        checks.append(_check("Draft review", State.REVIEW, "Confirm the qualitative edit and any preserved obligations."))
    return checks
