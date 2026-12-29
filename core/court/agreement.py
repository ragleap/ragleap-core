"""AI court: answer first, then verify by agreement (issue #2460, docs/court-agreement.md).
Two or more solvers answer the same problem without seeing each other. Code works out any formula. A value is returned only when every
solver gives the same one; otherwise the result is "cannot decide". The solvers are functions passed in; nothing here calls a model."""
import math
import re
from fractions import Fraction

from core.court import forensics, prooflog

MIN_SOLVERS, MAX_SOLVERS = 2, 5
MAX_TEXT = 200
WORDS = ("yes", "no", "cannot decide")
_FORMULA = re.compile(r"[0-9+\-*/(). ]*[0-9][0-9+\-*/(). ]*", re.ASCII)


def _clean(value):
    return " ".join(value.lower().replace(",", "").split()).rstrip(".") if isinstance(value, str) else ""


def _text(value):
    """Text as it is, an int or a float as text, "" for anything else and for a whole number with far more than MAX_TEXT digits: Python
    refuses to turn a very large one into text."""
    if isinstance(value, str):
        return value
    return "" if type(value) not in (int, float) or type(value) is int and value.bit_length() > MAX_TEXT * 4 else str(value)


def _shown(value):
    """The text of an exact number: the decimal when it is exact within 30 places and at most MAX_TEXT long, otherwise the fraction when that
    fits, otherwise ""."""
    if max(value.numerator.bit_length(), value.denominator.bit_length()) > MAX_TEXT * 4:
        return ""                                               # neither form fits, and str() can raise on a very long number
    text = forensics.decimal_string(value, forensics.MAX_PLACES)
    if len(text) <= MAX_TEXT and forensics.parse_number(text) == value:
        return text
    return str(value) if len(str(value)) <= MAX_TEXT else ""


def value_of(reply):
    """(value, why there is none) for one reply {"formula", "answer"}. A formula of numbers and operators is worked out by the code and
    its result is kept exactly, or refused as "too_long" when no exact text fits in MAX_TEXT; words in the formula field are ignored
    and the answer is read. An answer may be text, a whole number or a finite float."""
    if not isinstance(reply, dict):
        return "", "no_reply"
    formula = reply.get("formula")
    formula = formula.replace(",", "").strip() if isinstance(formula, str) else ""
    if _clean(reply.get("answer")) in WORDS:                    # seen in real runs: a formula was filled in beside this answer
        return _clean(reply["answer"]), ""
    if len(formula) <= MAX_TEXT and _FORMULA.fullmatch(formula):
        try:
            got = forensics.calculate(formula)
        except ValueError:                                      # the result has more digits than Python turns into text
            return "", "too_long"
        if not got["ok"]:
            return "", "bad_formula"
        value = _shown(Fraction(got["exact"]))
        return value, "" if value else "too_long"
    answer = reply.get("answer")
    if type(answer) is float:
        answer = _shown(Fraction(repr(answer))) if math.isfinite(answer) else ""
    answer = _text(answer) if type(answer) is int else answer
    word = _clean(answer)
    if not word or len(word) > MAX_TEXT:
        return "", "no_answer"
    return word, ""


def _same(first, other):
    numbers = [forensics.parse_number(first), forensics.parse_number(other)]
    if all(n is not None for n in numbers):
        return numbers[0] == numbers[1]
    return first == other


def _ask(function, *args):
    try:
        return function(*args)
    except Exception:
        return None


def _answer(name, reply):
    value, why = value_of(reply)
    return {"name": name, "value": value, "why": why}


def _agreed(answers):
    """The value that every answer gives, or "" when they differ, one has none, or it is "cannot decide"."""
    values = [a["value"] for a in answers]
    if all(values) and values[0] != "cannot decide" and all(_same(values[0], v) for v in values[1:]):
        return values[0]
    return ""


def _seen(reply):
    """What another solver may see of a reply: the formula and the answer, cut short; "" for one that is not text or a number."""
    reply = reply if isinstance(reply, dict) else {}
    return {k: _text(reply.get(k, ""))[:MAX_TEXT] for k in ("formula", "answer")}


def decide(problem, evidence, solvers, case_id=None, revisers=None):
    """`solvers` is {name: function(problem, evidence)}, 2 to 5 different functions. Returns {"ok": True, "state": "agreed" | "cannot decide",
    "value": text, "answers": [{"name", "value", "why"}]}. With `case_id` the outcome is noted in the proof log. Agreement is not proof: the
    solvers can share a mistake, and nothing here shows that they are independent.

    `revisers` is {name: function(problem, evidence, own_reply, other_replies)} for the same names. It is used once, only when the first
    answers do not agree: each solver sees its own reply and the others' formula and answer, without names, and replies again. The state is
    then "agreed after review", which is weaker than "agreed" because they have seen each other; "first" keeps the first answers."""
    if not (isinstance(problem, str) and problem.strip() and isinstance(evidence, list) and all(isinstance(e, dict) for e in evidence)
            and isinstance(solvers, dict) and MIN_SOLVERS <= len(solvers) <= MAX_SOLVERS
            and all(isinstance(n, str) and 0 < len(n) <= 60 and callable(f) for n, f in solvers.items())
            and len({id(f) for f in solvers.values()}) == len(solvers)
            and (revisers is None or isinstance(revisers, dict) and revisers.keys() == solvers.keys()
                 and all(map(callable, revisers.values())))):
        return {"ok": False, "error": "bad_request"}
    replies, answers = {}, []
    for name, solver in solvers.items():
        replies[name] = _ask(solver, problem, [dict(e) for e in evidence])
        answers.append(_answer(name, replies[name]))
    value = _agreed(answers)
    out = {"ok": True, "state": "agreed" if value else "cannot decide", "value": value, "answers": answers}
    if not value and revisers is not None and any(a["value"] not in ("", "cannot decide") for a in answers):
        second = []
        for name, reviser in revisers.items():
            others = [_seen(reply) for other, reply in replies.items() if other != name]
            second.append(_answer(name, _ask(reviser, problem, [dict(e) for e in evidence], _seen(replies[name]), others)))
        value = _agreed(second)
        out = {"ok": True, "state": "agreed after review" if value else "cannot decide", "value": value, "answers": second,
               "first": answers}
    if case_id is not None:
        noted = prooflog.append(case_id, "note", "orchestrator",
                                {"run": "agreement", "state": out["state"], "value": out["value"], "answers": out["answers"],
                                 "first": out.get("first", [])})
        if not noted["ok"]:
            return noted
    return out
