"""Recognize a leading role request in text already cleaned for routing."""

import re


GUIDANCE_SIGNAL = "request:guidance"
_LEAD = re.compile(
    r"(?:(?:(?:hi|hello|hey)(?: (?:there|codex|claude|grok))?|okay|ok|thanks|please|now|instead|"
    r"just|only|(?:can|could|would|will) you|(?:i|we) (?:need|want) you to|"
    r"i(?:['’]d| would) like you to)[,.!]*\s+)+"
)
_CLAUSE = re.compile(r"([.!?]+(?=\s|$)|[;,]|\r?\n(?:[^\S\r\n]*\r?\n)*|\b(?:and|or|then|also|but)\s+)")
_ADDRESSED = re.compile(r"(?:please|(?:can|could|would|will) you|(?:i|we) (?:need|want) you to)\b")
_CONDITION = re.compile(
    r"(?:if (?:needed|necessary|required|appropriate|possible|you can|need be)|"
    r"(?:as|where|when) (?:needed|required|appropriate|applicable))\s+"
)
_OBJECT = r"(?=\s+(?!(?:is|was|are|were|has|had|says?|shows?|looks?)\b)\w)"
_CHANGING = (
    r"(?:add|address|adjust|apply|build|change|code|correct|create|delete|develop|edit|export|fix|"
    r"implement|import|integrate|merge|migrate|modify|patch|refactor|remove|rename|repair|replace|"
    r"resolve|rewrite|update|wire up|write)"
)
_QUESTION_WORD = r"(?:how|what|why|where|when|which|who|whether)"
_QUESTION_AUX = r"(?:am|are|can|could|did|do|does|had|has|have|is|might|should|to|was|were|will|would)"
_EXPLANATION = r"(?:explain|describe|clarify|summari[sz]e)"
_GUIDANCE_PREFIX = (
    rf"(?:(?:show|tell)\s+(?:me|us)|{_EXPLANATION}|"
    r"(?:advise|instruct)(?:\s+(?:me|us))?(?:\s+(?:on|about))?|"
    r"help\s+(?:me|us)\s+(?:figure\s+out|learn|understand))\s+"
)
_GUIDANCE_NOUN = (
    r"(?:(?:a|an|some|the)\s+)?(?:(?:best|recommended|right)\s+)?"
    r"(?:advice|guidance|instructions|steps|ways?|approach|method)\b"
)
_GUIDANCE_NOUN_REQUEST = rf"(?:{_GUIDANCE_PREFIX}|(?:give|provide|share)\s+(?:(?:me|us)\s+)?){_GUIDANCE_NOUN}"
_ACTIONS = {
    "planning": (
        rf"(?:plan(?! (?:on|of)\b)|outline|sketch|map out|lay out){_OBJECT}|"
        rf"(?P<question>(?:{_GUIDANCE_PREFIX})?{_QUESTION_WORD}\s+"
        rf"(?:{_QUESTION_AUX}|(?:i|we|you)(?:['’](?:d|ll)|\s+{_QUESTION_AUX}))\b|"
        rf"{_GUIDANCE_NOUN_REQUEST}\s+(?:on|for|to)\b|"
        r"(?:is\s+it|would\s+it\s+be)\s+possible\s+to\b|(?:can|could|may|should|would)\s+(?:i|we)\b)|"
        rf"(?P<advice>{_GUIDANCE_PREFIX}{_QUESTION_WORD}\b|{_GUIDANCE_NOUN_REQUEST}|{_EXPLANATION}{_OBJECT}|"
        r"suggest (?:\w+ ){0,5}?(?:fix|solution)\b)|"
        r"(?:design|draft|prepare|propose|suggest) (?:\w+ ){0,5}?"
        r"(?:plan|outline|roadmap|strategy|technical design|proposal|approach|fix|solution)\b"
    ),
    "coordination": (
        rf"(?:coordinate|delegate|orchestrate){_OBJECT}|"
        r"(?:assign|split|partition|divide|break down) (?:the |this |our )?"
        r"(?:team|work|workstreams?|tasks?|subtasks?|implementation)\b|"
        rf"(?:assign|have|ask|get) (?:the |this |our )?(?:\w+ ){{0,3}}?"
        rf"(?:team|engineers?|developers?) (?:to )?(?:{_CHANGING}|plan|review|run|test|verify|investigate)\b"
    ),
    "review": (
        rf"(?:(?:re[- ]?)?review(?! (?:of|for|findings?|comments?|results?)\b)|critique|look over|give feedback on)"
        rf"{_OBJECT}|(?:do|perform|run|conduct) (?:\w+ ){{0,4}}?(?:code )?review\b"
    ),
    "testing": (
        rf"test(?! (?:suite|coverage|results?|fixtures?|failures?)\b){_OBJECT}|"
        r"(?:run|rerun|re-run|execute) (?:\w+ ){0,4}?(?:tests?|pytest|suite|checks)\b|"
        r"(?:confirm|verify|check|validate) (?:that |whether )?(?:the |this |these )?"
        r"(?:tests?|test suite|acceptance criteria|acceptance checks)\b"
    ),
    "research": rf"(?:research(?! (?:on|into)\b)|investigate|look into){_OBJECT}|"
                r"compare (?:the |these )?(?:alternatives|options|approaches)\b",
}
_COMMANDS = {family: re.compile(pattern) for family, pattern in _ACTIONS.items()}
_EDIT = re.compile(rf"{_CHANGING}\b")


def _command(text: str) -> str:
    text = text.lstrip(" \t\r\n.,;:!?-*•")
    if lead := _LEAD.match(text):
        return text[lead.end():]
    return text


def leading_request(task: str) -> tuple[str, str, str] | None:
    """Return the family, cue, and signal for a clear request with no competing action."""
    opening = _command(task.lower())
    for family, pattern in _COMMANDS.items():
        if match := pattern.match(opening):
            break
    else:
        return None

    question = match.lastgroup == "question"
    signal = GUIDANCE_SIGNAL if question or match.lastgroup == "advice" else f"request:{family}"
    clauses = _CLAUSE.split(opening[match.end():])
    for separator, clause in zip(clauses[1::2], clauses[2::2]):
        if separator[0] in ".!?;" or separator.count("\n") > 1:
            question = False
        command = clause.lstrip()
        if condition := _CONDITION.match(command):
            command = command[condition.end():]
        # "How do I fix it and add a test?" asks one question. "How do I fix it, and can
        # you add a test?" gives the assistant a second job.
        if question and not _ADDRESSED.match(command):
            continue
        command = _command(command)
        if _EDIT.match(command) or any(
            other != family and pattern.match(command) for other, pattern in _COMMANDS.items()
        ):
            return None
    return family, match[0], signal
