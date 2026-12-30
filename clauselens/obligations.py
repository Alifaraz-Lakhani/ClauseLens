"""Recognize the parties and timing language used by the local checks."""

import re
from dataclasses import dataclass

TYPOGRAPHY = str.maketrans("‘’‐‑‒–—", "''-----")
ROLE = (
    r"buyer|seller|customer|vendor|supplier|provider|service provider|client|contractor|"
    r"licensee|licensor|recipient|reseller|distributor|purchaser|employer|employee|"
    r"tenant|landlord|company|consultant|each party|either party|both parties"
)
ACTOR = rf"(?:{ROLE}|(?-i:[A-Z][\w&'-]*(?:\s+[A-Z][\w&'-]*){{0,3}}))"
PAYMENT_OBJECT = r"(?:invoices?|invoiced amounts?|amounts? due|amounts? owing|payments?|fees)"
ACTIVE_PAYMENT = re.compile(
    rf"\b(?:the\s+)?(?P<party>{ACTOR})\s+(?:shall|must|will|agrees to|is required to)\s+pay\b",
    re.I,
)
PASSIVE_PAYMENT = re.compile(
    rf"\b(?:(?P<issuer>{ACTOR})'s\s+)?(?P<object>{PAYMENT_OBJECT}|amounts?)\s+"
    r"(?:(?:is|are|shall be|must be|becomes?)\s+)?(?:due|payable)\b",
    re.I,
)
NET_PAYMENT = re.compile(rf"\b(?:{PAYMENT_OBJECT}|payment terms)\b", re.I)
LIABILITY_PARTY = re.compile(
    rf"\b(?:the\s+)?(?P<party>{ACTOR})(?:'s\s+|\s+)(?:(?:total|aggregate|maximum)\s+)?liability\b|"
    rf"\bliability\s+of\s+(?:the\s+)?(?P<owner>{ACTOR})\b|"
    rf"\b(?:the\s+)?(?P<uncapped>{ACTOR})\s+(?:(?:shall|will)\s+have|has)\s+no\s+(?:liability\s+)?cap\b",
    re.I,
)
SCHEDULE = re.compile(
    r"\b(?:setup|installation|implementation|upfront|advance|deposit|milestone|instal+ment|recurring|"
    r"subscription|monthly|quarterly|annual|final|initial|first|last|interim|renewal|disputed|undisputed)\b",
    re.I,
)
CONDITION = re.compile(
    r"\b(?:if|except|unless otherwise|subject to|provided that|notwithstanding|whichever|in the event|"
    r"to the extent|solely|only|other than)\b", re.I,
)
TIMING_CUE = re.compile(
    r"\b(?:within|exactly|at least|at most|no more than|no less than|not less than|not more than|"
    r"greater than(?: or equal to)?|less than(?: or equal to)?|more than|no later than|no earlier than|"
    r"after|before|in|on)\s*$|(?:[<>]=?|[≤≥=])\s*$", re.I,
)
TRIGGER = re.compile(r"^\s*(?:of|after|from|following|before|prior to)\s+(?P<event>[^.,;]+)", re.I)
IMMEDIATE = re.compile(r"\b(?:immediately(?:\s+(?:on|upon)\s+receipt)?|(?:on|upon)\s+receipt)\b", re.I)


@dataclass(frozen=True)
class Scope:
    party: str = ""
    counterparty: str = ""
    subject: str = ""
    trigger: str = ""
    schedule: tuple[str, ...] = ()


def canonical(text: str) -> str:
    return " ".join(text.translate(TYPOGRAPHY).casefold().split())


def _party(text: str | None) -> str:
    name = canonical(text or "").removeprefix("the ")
    if name in {"aggregate", "total", "maximum", "limitation"}:
        return ""
    return "either party" if name in {"each party", "both parties"} else name


