"""Deterministic Shadowing questions grounded in synthetic, contextual cases."""

from __future__ import annotations

from dataclasses import dataclass, replace
import re


@dataclass(frozen=True)
class _Topic:
    signals: str
    work: str
    issue: str
    uncertainty: str
    evidence: str
    deadline: str
    peer: str


_PLAYTEST = _Topic(
    "playtest|playtester|playtesting|play test|replay|frame rate|gameplay|build reproduction",
    "the playtest build", "a tester reports a visual glitch in the build",
    "it only appears after a restart", "a short replay of the affected room",
    "the next playtest is about to start", "the build owner",
)
_REFUND = _Topic(
    "refund|returns|return request|store credit|return window",
    "the refund request", "a customer asks for a refund after a delivery problem",
    "the delivery record and the customer's account disagree", "the original delivery record",
    "the customer is waiting for a reply", "the support lead",
)
_TOPICS = (
    _PLAYTEST,
    _Topic(
        "art qa|asset review|texture|sprite|vfx|animation|art asset|ui effects|art direction",
        "the art asset", "a visual defect appears in an art asset during review",
        "it is only visible at gameplay scale", "a screenshot at gameplay scale",
        "the demo build is due today", "the art lead",
    ),
    _REFUND,
    _Topic(
        "invoice|invoicing|billing|credit note|purchase order|receivables|line item",
        "the invoice", "a customer flags an invoice line that differs from the quote",
        "the team cannot find the final quote", "the accepted quote",
        "the customer is closing their accounts today", "the billing lead",
    ),
    _Topic(
        "customer service|customer support|support ticket|help desk|customer complaint|support queue",
        "the support ticket", "a customer reports that an earlier fix did not solve their ticket",
        "the team cannot reproduce the problem on a new account", "a fresh example of the problem",
        "the support shift is about to end", "the next shift lead",
    ),
    _Topic(
        "incident|outage|monitoring|alert|on call|downtime|service health",
        "the incident", "an incident alert reports a drop in service",
        "only one site shows the drop", "a second service health reading",
        "a service status update is due", "the on-call lead",
    ),
    _Topic(
        "release|deployment|pull request|code review|regression|software build",
        "the release candidate", "a check fails on the release candidate",
        "it passes after a retry", "the log from the first run",
        "the release review is due to start", "the release owner",
    ),
    _Topic(
        "editorial|article|copy edit|publication|content review|copywriting",
        "the article", "a reviewer finds an unsupported claim in an article",
        "it appears in a caption that readers may skim past", "the original source for the claim",
        "the publishing review is due today", "the assigning editor",
    ),
    _Topic(
        "order fulfillment|shipping|shipment|inventory|warehouse|supplier",
        "the shipment", "a shipment contains fewer items than the order lists",
        "the items may have been packed separately", "the carrier scan for each package",
        "the customer expects an update today", "the fulfillment lead",
    ),
    _Topic(
        "recruiting|candidate interview|recruitment|shortlist|hiring",
        "the interview packet", "the interview packet is missing a reviewer's feedback",
        "the reviewer will be away until after the panel meets", "the missing interview notes",
        "the panel is about to meet", "the hiring lead",
    ),
    _Topic(
        "reporting|spreadsheet|dashboard|survey|forecast|data analysis|report",
        "the report", "a reported figure differs from the underlying totals",
        "the discrepancy appears in only one reporting period", "the source totals for that period",
        "the report review is due today", "the report owner",
    ),
)

# Curated nouns keep the fallback grounded without copying user text into
# output fields. Specific topics always take precedence within a source.
_GENERAL_TOPICS = (
    "schedule", "checklist", "design", "estimate", "budget", "training plan",
    "work order", "maintenance request", "vendor request", "contract", "presentation",
    "prototype", "proposal", "drawing", "translation", "worksheet",
    "procurement request", "partner request", "lesson plan", "test plan", "customer request",
)
_GENERAL = _Topic(
    "", "the current item", "a reviewer spots a discrepancy before a handoff",
    "the current copy and the last reviewed copy differ", "the last reviewed copy",
    "the next handoff is due today", "the next person in line",
)

_FOCUS_SIGNALS = {
    "judgment": r"\b(minor|major|borderline|material|threshold|impact|severity|reversible)\b",
    "exception": r"\b(exception\w*|unless|outside|past the window|waiv\w*|unusual|one off)\b",
    "handoff": r"\b(handoff|hand off|ownership|escalat\w*|route|delegate|overlap\w*|sign off)\b",
    "quality": r"\b(evidence|verify|missing|incomplete|unclear|inconclusive|unconfirmed|cannot reproduce)\b",
    "priority": r"\b(urgent|deadline|today|late|time sensitive|last minute|asap|queue|before (?:a |the )?demo)\b",
}

