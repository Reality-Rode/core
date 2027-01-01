"""Decide from a user's message whether a session should start with a role that may edit files.

Both answers are deliberately narrow. When a message is unclear, the ordinary role suggestion stands.
"""

from __future__ import annotations

import re

WRITER = "role-implementer"
_LONGEST_REQUEST = 2_000
# A message asks for a change only if it opens with one of these verbs and contains none of the words below.
_CHANGE = re.compile(
    r"(?:(?:please|now) |(?P<ask>(?:can|could) you )(?:please )?)?"
    r"(?:add|bump|change|convert|correct|create|delete|extract|fix|implement|improve|insert|make|move|refactor|remove|rename|"
    r"repair|replace|rewrite|set|simplify|update|write) (?!\d|(?:the |all )?tests? (?:run|pass)|(?:sure|sense|me|us|is|are|was|were|on|out|forth|up|down|access|speed|log|your|forward|things)\b)", re.IGNORECASE)
# Words that can come before a request without changing it.
_LEAD = re.compile(
    r"(?:(?:(?:hi|hello|hey)(?: (?:there|again|claude|codex|grok))?|ok|okay|yes|great|good|thanks|thank you|now|then|so|and|please|"
    r"i want you to|i need you to|i(?:'d| would) like you to|let'?s|we need to|go ahead and)[,.!]* )+", re.IGNORECASE)
# "The last price is skipped. Please fix it." describes the problem first. The request must be the whole last sentence.
_CLOSING_FIX = re.compile(
    r"[^?]*[.!;] (?:(?:so|and|then|now) )?(?:please |(?:can|could) you (?:please )?)?(?:go ahead and )?(?:fix|correct|repair) "
    r"(?:it|this|that|them|these|(?:the|this|that) (?:bug|code|error|failure|fault|issue|mistake|problem|test|typo))(?:,? please)?[.!?]*",
    re.IGNORECASE)
_BUILD = re.compile(r"build (?:a|an|the|this|my|our|me) (?!fails|failed|is|was)", re.IGNORECASE)
# Limits, questions and requests for an answer. A word too many only means that the user is asked before edits.
_DOUBT = re.compile(
    r"n't\b|\b(?:no|not|dont|donot|cannot|cant|never|nothing|none|neither|without|avoid|only|just|unless|except|until|yet|before|"
    r"first|wait|ask|leave|hands|hold|stay|stop|skip|refrain|later|after|approv\w*|keep|dry|read|show|tell|diff|chat|reply|myself|"
    r"pretend|hypothetical\w*|draft\w*|propos\w*|suggest\w*|recommend\w*|"
    r"review\w*|audit\w*|expla\w*|descri\w*|summar\w*|analy\w*|investigat\w*|assess\w*|compar\w*|plan\w*|estimat\w*|"
    r"report\w*|finding\w*|feedback|verdict|opinions?|guess|idea\w*|lists?|tables?|"
    r"diagrams?|overviews?|outline|critique|thoughts|understanding|message|email|notes?|answer\w*|why|how|whether|"
    r"results?|strategy|specifications?|threat|should|pr|pull request|issue|ticket|role)\b", re.IGNORECASE)

# Phrases that rule out every edit. A limit on part of the work, such as "don't change the tests" or
# "no changes outside src", must not match, so a phrase has to end its clause or go on with one of these words.
_ON = (r"(?:yet|now|please|pls|plz|thanks|thank|for now|at all|today|tonight|though|but|and|or|nor|so|just|only|until|unless|without (?:my|asking|checking|approval|permission)|"
       r"before|here|myself|yourself|directly|because|since|as|while|right|then|i|i'll|we|this time|either|whatsoever|ok|okay|"
       r"in (?:the|this|my) (?:repo|repository|project|codebase))\b")