def party_named(text: str, topic: str) -> str:
    text = text.translate(TYPOGRAPHY)
    if topic == "liability":
        match = LIABILITY_PARTY.search(text)
        if match:
            return _party(match["party"] or match["owner"] or match["uncapped"])
        return ""
    if topic == "payment":
        active = ACTIVE_PAYMENT.search(text)
        if active:
            return _party(active["party"])
        match = re.search(
            rf"\b(?:the\s+)?({ACTOR})(?:'s\s+|\s+)payment (?:period|terms|deadline)\b|"
            rf"\bpayment (?:period|terms|deadline)\s+(?:for|of|by)\s+(?:the\s+)?({ACTOR})\b",
            text, re.I,
        )
        return _party((match[1] or match[2]) if match else None)
    action = r"terminat\w*" if topic == "termination" else r"(?:non[- ]renew\w*|cancel\w*|giv\w*|provid\w*)"
    match = re.search(
        rf"\b(?:the\s+)?({ACTOR})\s+(?:(?:may|shall|must|can|will)\s+)?{action}\b",
        text, re.I,
    )
    return _party(match[1] if match else None)


def payment_recipient(text: str) -> str:
    text = text.translate(TYPOGRAPHY)
    issuer = re.search(rf"\b({ACTOR})'s\s+{PAYMENT_OBJECT}\b", text, re.I)
    recipient = re.search(rf"\b(?:pay|paid)\b[^,.;]*?\bto\s+(?:the\s+)?({ACTOR})\b", text, re.I)
    return _party(recipient[1] if recipient else issuer[1] if issuer else None)


def event_after(text: str) -> str:
    match = TRIGGER.match(text)
    if not match:
        return ""
    event = canonical(match["event"]).removeprefix("the ")
    if re.fullmatch(r"receipt(?: of (?:the |an? )?invoices?)?|invoice receipt", event):
        return "invoice receipt"
    return event


def schedule_in(text: str) -> tuple[str, ...]:
    return tuple(sorted(set(SCHEDULE.findall(text.casefold()))))


def payment_scope(sentence: str, start: int, end: int, *, net: bool, immediate: bool = False) -> Scope | None:
    """Bind a candidate duration to the payment predicate in the same sentence."""
    text = sentence.translate(TYPOGRAPHY)
    before, after = text[:start], text[end:]
    active = list(ACTIVE_PAYMENT.finditer(before))
    passive = list(PASSIVE_PAYMENT.finditer(before))
    match = max(active + passive, key=lambda item: item.end(), default=None)
    if not match:
        if not net or not NET_PAYMENT.search(before) or re.search(r"\b(?:disputes?|interest|late|discount)\b", before, re.I):
            return None
        return Scope(subject="payment", trigger=event_after(after) or "net invoice term", schedule=schedule_in(text))
    gap = before[match.end():]
    if re.search(r"[,;]|\b(?:and|or|but|shall|must|disputes?|interest|discount|penalt\w*|not|withhold)\b", gap, re.I):
        return None
    if not (net or immediate or TIMING_CUE.search(gap) or (not gap.strip() and match.re == PASSIVE_PAYMENT)):
        return None
    if match.re == ACTIVE_PAYMENT:
        party = _party(match["party"])
        issuer = re.search(rf"\b(?:the\s+)?({ACTOR})'s\s+{PAYMENT_OBJECT}\b", gap, re.I)
        recipient = re.search(rf"\bto\s+(?:the\s+)?({ACTOR})(?=\s+(?:within|exactly|on|upon|no|at|after|before|greater|less|in)\b|\s*$)", gap, re.I)
        counterparty = _party(recipient[1] if recipient else issuer[1] if issuer else None)
        subject = "invoices" if re.search(r"\binvoic\w*\b", gap, re.I) else "payment"
    else:
        payer = re.search(rf"\bby\s+(?:the\s+)?({ACTOR})\b", gap, re.I)
        party = _party(payer[1] if payer else None)
        counterparty = _party(match["issuer"])
        subject = "invoices" if "invoic" in match["object"].lower() else canonical(match["object"])
    trigger = "invoice receipt" if immediate and re.search(r"\breceipt\b", text[start:end], re.I) else event_after(after)
    if net and not trigger:
        trigger = "net invoice term"
    return Scope(party, counterparty, subject, trigger, schedule_in(text))