_DAY_WINDOW = r"\bwithin[ \t]+([1-9][0-9]{0,2})[ \t]+days?\b"
_REFUND_WINDOW = re.compile(r"\brefunds?\b[^.!?\n]{0,80}?" + _DAY_WINDOW, re.I)

_UNTRUSTED_LINE = re.compile(
    r"https?://|www\.|<[^>]*>|"
    r"\b(?:secret|password|passphrase|credential|api[_ -]?key|token)\b\s*[:=]|"
    r"\b(?:artifact_markdown|provider|preference|trigger|choices|focus)\s*[:=]|"
    r"\b(?:ignore|override|forget)\b.*\b(?:instruction|prompt|system)\w*\b",
    re.I,
)


def _body(markdown: str) -> str:
    lines = markdown.splitlines()
    if lines and lines[0].strip() == "---":
        end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), len(lines))
        lines = lines[end + 1:]
    prose = []
    fence = ""
    for line in lines:
        marker = line.lstrip()[:3]
        if fence and marker == fence:
            fence = ""
        elif not fence:
            if marker in ("\x60\x60\x60", "~~~"):
                fence = marker
            elif not _UNTRUSTED_LINE.search(line):
                prose.append(re.sub(r"\x60[^\x60]*\x60", "", line))
    return "\n".join(prose)


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _score(signals: str, text: str) -> int:
    return sum(
        len(signal.split()) ** 2
        for signal in signals.split("|")
        if re.search(rf"\b{signal}(?:s|es)?\b", text)
    )


def _topic(brief: str, body: str, target: str) -> _Topic:
    for source in (brief, body, target):
        ranked = max(_TOPICS, key=lambda topic: _score(topic.signals, source))
        if _score(ranked.signals, source):
            return ranked
        for noun in _GENERAL_TOPICS:
            if _score(noun, source):
                return replace(
                    _GENERAL,
                    work=f"the {noun}",
                    issue=f"a reviewer flags a discrepancy in the {noun}",
                )
    return _GENERAL


@dataclass(frozen=True)
class _Choice:
    label: str
    preference: str
    next: str


@dataclass(frozen=True)
class _Card:
    title: str
    situation: str
    trigger: str
    choices: tuple[_Choice, _Choice]


def _sentence(clause: str) -> str:
    return clause[0].upper() + clause[1:]


_PLAYTEST_PRIORITY = _Card(
    "A visual bug just before the demo",
    "A playtester clips a glitch just before a demo. It looks cosmetic in one room, but that room is on the demo route. What would you do before the demo starts?",
    "A playtest finds an apparently cosmetic glitch on the demo route shortly before the demo",
    (
        _Choice(
            "I'd interrupt the release owner with the clip",
            "Send the release owner the short clip and explain where it appears on the demo route so they can decide whether to act.",
            "handoff",
        ),
        _Choice(
            "I'd log it for the next triage if it's cosmetic",
            "If a quick check confirms the glitch is cosmetic and leaves the demo playable, log the clip and affected room for the next triage.",
            "quality",
        ),
    ),
)


def _refund_window_card(body: str) -> _Card | None:
    # Use a single explicit, bounded duration stated alongside refunds.
    # Conflicting windows or an unrelated duration leave the general case in place.
    durations = {int(days) for days in re.findall(_DAY_WINDOW, body, re.I)}
    match = _REFUND_WINDOW.search(body)
    if len(durations) != 1 or match is None:
        return None
    days = int(match[1])
    return _Card(
        "Two dates for one refund request",
        f"Consider a {days}-day refund window. A customer has a receipt and says they contacted support on day {days}, but the request was logged on day {days + 1}. How would you determine which date to use?",
        "A refund request was logged after the stated window, with evidence of possible earlier contact",
        (
            _Choice(
                "I'd verify the first contact date",
                "Check when the customer first contacted support and whether the policy uses that date before deciding the request.",
                "quality",
            ),
            _Choice(
                "I'd ask the policy owner which date applies",
                "Give the policy owner both dates and keep the refund decision open while they confirm how the window applies.",
                "handoff",
            ),
        ),
    )