# "Don't touch the code, just update the docs" asks for an edit.
_NOT_ONLY_PART = (
    r"(?! ?[,;.]? ?(?:but|just|only|instead)(?: only| just)? (?:(?:fix|rename|remove|delete|replace) (?:the|this|that)\b|"
    r"(?:(?:add|change|edit|fix|improve|update) )?(?:in )?(?:the |my |our )?(?:docs|documentation|readme|tests?|config\w*|styles?|css)\b))")
_END = rf"{_NOT_ONLY_PART}(?= ?(?:$|[.,;:!?)\n]|{_ON}))"
_STOP = r"(?= ?(?:$|[.;:!?)\n]))"
_START = r"(?:^|[.,;:!?(\n] ?|\b(?:but|and|with|make|please|so|also|then) )"
_VERB = r"(?:edit|change|modify|touch|alter|write|update|implement|fix|apply)"
_VERBS = rf"(?:(?:create|delete|add|remove|move|rename|run|commit)(?:, | or | and |, or |/))*{_VERB}(?:(?:, | or | and |, or |/)[a-z]+)*?"
_VERBING = r"(?:editing|changing|modifying|touching|altering|writing|updating|implementing|fixing|applying)"
_FILES = (r"(?:(?:(?:any|the|my|our|your|all|all the|any of the|any of my) )?(?:project |source |existing )?"
          r"(?:files?|code|codebase|repo|repository|project)|this (?:code|codebase|repo|repository|project))")
_CHANGES = rf"(?:code |file )?(?:edits?|changes?|modifications?)(?: to (?:anything|{_FILES}))?"
_ANYTHING = rf"(?:anything|{_FILES}|(?:any|the) {_CHANGES})"
# "The users can't edit files" describes a bug, so other subjects do not count.
_NOT = (r"(?:(?<!users )(?<!they )(?<!viewers )(?<!people )(?<!which )(?<!that )(?<!who )(?<!we )"
        r"\b(?:do not|don't|dont|donot|never|not to)|"
        rf"{_START}(?:you |we |you(?='re ))?(?:do not|don't|dont|cannot|can't|cant|may not|must not|mustn't|should not|shouldn't|"
        r"(?:(?:are |'re )not |aren't |not )allowed to|are not to|no need to))(?: want you to)?(?: actually| yet| really| please)?")
