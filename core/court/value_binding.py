"""Conservative *explicit* final-answer binding, not natural-language entailment.

A short answer may be the terminal quantity (with a literal unit, if supplied)
or an explicit terminal phrase in a simple unambiguous affirmative claim.
The ordinary evidence, calculation, and relevance gates still have to pass.
Do not infer a value from negation, alternatives, or arbitrary prose.
"""
import re

from core.court import forensics, proof

MAX_TEXT = forensics.MAX_NUMBER_TEXT
_NUMBER = r"[+-]?(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+/[0-9]+|(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)"
_QUANTITY = re.compile(r"(?:^|(?<=\s)|(?<==))(?P<number>" + _NUMBER + r")(?P<rounded> \(rounded\))?(?: (?P<unit>[A-Za-z]+(?:[ /-][A-Za-z]+)*))?$")
_SCALAR = re.compile(_NUMBER)
_PREDICATES = frozenset({
    "is", "are", "was", "were", "equals", "equal", "holds", "hold", "contains",
    "contain", "has", "have", "had", "sold", "total", "totals", "totaled",
    "called", "named", "became",
})
_PREPOSITIONS = frozenset({"in", "at"})
_COUNT_VERBS = frozenset({"hold", "holds", "contain", "contains", "have", "has", "had"})
_AMBIGUOUS = frozenset({
    "not", "no", "never", "neither", "nor", "without", "except", "or", "and",
    "but", "if", "unless", "whether", "maybe", "perhaps", "potentially", "possibly",
    "may", "might", "could", "should", "would", "must", "unknown", "uncertain",
    "approximately", "about", "around", "roughly", "less", "more", "least",
    "most", "minus", "plus", "negative", "instead", "rather", "wrong",
    "false", "falsely", "incorrect", "alleged", "reportedly", "claims", "claimed",
    "alternative", "alternatively", "impossible", "hypothetical", "supposedly",
    "estimated", "estimate", "approximate", "unclear", "unconfirmed",
})
_SIGNS = str.maketrans({"\u00d7": "*", "\u00f7": "/", "\u2212": "-"})


def _normalized(value):
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        return None
    # Reject embedded controls and multi-line clauses rather than silently
    # removing them. Spaces/tabs are harmless within a single clause.
    if any(not c.isprintable() and c != "\t" for c in value):
        return None
    value = " ".join(value.split())
    return value[:-1] if value.endswith(".") else value


def _number(text):
    return forensics.parse_number(text.replace(",", "")) if _SCALAR.fullmatch(text) else None


def _ambiguous(text):
    return bool(_AMBIGUOUS.intersection(re.findall(r"\b[^\W\d_]+\b", text.casefold())))


def _plain_prefix(prefix):
    """Only simple assertion prefixes, not another sentence/list/operator."""
    if not prefix:
        return True
    parts = prefix.split()
    words = [word.casefold() for word in parts]
    verb_index = len(parts) - (2 if words[-1] in _PREPOSITIONS else 1)
    if verb_index < 1 or words[verb_index] not in _PREDICATES:
        return False
    subject = parts[:verb_index]
    # One simple subject and assertion, not a second clause or a prior
    # locative/alternative ("the office in Paris is in Lyon").
    prior_clause_words = (_PREDICATES - {"total"}) | _PREPOSITIONS
    if any(word in prior_clause_words for word in words[:verb_index]):
        return False
    if all(word.isalpha() for word in subject):
        return True
    # Other numbers are ambiguous unless they form an explicit count of
    # the subject (e.g. "the 12 boxes hold"), never a prior answer or factor.
    if words[verb_index] not in _COUNT_VERBS or len(subject) not in (2, 3):
        return False
    if len(subject) == 3 and words[0] not in {"the", "these", "those"}:
        return False
    return _number(subject[-2]) is not None and subject[-1].isalpha()


def _calculated(calcs, prefix, number, rounded):
    """A rounded figure must be tied to the *exact* checked calculation.

    A displayed equation may select only its result, not one of its operands.
    The proof gate independently verifies the submitted claimed calculation.
    """
    equation = prefix[:-1] if prefix.endswith("=") else None
    if not isinstance(calcs, (tuple, list)) or len(calcs) > proof.MAX_CHECKS:
        return []
    results = []
    for item in calcs:
        expression = item.get("expression") if isinstance(item, dict) else None
        if not isinstance(expression, str):
            continue
        if equation is not None and "".join(equation.translate(_SIGNS).split()) != "".join(expression.split()):
            continue
        checked = forensics.calculate(expression)
        if not checked["ok"]:
            continue
        exact = forensics.parse_number(checked["exact"])
        figure, written = proof._shown(checked["exact"])
        if rounded:
            if written != figure and figure is not None and _number(figure) == number:
                results.append(exact)
        elif exact == number:
            results.append(exact)
    return results


def supports(text, value, calculations=()):
    """Whether the bounded explicit answer can be read from this very claim.

    A bare numeric value may omit the displayed unit; when the value includes
    a unit it must be written exactly. A rounded display binds only to its
    unique exact checked fraction, never to an arbitrary near number.
    Implicit yes/no and any other unsupported or ambiguous value are refused.
    """
    claim, value = _normalized(text), _normalized(value)
    if not claim or not value:
        return False
    quantity = _QUANTITY.fullmatch(value)
    if quantity is not None:
        # The reported value itself must be exact, not a rounding annotation.
        if quantity["rounded"] or _ambiguous(value):
            return False
        shown = _QUANTITY.search(claim)
        if shown is None or _ambiguous(claim):
            return False
        prefix = claim[:shown.start()].strip()
        wanted, visible = _number(quantity["number"]), _number(shown["number"])
        if wanted is None or visible is None or (quantity["unit"] and quantity["unit"] != shown["unit"]):
            return False
        if prefix.endswith("=") or shown["rounded"]:
            if not prefix.endswith("=") and not _plain_prefix(prefix):
                return False
            values = set(_calculated(calculations, prefix, visible, bool(shown["rounded"])))
            return values == {wanted}
        return _plain_prefix(prefix) and wanted == visible

    # Match the whole terminal phrase, not part of a longer place/name.
    # Literal standalone yes/no still requires the normal relevance gate.
    if not all(ch.isalpha() or ch == " " for ch in value):
        return False
    if claim.casefold() == value.casefold():
        return True
    if _ambiguous(claim) or not claim.casefold().endswith(" " + value.casefold()):
        return False
    # Use word boundaries rather than slicing a case-folded string, whose
    # length can change. A prefix ending in a noun is not an assertion.
    parts = claim.split()
    prefix = " ".join(parts[:-len(value.split())])
    return _plain_prefix(prefix)