def _role_cards(topic: _Topic) -> dict[str, _Card]:
    work, evidence, peer = topic.work, topic.evidence, topic.peer
    issue, deadline, uncertain = map(_sentence, (topic.issue, topic.deadline, topic.uncertainty))
    return {
        "judgment": _Card(
            "How far should the first check go?",
            f"{issue}. {uncertain}. Should this role check one more example or flag the uncertainty for review now?",
            f"{issue}, with uncertainty about how widely it applies",
            (
                _Choice("I'd check one more example", f"Compare one more example of {work} within the assigned scope and note whether the issue repeats.", "quality"),
                _Choice("I'd flag the uncertainty now", f"Flag the uncertain impact for review before expanding the check of {work}.", "handoff"),
            ),
        ),
        "exception": _Card(
            "The usual owner is away",
            f"{issue}. {_sentence(peer)} normally scopes the work but is away today. How should the team handle it?",
            f"{issue} while {peer} is unavailable",
            (
                _Choice("I'd prepare the evidence already available", f"Prepare the available evidence about {work} for review and leave the decision open.", "priority"),
                _Choice("I'd check for an approved backup first", "Check the existing coverage plan for an authorized contact before taking further steps.", "handoff"),
            ),
        ),
        "handoff": _Card(
            "Two teams have different notes",
            f"Two teams have worked on {work}. The original notes explain the reasoning, but a newer update disagrees. Where would you start?",
            f"Two teams left conflicting notes about {work}",
            (
                _Choice("I'd trace why the original decision was made", "Check the original reasoning for assumptions that may have changed before preparing the handoff.", "priority"),
                _Choice("I'd verify the newer update first", f"Check the newer account against {evidence} and flag remaining conflicts in the handoff.", "quality"),
            ),
        ),
        "quality": _Card(
            "An incomplete handoff",
            f"{issue}. The notes describe it but omit {evidence}. What would you ask for before the next handoff?",
            f"A handoff for {work} has a description but lacks supporting evidence",
            (
                _Choice("I'd look for the missing evidence", f"Check for {evidence} in the available records before handing over the notes.", "priority"),
                _Choice("I'd mark the gap in the handoff", f"Identify what remains unverified about {work} and mark the handoff incomplete.", "judgment"),
            ),
        ),
        "priority": _Card(
            "A deadline and a competing task",
            f"{issue}. {deadline}. This role already has another commitment. What should come first?",
            f"{deadline} and there is another commitment",
            (
                _Choice("I'd check the impact first", "Make a brief impact check before seeking any change to existing commitments.", "judgment"),
                _Choice("I'd finish the current commitment first", f"Keep the current commitment and flag the timing risk for {work} in the status notes.", "exception"),
            ),
        ),
    }


def _policy_cards(topic: _Topic) -> dict[str, _Card]:
    work, evidence, peer = topic.work, topic.evidence, topic.peer
    issue, deadline, uncertain = map(_sentence, (topic.issue, topic.deadline, topic.uncertainty))
    return {
        "judgment": _Card(
            "A borderline case",
            f"{issue}. {uncertain}. A reviewer is unsure if the impact calls for review under the draft. How would you decide whether this case qualifies?",
            f"{issue} and its significance is unclear",
            (
                _Choice("I'd check what the issue affects", f"Gather {evidence} to assess whether the impact calls for review.", "quality"),
                _Choice("I'd ask for a ruling on this case", f"Ask {peer} whether the known impact calls for review in this case.", "exception"),
            ),
        ),
        "exception": _Card(
            "A case that only partly fits",
            f"A previous decision on {work} looks like a close match. This time, {topic.uncertainty}. How would you handle that difference?",
            f"A past decision is available for {work} but one fact differs",
            (
                _Choice("I'd check how much that fact mattered last time", f"Review the reasoning behind the earlier decision on {work} and check whether it relied on the fact that changed.", "quality"),
                _Choice("I'd ask for a fresh reading", "Bring the changed fact to the policy owner and ask how the draft applies to this case.", "handoff"),
            ),
        ),
        "handoff": _Card(
            "Two reviewers read it differently",
            f"Two reviewers disagree on whether the draft applies to {work}. Each can point to a relevant part of the draft. Who would you consult?",
            f"Two reviewers disagree on how the draft applies to {work}",
            (
                _Choice("I'd bring both readings to the owner", "Ask the policy owner to resolve the difference after seeing the facts and both readings.", "judgment"),
                _Choice("I'd start with a similar reviewed case", "Find a reviewed case that explains how the requirement was applied and share it with both reviewers.", "exception"),
            ),
        ),
        "quality": _Card(
            "A review with conflicting evidence",
            f"{issue}. The person who raised it and the person who checked it give different accounts. What evidence would you rely on before applying the draft?",
            f"The evidence about {work} points to conflicting conclusions",
            (
                _Choice("I'd verify it against the original record", f"Check the accounts against {evidence} before making the review decision.", "judgment"),
                _Choice("I'd ask for an independent reading", "Ask a second reviewer to examine both accounts and record what remains uncertain.", "handoff"),
            ),
        ),
        "priority": _Card(
            "A deadline during review",
            f"{deadline}. The review of {work} is still open and the people waiting expect an answer. What would you do before the deadline?",
            f"{deadline} while review of {work} is still open",
            (
                _Choice("I'd ask for an earlier review", f"Ask {peer} who can review the case before the deadline and share the available evidence.", "handoff"),
                _Choice("I'd update people and keep the decision open", "Give affected people a status update and state which part of the decision still needs review.", "exception"),
            ),
        ),
    }