# "Add a new mode: read-only" names the mode to build. "The mode: read-only" sets a limit.
_ADDS = r"add|allow|build|change|create|fix|implement|insert|introduce|make|need|offer|remove|rename|replace|set|support|update|use|with|write"
_ALONE = r"(?:this is |only |just |as |do |make it |keep it |stay |strictly )?(?:a )?(?:dry[- ]run|read[- ]only)(?: only| please| for now| first| mode)?"
_NO_EDITS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    rf"{_NOT} {_VERBS} {_ANYTHING}{_END}",
    rf"{_NOT} (?:edit|implement)(?= ?(?:$|[.;!?)\n]|, (?!\w+ (?:or|and) )|(?:yet|now|for now)\b))",
    rf"{_NOT} {_VERB} (?:it|this|them|that) (?:yet|for now|at all)\b",
    rf"{_NOT} (?:implement|fix|apply) (?:it|this|them|that){_STOP}",
    rf"{_NOT} (?:want|make|do|need) (?:any |the )?{_CHANGES}{_END}",
    rf"{_NOT} want (?:anything|{_FILES}) (?:to be )?(?:changed|edited|modified|touched)\b",
    rf"(?P<without>\bwithout (?:actually )?{_VERBING} {_ANYTHING}{_END}|\bwithout editing{_STOP}|"
    rf"\bwithout (?:any |making any |making )?{_CHANGES}{_END})",
    rf"\b(?:avoid|refrain from) (?:actually )?{_VERBING} {_ANYTHING}{_END}",
    rf"\b(?:refrain from|avoid) (?:any )?(?:editing|edits){_END}",
    rf"{_START}no {_CHANGES}{_END}",
    rf"{_START}no (?:code|coding){_STOP}",
    rf"{_START}(?:editing|edits|changes|{_VERBING} files) (?:is|are) (?:not (?:allowed|permitted)|forbidden|prohibited|off[- ]limits)\b",
    rf"\bnothing (?:should|may|must|can|is to) be (?:changed|edited|modified|touched){_END}",
    rf"\b(?:change|edit|modify|touch) nothing{_END}",
    rf"\bleave (?:{_FILES}|everything) (?:alone|untouched|unchanged|as is|as it is|as they are){_END}",
    rf"\b(?:hands off|stay out of) (?:{_FILES}|everything){_END}",
    rf"\b(?:skip|hold off on|hold) (?:the |any |all )?(?:{_CHANGES}|editing){_END}",
    # "Add a dry-run option" and "Make the field read-only" are changes, so these must stand on their own.
    rf"(?:^|[.;!?(\n] ?|\b(?:important|note|constraints?|limits?|rules?|reminder|warning): ?|"
    rf"(?:^|[.,;!?(\n] ?|\b(?:but|and) )(?:(?!(?:{_ADDS})\b)[\w'-]+ ){{0,3}}(?:mode|scope): ?){_ALONE}(?= ?(?:$|[.,;:!?)\n]))",
    rf"(?:, ?|\bbut ){_ALONE}{_STOP}",
    rf"\b(?:only|just|as|do) a dry[- ]run{_END}",
    r"\bdry[- ]run only\b",
    r"\b(?:this is (?:a )?|you have |you are |you're |treat (?:it|this) as )(?:strictly )?(?:dry[- ]run|read[- ]only)\b",
    rf"\bin (?:a )?(?:dry[- ]run|read[- ]only)(?: mode)?{_END}",
    rf"{_START}(?:analysis|explanation|planning|advice|discussion|diagnosis|investigation|research) only{_STOP}",
    # The user wants to decide before anything changes.
    r"\b(?:ask|check with) me first\b(?! (?:if|when|about))",
    rf"\b(?:ask|check with) (?:me )?before (?:you )?(?:{_VERBING}|{_VERB}|make|making|do anything|doing anything)\b",
    rf"{_START}ask first{_END}",
    r"\bwait (?:for|until) (?:my|i|me)\b",
    r"(?P<approval>\b(?:after|until|unless|once) i(?:'ve| have)? (?:approve|confirm|say|agree|ok)\w*\b)",
    rf"{_START}before (?:you )?(?:{_VERBING}|{_VERB}|making|make) (?:{_ANYTHING}|(?:any )?{_CHANGES}),? (?:please )?(?:explain|describe|tell|show|ask|outline|propose|suggest|list|summari[sz]e)\b",
    rf"{_NOT} (?:do|start|begin) (?:anything |any work |work )?(?:yet|for now){_END}",
    rf"{_NOT} (?:apply|implement) (?:the |any )?(?:fix|fixes|patch){_END}",
    r"\b(?:tell|show) me (?:what|how|which \w+) you(?:'d| would) (?:change|edit|do|fix|modify)\b",
    r"\b(?:just|only) (?:show|tell|give) me (?:the|a) (?:diff|change|changes|patch)\b",
))
# "Don't wait for my approval" and "Don't just do a dry run" say the opposite.
_OPPOSITE = re.compile(r"\b(?:don't|dont|do not|never|not|no need to)(?! forget)(?: \w+){0,2} ?$", re.IGNORECASE)
# "Fix the script so it exits without changes" describes the result.
_RESULT = re.compile(r"\b(?:so|it|that|which|when|where|if|because|they|users?)\b[^.;!?\n]*$", re.IGNORECASE)
# Text that the user quotes, such as an error message or a file header, sets no limit.
_QUOTED = re.compile(r"```[\s\S]*?```|<!--[\s\S]*?-->|(?<!\w)\"[^\"\n]*\"(?!\w)|\u201c[^\u201d\n]*\u201d|(?<!\w)`[^`\n]+`(?!\w)")

