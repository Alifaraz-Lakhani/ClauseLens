"""Local evidence, applicability and numeric checks. No network or model calls."""

import re
from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations

from .models import Check, CheckState as State, Clause, Confidence, Finding, Observation, Rule, Severity
from .obligations import (
    ACTIVE_PAYMENT, CONDITION, IMMEDIATE, PASSIVE_PAYMENT, Scope, canonical, event_after,
    party_named, payment_recipient, payment_scope, schedule_in,
)
from .text import XML_UNSAFE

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
COMPARISON = re.compile(
    r"(?P<ge>\b(?:greater than or equal to|at least|minimum(?: of)?|no less than|not less than|"
    r"no earlier than|or longer|or more|or greater)\b|>=|≥)|"
    r"(?P<le>\b(?:less than or equal to|at most|maximum(?: of)?|not exceed(?:ing)?|no more than|"
    r"not more than|no greater than|not greater than|no later than|or fewer|or less|or shorter)\b|<=|≤)|"
    r"(?P<gt>\b(?:greater than|more than|exceeding)\b|>(?!=))|"
    r"(?P<lt>\b(?:less than|fewer than|shorter than)\b|<(?!=))|"
    r"(?P<eq>\b(?:exactly|equal to)\b|=)",
    re.I,
)
OPERATORS = {"ge": ">=", "le": "<=", "gt": ">", "lt": "<", "eq": "="}
CAP = re.compile(r"\b(?:limited to|capped at|cap (?:is|of)|not exceed|at most|maximum of)\b", re.I)
UNCAPPED = re.compile(r"\b(?:uncapped|unlimited|no (?:liability )?cap)\b", re.I)
FEE_BASIS = re.compile(r"\bfees (?:actually )?paid\b", re.I)
NOTICE = re.compile(r"\b(?:written notice|notice in writing|notice)\b", re.I)
CANCELLATION = re.compile(r"\b(?:cancel\w*|non[\s\-\u2010-\u2015]?renew\w*|(?:not|decline to) renew|opt out)\b", re.I)
PENALTY_FREE = re.compile(
    r"\b(?:without (?:incurring )?(?:any )?(?:fees?|penalt(?:y|ies)|charges?)|no (?:early )?(?:cancellation |non.renewal )?(?:fees?|penalt(?:y|ies)|charges?)"
    r"|(?:fee|penalty)[-\s]free)\b",
    re.I,
)
DENIED_CANCELLATION = re.compile(
    r"\b(?:neither|no)\s+.{0,35}?\b(?:may|can)\b|\b(?:cannot|can not|may not|must not|"
    r"shall not|is not|are not)\b.{0,30}?\b(?:cancel\w*|non[- ]renew\w*)\b|"
    r"\b(?:cancel\w*|non[- ]renew\w*)\b.{0,25}?\b(?:is|shall be)\s+(?:prohibited|not permitted)\b|"
    r"\b(?:cancel\w*|non[- ]renew\w*)\b.{0,25}?\b(?:subject to|requires|incurs)\s+"
    r"(?:an? |the )?(?:fee|penalty|charge)\b|\bnot\s+without\s+(?:a |any )?(?:fee|penalty|charge)\b|"
    r"\b(?:cancellation|non[- ]renewal)\s+(?:fee|penalty|charge)\s+(?:applies|is due|is payable)\b", re.I,
)
CANCEL_WITHOUT_PENALTY = re.compile(
    r"\b(?:may|can)\s+(?:also\s+)?(?:elect to\s+)?(?:be\s+)?(?:cancel\w*|non[- ]renew\w*|decline to renew|opt out)\b|"
    r"\b(?:non[- ]renewal|renewal cancellation)\s+(?:is|shall be)\s+"
    r"(?:permitted|allowed|without|penalty[- ]free)\b", re.I,
)
SIMPLE_CANCEL = re.compile(
    r"(?:either party|each party) may (?:also )?cancel (?:the )?renewal without penalty"
    r"|(?:the )?renewal (?:may|can) be cancell?ed without penalty by (?:either|each) party"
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
    scope: Scope
    quantity_text: str


@dataclass(frozen=True)
class Term:
    quantity: Quantity
    quote: str
    span: tuple[int, int]
    scope: Scope
    operator: str = ""
    uncapped: bool = False
    explicit_bound: bool = False


@dataclass(frozen=True)
class NumericResult:
    outcome: str
    detail: str
    quote: str = ""
    term: Term | None = None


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


def _operator(before: str, after: str) -> str:
    suffix = COMPARISON.match(after.lstrip())
    if suffix:
        return OPERATORS[suffix.lastgroup]
    leading = list(COMPARISON.finditer(before))
    return OPERATORS[leading[-1].lastgroup] if leading else ""


def _fee_payer(text: str) -> str:
    match = re.search(
        r"\bfees (?:actually )?paid by\s+(.+?)(?=\s+(?:in|over|during|for|under|within|on)\b|[,.;]|$)",
        text, re.I,
    )
    return canonical(match[1]).removeprefix("the ") if match else ""


def limit_from(rule: Rule) -> tuple[Limit | None, str]:
    subject = topics(rule.text)
    supported = subject.intersection(WINDOWS)
    if not supported or not QUANTITY.search(rule.text):
        return None, ""
    if len(supported) != 1:
        return None, "This rule combines multiple numeric subjects."
    topic = next(iter(supported))
    if re.search(r"\b(?:unless|except|either of|whichever|conditional on|if)\b", rule.text, re.I):
        return None, "A conditional or alternative threshold requires interpretation."
    try:
        amounts = _quantities(rule.text)
    except ValueError as exc:
        return None, str(exc)
    if len(amounts) != 1:
        return None, "The rule has multiple quantities with an unresolved scope."
    amount, match = amounts[0]
    expected_unit = "month" if topic == "liability" else "day"
    if amount.unit != expected_unit or (topic == "liability" and not FEE_BASIS.search(rule.text)):
        return None, "This rule uses an unsupported threshold unit or liability basis."
    before = rule.text[:match.start()]
    after = rule.text[match.end():]
    named_party = party_named(rule.text, topic)
    if topic == "liability" and re.search(r"\bliability(?: cap)?\s+for\b", before, re.I):
        return None, "The rule scopes the cap to a particular type of liability."
    if topic == "payment" and not named_party and not schedule_in(rule.text) and re.search(
        r"\bpayments?(?: terms| period| deadline)?\s+(?:for|on)\b", before, re.I,
    ):
        return None, "The payment rule applies to a qualifying category that needs confirmation."
    if match[1] and _mixed_net_syntax(before, after):
        return None, "The rule mixes Net notation with a separate duration or deadline."
    if re.search(rf"\b(?:{NUMBER})\s*(?:to|and|[-–])\s*$", before, re.I):
        return None, "The rule expresses a range rather than a single supported threshold."
    operator = _operator(before, after)
    if not operator and topic == "payment" and re.search(r"\bwithin\s*$", before, re.I):
        operator = "<="
    if not operator and re.search(r"\b(?:must|shall|should) be\s*$", before, re.I):
        operator = "="
    if not operator:
        return None, "The rule does not specify a supported numeric comparison."
    scope = Scope(
        party=named_party,
        counterparty=_fee_payer(rule.text) if topic == "liability" else (
            payment_recipient(rule.text) if topic == "payment" else ""
        ),
        trigger=event_after(after) if topic == "payment" else "",
        schedule=schedule_in(rule.text) if topic == "payment" else (),
    )
    return Limit(
        topic, operator, amount, bool(re.search(r"\b(?:written notice|notice in writing)\b", rule.text, re.I)),
        scope, match[0],
    ), ""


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
    if "renewal" not in topics(rule.text) or not CANCELLATION.search(rule.text):
        return None
    if not PENALTY_FREE.search(rule.text):
        if re.search(r"\b(?:penalt(?:y|ies)|fees?|charges?)\b", rule.text, re.I):
            return _check("Penalty-free cancellation", State.REVIEW, "The playbook's cancellation fee language needs interpretation.")
        return None
    sentences = [canonical(sentence) for sentence in _sentences(text)]
    if any(CANCELLATION.search(sentence) and DENIED_CANCELLATION.search(sentence) for sentence in sentences):
        return _check("Penalty-free cancellation", State.FAILED, "The text denies penalty-free cancellation or imposes a fee.")
    for sentence in _sentences(text):
        normalized = canonical(sentence)
        if (PENALTY_FREE.search(normalized) and CANCEL_WITHOUT_PENALTY.search(normalized)
                and re.search(WINDOWS["renewal"], normalized, re.I) and not CONDITION.search(normalized)):
            return _check("Penalty-free cancellation", State.PASSED, f"Explicit text found: “{sentence}”")
    return _check(
        "Penalty-free cancellation", State.REVIEW,
        "The playbook requires penalty-free cancellation. This clause does not state that right explicitly.",
    )


def _notice_scope(sentence: str, topic: str, start: int, end: int) -> Scope | None:
    before, after = sentence[:start], sentence[end:]
    if topic == "termination":
        if not re.search(r"\bterminat\w*\s+(?:this agreement\s+)?(?:for convenience|without cause|for any reason)\b",
                         sentence, re.I):
            return None
    else:
        if re.search(r"\bnotice of (?!non[-\u2010-\u2015 ]?renewal\b|cancell?ation\b)\w+", sentence, re.I):
            return None
        if not re.search(
            r"\b(?:non[-\u2010-\u2015 ]?renewal|cancel\w* (?:the )?renewal|"
            r"renew\w*\b[^.;]*\bunless\b[^.;]*\bnotice)\b", sentence, re.I,
        ):
            return None
    # Notice must govern the candidate amount, rather than a distant quantity such as the renewal term.
    if not (NOTICE.search(before) and re.search(r"\b(?:before|prior|in advance)\b", after, re.I)
            or re.match(r"^\s*['’]?\s*(?:of\s+)?(?:written\s+)?notice\b", after, re.I)):
        return None
    subject = "convenience notice" if topic == "termination" else "non-renewal notice"
    return Scope(party_named(sentence, topic), subject=subject)


def _mixed_net_syntax(before: str, after: str) -> bool:
    return bool(re.search(r"\bwithin\s*$", before, re.I) or re.match(
        r"^\s*(?:(?:calendar|business|working)\s+)?days?\b", after, re.I,
    ))


def _terms(clause_text: str, topic: str) -> tuple[list[Term], str]:
    terms: list[Term] = []
    offset = 0
    unit = "month" if topic == "liability" else "day"
    for sentence in _sentences(clause_text):
        offset = clause_text.index(sentence, offset)
        position = offset
        offset += len(sentence)
        if not re.search(WINDOWS[topic], sentence, re.I) and not (
            topic == "payment" and (ACTIVE_PAYMENT.search(sentence) or PASSIVE_PAYMENT.search(sentence))
        ):
            continue
        if topic == "liability":
            scope = Scope(party_named(sentence, topic), _fee_payer(sentence), "liability cap")
            uncapped = UNCAPPED.search(sentence)
            if uncapped:
                if CONDITION.search(sentence) or re.search(r"\b(?:not|never)\s+(?:uncapped|unlimited)\b", sentence, re.I):
                    return [], "An exception or negation may change the liability cap."
                terms.append(Term(Quantity(Decimal(0), unit, ""), sentence,
                                  (position + uncapped.start(), position + uncapped.end()), scope, uncapped=True))
                continue
            if not FEE_BASIS.search(sentence) or not CAP.search(sentence):
                continue
        try:
            amounts = _quantities(sentence)
        except ValueError as exc:
            return [], str(exc)
        if topic == "payment":
            for immediate in IMMEDIATE.finditer(sentence):
                scope = payment_scope(sentence, immediate.start(), immediate.end(), net=False, immediate=True)
                if scope:
                    terms.append(Term(Quantity(Decimal(0), unit, ""), sentence,
                                      (position + immediate.start(), position + immediate.end()), scope, "="))
        for amount, match in amounts:
            if amount.unit != unit:
                continue
            before, after = sentence[:match.start()], sentence[match.end():]
            if re.search(rf"\b(?:{NUMBER})\s*(?:to|and|[-–])\s*$", before, re.I):
                return [], "The applicable sentence states a range rather than a single threshold."
            operator = _operator(before, after) if topic == "liability" else _timing_operator(before, after)
            explicit_bound = operator in {"<=", "<", ">=", ">"}
            if topic == "payment":
                scope = payment_scope(sentence, *match.span(), net=bool(match[1]))
                if not scope:
                    continue
                if match[1] and _mixed_net_syntax(before, after):
                    return [], "Use either Net notation or a duration in days. A mixed expression does not establish a deadline."
                if not operator and re.search(r"\bwithin\s*$", before, re.I):
                    operator = "<="
                if not operator and match[1]:
                    operator = "="
            elif topic in {"termination", "renewal"}:
                scope = _notice_scope(sentence, topic, *match.span())
                if not scope:
                    continue
                if not operator:
                    operator = "<=" if re.search(r"\bwithin\s*$", before, re.I) else ">="
            else:
                operator = operator or "<="
            terms.append(Term(
                amount, sentence, (position + match.start(), position + match.end()), scope, operator,
                explicit_bound=explicit_bound,
            ))
    return terms, ""


def _within_scope(term: Term, scope: Scope) -> bool:
    return (
        (not scope.party or scope.party == term.scope.party)
        and (not scope.counterparty or scope.counterparty == term.scope.counterparty)
        and (not scope.trigger or scope.trigger == term.scope.trigger)
        and set(scope.schedule).issubset(term.scope.schedule)
    )


def _timing_operator(before: str, after: str) -> str:
    suffix = COMPARISON.match(after.lstrip())
    if suffix:
        return OPERATORS[suffix.lastgroup]
    leading = list(COMPARISON.finditer(before))
    if leading and not before[leading[-1].end():].strip():
        return OPERATORS[leading[-1].lastgroup]
    return ""


def _unresolved_context(term: Term, topic: str) -> bool:
    return bool(
        CONDITION.search(term.quote)
        or re.search(r"\bnot (?:be )?(?:limited to|capped at)\b", term.quote, re.I)
        or (topic == "liability" and re.search(r"\bliability (?:solely )?for\b", term.quote, re.I))
        or (topic != "renewal" and re.search(r"\bunless\b", term.quote, re.I))
    )


def numeric_check(clause_text: str, limit: Limit) -> NumericResult:
    terms, problem = _terms(clause_text, limit.topic)
    if problem:
        return NumericResult("unclear", problem)
    matching = [term for term in terms if _within_scope(term, limit.scope)]
    if not matching:
        return NumericResult("unclear", "No comparable obligation was established for the rule's party, subject and timing.")
    if len(matching) != 1:
        return NumericResult("unclear", "Several comparable obligations apply. Confirm which one governs.")
    term = matching[0]
    actual, quote = term.quantity, term.quote
    expected = limit.quantity
    if _unresolved_context(term, limit.topic):
        return NumericResult("unclear", "An exception, cross-reference or narrower obligation may change the threshold.", quote, term)
    if limit.topic == "payment" and any(CONDITION.search(sentence) and re.search(
        r"\b(?:due|pay|payment|invoice|amounts? owing)\b", sentence, re.I,
    ) for sentence in _sentences(clause_text) if sentence != quote):
        return NumericResult("unclear", "Another payment provision may override this timing.", quote, term)
    if term.uncapped:
        outcome = "violates" if limit.operator in {"<=", "<", "="} else "unclear"
        return NumericResult(outcome, "The applicable liability language states that there is no cap.", quote, term)
    if limit.topic in {"termination", "renewal"} and limit.operator in {">=", ">"} and term.operator in {"<=", "<"}:
        return NumericResult("unclear", "The notice window expresses a maximum instead of a minimum.", quote, term)
    if term.explicit_bound and (
        limit.operator == "=" or (limit.operator[0] != term.operator[0] and limit.topic != "liability")
    ):
        return NumericResult("unclear", "The clause states a range or one-sided bound with a different direction from the rule.", quote, term)
    if actual.basis != expected.basis and "business" in (actual.basis, expected.basis):
        return NumericResult("unclear", "The rule and clause use different business/calendar day bases.", quote, term)
    if limit.written and not re.search(r"\b(?:written notice|notice in writing)\b", quote, re.I):
        return NumericResult("unclear", "The rule calls for written notice. Confirm the notice method.", quote, term)
    comparisons = {
        "<=": actual.value <= expected.value, ">=": actual.value >= expected.value,
        "<": actual.value < expected.value, ">": actual.value > expected.value,
        "=": actual.value == expected.value,
    }
    passed = comparisons[limit.operator]
    actual_operator = ""
    if term.explicit_bound and term.operator[0] == limit.operator[0]:
        actual_operator = term.operator + " "
        if term.operator == limit.operator and term.operator in {"<", ">"} and actual.value == expected.value:
            passed = True
    detail = f"{actual_operator}{actual.value} {actual.unit}(s) against {limit.operator} {expected.value} {expected.unit}(s)."
    if limit.topic == "liability":
        detail += " Both values use fees paid."
    return NumericResult("aligned" if passed else "violates", detail, quote, term)


def _disjoint(first: Term, second: Term) -> bool:
    lower = [(term.quantity.value, term.operator != ">") for term in (first, second)
             if term.operator in {">=", ">", "="}]
    upper = [(term.quantity.value, term.operator != "<") for term in (first, second)
             if term.operator in {"<=", "<", "="}]
    return any(low > high or (low == high and not (includes_low and includes_high))
               for low, includes_low in lower for high, includes_high in upper)


def document_conflicts(clauses: list[Clause]) -> dict[str, list[Check]]:
    buckets: dict[tuple, list[tuple[Clause, Term]]] = {}
    for clause in clauses:
        body = re.sub(r"^\d+(?:\.\d+)*[.)]?\s+", "", clause.text)
        title, _, rest = body.partition(".")
        heading = ""
        if rest.strip() and len(title.split()) <= 8 and not re.search(
            r"\b(?:shall|must|may|will|are|is|payable|due)\b", title, re.I,
        ):
            heading = canonical(title)
        if re.fullmatch(r"(?:(?:fees|billing|invoices?)(?: and payment)?|payments?(?: (?:terms|timing|schedule))?)", heading):
            heading = ""
        for topic in WINDOWS:
            terms, _ = _terms(clause.text, topic)
            for term in terms:
                if term.uncapped or not term.operator or _unresolved_context(term, topic):
                    continue
                if topic == "payment" and not term.scope.trigger:
                    continue
                start, end = term.span
                # Match the surrounding obligation as well as its party and event. Different
                # invoice classes, triggers or conditions stay in separate groups.
                quote_start = clause.text.rfind(term.quote, 0, start + len(term.quote) + 1)
                before = clause.text[quote_start:start]
                after = clause.text[end:quote_start + len(term.quote)]
                nearby = COMPARISON.sub("", before) + " <duration> " + COMPARISON.sub("", after)
                nearby = re.sub(r"\b(?:within|exactly)\s*(?=<duration>)", "", nearby, flags=re.I)
                if topic == "payment":
                    nearby = re.sub(r"\b(?:due|payable)\b", "payable", nearby, flags=re.I)
                key = (
                    topic, term.scope, canonical(nearby), heading,
                    term.quantity.unit, term.quantity.basis or ("calendar" if term.quantity.unit == "day" else ""),
                )
                buckets.setdefault(key, []).append((clause, term))
    conflicts: dict[str, list[Check]] = {}
    for key, group in buckets.items():
        for (left, first), (right, second) in combinations(group, 2):
            if left.id == right.id or not _disjoint(first, second):
                continue
            for clause, other, original, competing in ((left, right, first, second), (right, left, second, first)):
                conflicts.setdefault(clause.id, []).append(_check(
                    "Document consistency", State.REVIEW,
                    f"Incompatible {key[0]} timing in sections {clause.number} and {other.number}. "
                    f"“{original.quote}” conflicts with “{competing.quote}” on the matching obligation.",
                ))
    return conflicts


def _evidence_relevant(obs: Observation, rule: Rule, limit: Limit | None, numeric: NumericResult | None) -> bool:
    if numeric and numeric.term and numeric.outcome in {"aligned", "violates"}:
        if limit and limit.topic == "renewal" and obs.disposition == "deviation" and numeric.outcome == "aligned":
            if CANCELLATION.search(obs.clause_quote) and CANCELLATION.search(obs.rule_quote):
                return True
        quote = canonical(obs.clause_quote)
        checked = canonical(numeric.quote)
        same_context = quote in checked or checked in quote
        if numeric.term.uncapped:
            amount_relevant = bool(UNCAPPED.search(quote))
        elif numeric.term.quantity.value == 0 and IMMEDIATE.search(checked):
            amount_relevant = bool(IMMEDIATE.search(quote))
        else:
            try:
                amount_relevant = any(quantity == numeric.term.quantity for quantity, _ in _quantities(quote))
            except ValueError:
                amount_relevant = False
        return same_context and amount_relevant and bool(limit and canonical(limit.quantity_text) in canonical(obs.rule_quote))
    shared = topics(rule.text) & topics(obs.clause_quote) & topics(obs.rule_quote)
    obligation = r"\b(?:shall|must|should|may|required|requires|remains?|owned by|governed by|liable|due|payable|will|may not|no obligation)\b"
    return bool(shared and re.search(obligation, obs.clause_quote, re.I)
                and re.search(obligation, obs.rule_quote, re.I))


def _check(name: str, state: State, detail: str) -> Check:
    return Check(name=name, state=state, detail=detail)


def assess_pair(clause: Clause, rule: Rule, obs: Observation | None, duplicate: bool = False) -> Finding | None:
    scope, scope_detail = applicability(clause.text, rule)
    limit, ambiguity = limit_from(rule)
    numeric = numeric_check(clause.text, limit) if limit and scope == State.PASSED else None
    cancellation = cancellation_check(clause.text, rule) if scope == State.PASSED else None
    cancellation_missing = bool(cancellation and cancellation.state != State.PASSED)
    if not obs and not (numeric or ambiguity or scope == State.REVIEW or cancellation_missing):
        return None
    if not obs and numeric and numeric.outcome == "aligned" and not cancellation_missing:
        return None
    clause_valid = bool(obs and len(obs.clause_quote) >= 8 and obs.clause_quote in clause.text)
    rule_valid = bool(obs and len(obs.rule_quote) >= 8 and obs.rule_quote in rule.text)
    relevant = bool(obs and clause_valid and rule_valid and _evidence_relevant(obs, rule, limit, numeric))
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
    if obs and obs.disposition == "aligned" and relevant and scope == State.PASSED:
        if not duplicate and not ambiguity and not cancellation_missing and (not numeric or numeric.outcome == "aligned"):
            return None

    checks = [_check("Rule applicability", scope, scope_detail)]
    if obs:
        checks.insert(0, _check(
            "Exact evidence", State.PASSED if clause_valid and rule_valid else State.FAILED,
            "Both quotes appear verbatim at the cited IDs." if clause_valid and rule_valid
            else "At least one quote could not be found verbatim at its cited ID.",
        ))
        if clause_valid and rule_valid:
            checks.insert(1, _check(
                "Evidence relevance", State.PASSED if relevant else State.REVIEW,
                "The quoted text addresses the compared obligation." if relevant
                else "The quotes do not establish the applicable obligation or threshold.",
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

    risk = obs.risk if obs and relevant and not conflict else ""
    severity = obs.severity if risk and obs and obs.disposition != "aligned" and scope == State.PASSED else Severity.UNASSESSED
    blocked = (obs and not relevant) or conflict or scope != State.PASSED or bool(ambiguity)
    needs_context = bool(obs and obs.disposition == "uncertain") or bool(numeric and numeric.outcome == "unclear")
    if numeric and numeric.outcome == "violates" and not blocked and not needs_context:
        confidence = Confidence.VERIFIED
        risk = f"The stated threshold falls outside the playbook requirement. {numeric.detail}"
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


def _masked(text: str, spans: set[tuple[int, int]]) -> str:
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + " <verified duration> " + text[end:]
    return text


def numeric_edit_guidance(clause: Clause, rule: Rule) -> dict[str, str] | None:
    """Give the drafter a format-preserving value for a simple, verified duration."""
    limit, _ = limit_from(rule)
    if not limit or limit.quantity.value != limit.quantity.value.to_integral_value():
        return None
    comparison = numeric_check(clause.text, limit)
    term = comparison.term
    if comparison.outcome != "violates" or not term or term.uncapped:
        return None
    original = clause.text[slice(*term.span)]
    amount = re.fullmatch(r"(net[\s-]*)?(\d+)([\s-]*(?:(?:calendar|business|working)\s+)?(?:days?|months?))?", original, re.I)
    if not amount or (not amount[1] and not amount[3]) or (term.explicit_bound and term.operator in {">", "<"}):
        return None
    value = int(limit.quantity.value) + {">": 1, "<": -1}.get(limit.operator, 0)
    if value < 0:
        return None
    suffix = amount[3] or ""
    if suffix:
        suffix = suffix.rstrip("sS") + ("" if value == 1 else "S" if suffix.isupper() else "s")
    return {"rule_id": rule.id, "original_quantity": original, "replacement_quantity": f"{amount[1] or ''}{value}{suffix}"}


def _without_added_cancellation(text: str) -> str:
    retained = []
    for sentence in _sentences(text):
        simple = re.sub(
            r"\s+(?:upon|by)\s+(?:giving|providing)\s+(?:such|the required)\s+(?:written\s+)?notice$",
            "", canonical(sentence).rstrip("."),
        )
        if not SIMPLE_CANCEL.fullmatch(simple):
            retained.append(sentence)
    return " ".join(retained)


def check_replacement(clause: Clause, replacement: str, rules: list[Rule], targeted_ids: set[str]) -> list[Check]:
    checks = []
    if not replacement or replacement.strip() == clause.text.strip():
        return [_check("Replacement language", State.FAILED, "The draft is empty or identical to the original.")]
    if XML_UNSAFE.search(replacement):
        return [_check("Replacement language", State.FAILED, "The draft contains characters that cannot be exported to Word.")]
    if re.search(r"\[[^\]]+\]|\b(?:TBD|TBC|to be agreed|to be determined|mutually agree[d]? (?:upon )?(?:jurisdiction|venue))\b", replacement, re.I):
        checks.append(_check("Draft completeness", State.REVIEW, "The replacement contains an unresolved term or placeholder."))
    original_spans: set[tuple[int, int]] = set()
    replacement_spans: set[tuple[int, int]] = set()
    cancellation_added = False
    unverified_targets = set(targeted_ids)
    for rule in rules:
        added_for_rule = False
        if applicability(clause.text, rule)[0] != State.PASSED:
            continue
        if rule.id in targeted_ids:
            cancellation = cancellation_check(replacement, rule)
            if cancellation:
                checks.append(cancellation.model_copy(update={"name": f"Draft cancellation · {rule.id}"}))
                original = cancellation_check(clause.text, rule)
                if original and original.state == State.REVIEW and cancellation.state == State.PASSED:
                    renewal_notices, _ = _terms(clause.text, "renewal")
                    if len(renewal_notices) == 1 and renewal_notices[0].scope.party == "either party" and (
                        canonical(_without_added_cancellation(replacement)) != canonical(replacement)
                    ):
                        added_for_rule = True
                        cancellation_added = True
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
        if rule.id in targeted_ids and after.outcome == "aligned":
            if before.outcome == "violates" and before.term and after.term and not before.term.uncapped:
                original_spans.add(before.term.span)
                replacement_spans.add(after.term.span)
                unverified_targets.discard(rule.id)
            elif before.outcome == "aligned" and added_for_rule:
                unverified_targets.discard(rule.id)
        checks.append(_check(
            f"Draft threshold · {rule.id}",
            {"aligned": State.PASSED, "violates": State.FAILED, "unclear": State.REVIEW}[after.outcome],
            after.detail,
        ))
    if any(check.state != State.PASSED for check in checks):
        return checks
    original_text = _masked(clause.text, original_spans)
    replacement_text = _masked(replacement, replacement_spans)
    if cancellation_added:
        replacement_text = _without_added_cancellation(replacement_text)
    if canonical(original_text) != canonical(replacement_text) or unverified_targets:
        checks.append(_check(
            "Draft preservation", State.REVIEW,
            "The draft changes wording beyond the verified obligation. Confirm the parties’ roles, retained terms and any additions.",
        ))
    return checks