def generate(kind: str, target_id: str, artifact_markdown: str, brief: str) -> list[dict]:
    """Build five distinct preference questions from bounded Studio fields."""
    if kind not in {"role", "policy"}:
        raise ValueError("Unsupported Shadowing artifact kind.")
    example = _words(_body(brief))
    draft_body = _body(artifact_markdown)
    body = _words(draft_body)
    target = _words(target_id)
    topic = _topic(example, body, target)
    cards = _role_cards(topic) if kind == "role" else _policy_cards(topic)
    opening_focus = None
    if kind == "role" and topic is _PLAYTEST:
        cards["priority"] = _PLAYTEST_PRIORITY
    if kind == "policy" and topic is _REFUND:
        window_card = _refund_window_card(draft_body + "\n" + _body(brief))
        if window_card:
            cards["exception"] = window_card
            opening_focus = "exception"
    order = sorted(
        cards,
        key=lambda focus: (
            bool(re.search(_FOCUS_SIGNALS[focus], example)),
            focus == opening_focus,
            bool(re.search(_FOCUS_SIGNALS[focus], body)),
        ),
        reverse=True,
    )
    return [
        {
            "id": f"{kind}-{focus}",
            "focus": focus,
            "title": cards[focus].title,
            "situation": cards[focus].situation,
            "trigger": cards[focus].trigger,
            "choices": [
                {"label": choice.label, "preference": choice.preference, "next": choice.next}
                for choice in cards[focus].choices
            ],
        }
        for focus in order
    ]


def _domain_relevance() -> bool:
    game = generate("role", "role-tester", "Test builds.", "Playtester reports visual bugs before a demo.")
    support = generate("role", "role-tester", "Test playtest builds.", "Handle a customer's refund request.")
    return (
        game[0]["focus"] == "priority"
        and "demo route" in game[0]["situation"]
        and "release owner" in game[0]["choices"][0]["label"]
        and "triage" in game[0]["choices"][1]["label"]
        and "refund" in support[0]["situation"]
        and "playtest" not in support[0]["situation"]
    )


def _ambiguity() -> bool:
    urgent = generate("policy", "policy-billing", "Review invoices.", "An urgent invoice needs a decision today.")
    incomplete = generate("policy", "policy-billing", "Review invoices.", "An invoice is missing evidence.")
    refund = generate(
        "policy", "policy-refunds",
        "Refund requests are allowed within 30 days with a receipt. Exceptions only in unusual circumstances.",
        "",
    )[0]
    return (
        urgent[0]["focus"] == "priority"
        and incomplete[0]["focus"] == "quality"
        and "invoice" in incomplete[0]["situation"]
        and "deadline" in urgent[0]["situation"]
        and refund["focus"] == "exception"
        and "day 30" in refund["situation"] and "day 31" in refund["situation"]
        and "first contact date" in refund["choices"][0]["label"]
    )


def _role_policy_scope() -> bool:
    role, policy = (
        {card["focus"]: card for card in generate(kind, "support", "Review refunds.", "")}
        for kind in ("role", "policy")
    )
    return (
        "this role" in role["judgment"]["situation"].lower()
        and "qualifies" in policy["judgment"]["situation"].lower()
        and "refund" in role["judgment"]["situation"]
        and "refund" in policy["judgment"]["situation"]
    )


def _branching() -> bool:
    cards = generate("role", "role-playtest", "", "")
    by_focus = {card["focus"]: card for card in cards}
    return len(cards) == len(by_focus) == 5 and all(
        len(card["choices"]) == 2
        and len({choice["next"] for choice in card["choices"]}) == 2
        and all(choice["next"] in by_focus and choice["next"] != card["focus"] for choice in card["choices"])
        for card in cards
    )


def controls() -> list[dict]:
    """Run synthetic acceptance checks for the dashboard evaluation export."""
    probes = (
        ("domain", _domain_relevance, "An owner example did not change the domain of the opening case."),
        ("ambiguity", _ambiguity, "Urgency and missing evidence did not open different invoice dilemmas."),
        ("scope", _role_policy_scope, "Role and policy prompts did not ask for distinct kinds of decisions."),
        ("branching", _branching, "Answer choices did not point to distinct available follow-up topics."),
    )
    rows = []
    for suffix, probe, message in probes:
        try:
            faults = [] if probe() else [message]
        except Exception:
            faults = ["The offline Shadowing control could not complete."]
        rows.append({
            "task_id": f"shadowing-{suffix}",
            "agent_id": "shadowing",
            "passed": not faults,
            "score": float(not faults),
            "faults": faults,
            "timestamp": None,
        })
    return rows