# Lines below "Log:" or "The output says:", up to an empty line. Only an instruction there still counts.
_PASTE = re.compile(
    r"^([^\n]*\b(?:logs?|output|errors?|trace|traceback|diff|results?|response|messages?|console|terminal|stderr|stdout|"
    r"says|shows|prints|printed|returns|returned|config|configuration)\b[^\n]{0,40}:[ \t]*\n)((?:[ \t]*\S[^\n]*(?:\n|$))+)",
    re.IGNORECASE | re.MULTILINE)
_INSTRUCTION = re.compile(
    r"\s*(?:[-*\u2022] )?(?:(?:please|but|and|also|important|note|mode|constraints?|limits?|rules?|scope|reminder):? )*(?:(?:do not|don.t|dont|never|ask|wait|just|only|leave|"
    r"hands off|this is|make no|without|you (?:(?:may|must|can|should)(?: ?not|n.t)|can.t))\b|"
    r"no (?:edits|(?:code|file) (?:edits|changes))\b|(?:no changes|read[- ]only|dry[- ]run)(?: only| please| yet)?[.!]?\s*$)",
    re.IGNORECASE)
# "About the config:" introduces the request itself.
_TOPIC = re.compile(r"\s*(?:about|regarding|re|for|on|context|background|notes?|task|request)\b", re.IGNORECASE)


def without_paste(text: str) -> str:
    """Leave out a log or other output that the user pasted below a line such as "Log:"."""
    return _PASTE.sub(lambda found: found[0] if _TOPIC.match(found[1]) else found[1], text)


def _keep_instructions(found: re.Match[str]) -> str:
    return found[1] + "\n".join(line for line in found[2].split("\n") if _INSTRUCTION.match(line)) + "\n"


def _flat(text: str) -> str:
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub("[\u2018\u2019\u00b4`]", "'", text)).strip()


def asks_for_a_change(text: str) -> bool:
    """True if the message opens by asking for an edit, or ends with "fix it", and nothing in it raises a doubt."""
    if len(text) > _LONGEST_REQUEST:
        return False
    text = " ".join(_flat(text).split())
    if _DOUBT.search(text):
        return False
    found = _CHANGE.match(text)
    return bool(found and ("?" not in text or found["ask"]) or _CLOSING_FIX.fullmatch(text))


# A free-form tail could hide a condition or a second instruction. Keep names short
# and require a known noun at the end of a compound name.
_NOUN = (r"(?:buttons?|menus?|headers?|footers?|forms?|pages?|files?|columns?|fields?|links?|icons?|labels?|"
         r"tests?|bar|text|layout|screen|dialog|config|function|code|readme|title|invoice|export|docs)")
_NAME = rf"[a-z]+(?: {_NOUN})?"
_NAMED = rf"(?:the|my|our) {_NAME}"
# A destination must name a concrete thing. "In the morning" and "on my signal" delay edits.
_DESTINATION = rf"(?:the|my|our) (?:[a-z]+ )?{_NOUN}"
_TARGET = re.compile(
    rf"(?:it|this|that|them|these|those|{_NAMED}(?: (?:to|in|from|on) {_DESTINATION})?)"
    r"(?:,? (?:please|thanks|thank you))?[.!?]?", re.IGNORECASE)


# One or two short observations, with no room for quoted text, paths or log syntax.
_STATEMENT = re.compile(
    r"(?:the|my|our|this|these|it|there's|there (?:is|are)|when i|i(?:'m getting| found| see| noticed)|"
    r"[a-z]+s|[a-z]+(?= (?:is|are|has|have|[a-z]+s)\b))"
    r"(?: [a-z0-9]+(?:n't)?){1,30}", re.ASCII | re.IGNORECASE)
# These have a descriptive meaning here, but still raise doubt in the request.
_OBSERVATION = re.compile(
    r"n't\b|\b(?:no|not|nothing|only|hard to read|search results|first row|the list|confirmation email|"
    r"after i (?:click|open|sign in|press|tap))\b", re.I)
_UNCLEAR = re.compile(
    r"^(?:\w*errors?|warn\w*|info|debug|trace\w*|fatal|exception|notice|logs?|output|status|failed|failure|"
    r"what|where|who|which|is|are|do|does|can|could)\b|"
    r"\b(?:you|we|they|he|she|someone|people|users?|team|boss|manager|developer|colleague|client|customer|codex|claude|"
    r"said|says?|told|wrote|reads|asked|asks|wants?|requested|please|would|could|will|shall|going to|"
    r"according|instruct\w*|insists?|promis\w*|intends?|wishes|requests?|needs? to|"
    r"if|unless|once|provided|assuming|pending|permission|confirms?|confirmed|allowed|permitted|forbidden|"
    r"prohibited|off limits|restricted|not now|for now|no changes?|"
    r"when(?! i (?:click|open|sign in|press|tap|hit|resize)\b)|"
    r"at \d+(?! percent)|in \d+|\d+(?:am|pm)|tomorrow|tonight|next|morning|evening|week\w*|future|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
    r"january|february|march|april|may|june|july|august|september|october|november|december|"
    r"edits?|editing|modify|touch|check|inspect|diagnos\w*|advice|discuss\w*|then|but|and|"
    r"sign(?:ed)? off|signoff|frozen|freeze|locked|questions?|examples?)\b", re.I)


def _description_then_change(line: str) -> bool:
    parts = re.split(r"[.,;!] (?!(?:thanks|please|thank you)[.!?]?$)", line, flags=re.I)
    if len(parts) not in (2, 3):
        return False
    request = parts.pop()
    found = _CHANGE.match(request)
    if not (found and not _DOUBT.search(request) and ("?" not in request or found["ask"])
            and _TARGET.fullmatch(request, found.end())):
        return False
    for part in parts:
        if not _STATEMENT.fullmatch(part) or _UNCLEAR.search(part) or _DOUBT.search(_OBSERVATION.sub("", part)):
            return False
        if any(_CHANGE.match(part, word.start()) for word in re.finditer(r"\b\w+", part)):
            return False
    return not rules_out_edits(line)


def opens_with_a_change(text: str) -> bool:
    """Try the original direct request first, then a description with a final request."""
    line = " ".join(_flat(text).split())
    direct = line
    if lead := _LEAD.match(direct):
        direct = direct[lead.end():]
    found = _CHANGE.match(direct)
    if found and ("?" not in direct or found["ask"]) or "?" not in direct and _BUILD.match(direct):
        return True
    # choose_later slices at 1,000 characters. A limit may have been cut off.
    return (len(text) < 1_000 and len(text.splitlines()) == 1 and "`" not in text
            and _description_then_change(line))


def first_line(text: str) -> str:
    """Return the first line that is more than a greeting."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    return next((line for line in lines if not _LEAD.fullmatch(f"{line} ")), "")


def rules_out_edits(text: str) -> bool:
    """True if the user says that nothing may be edited, or not before they agree."""
    text = _flat(_PASTE.sub(_keep_instructions, _QUOTED.sub(" x ", text)))
    text = re.sub(r" ?\n ?(?:[-*\u2022] )?", "\n", re.sub(r" ?(?:[\u2013\u2014]| -{1,2} ) ?", ". ", text)).replace("[", "(").replace("]", ")")
    text = re.sub(r"^[-*\u2022] ", "", text)
    opens_with_change = _CHANGE.match(text) is not None
    for pattern in _NO_EDITS:
        for found in pattern.finditer(text):
            before = text[max(0, found.start() - 200):found.start()]
            groups = found.groupdict()
            if not groups.get("approval") and _OPPOSITE.search(before):
                continue
            if opens_with_change and groups.get("without") and _RESULT.search(before):
                continue
            return True
    return False
