"""Opt-in, synthetic-only arithmetic comparisons for the court benchmark.

The trusted host supplies the comparison, not a model or benchmark scorer.
The proposition, proof rule and whole typed records must match exactly. This
first slice does not interpret arbitrary prose or make any finding about people.
"""
import hashlib
import re
from dataclasses import dataclass
from fractions import Fraction

from core.court import forensics

RULE = "Exact arithmetic on synthetic quantity records only."
PREFIX = "synthetic quantity: "
_REF = re.compile(r"E[1-9][0-9]{0,10}")
_NUMBER = re.compile(r"-?(?:[0-9]+(?:\.[0-9]+)?|[0-9]+/[1-9][0-9]*)")


@dataclass(frozen=True)
class SyntheticComparison:
    """A quantity or product of two quantities compared with a minimum.

    These exact, distinct ledger refs are chosen by the trusted host. The
    generated question never contains a person, accusation or free-form claim.
    """
    factors: tuple
    minimum: str

    def __post_init__(self):
        if (type(self.factors) is not tuple or len(self.factors) not in (1, 2)
                or any(type(ref) is not str or not _REF.fullmatch(ref) for ref in self.refs)
                or len(set(self.refs)) != len(self.refs)):
            raise ValueError("bad synthetic comparison refs")

    @property
    def refs(self):
        return (*self.factors, self.minimum)

    @property
    def question(self):
        return "In this synthetic comparison, is %s at least %s?" % (" times ".join(self.factors), self.minimum)

    @property
    def rules(self):
        return RULE


@dataclass(frozen=True)
class CheckedComparison:
    actual: Fraction
    minimum: Fraction
    refs: tuple

    @property
    def verdict(self):
        return "proven" if self.actual >= self.minimum else "not proven"


def evaluate(spec, case, problem, evidence):
    """Recompute an exact comparison or return None; no model verdict is used.

    Require the whole explicitly bound synthetic case, not a subset of a
    general question. Evidence integrity and closure are also checked by run.py.
    """
    if (type(spec) is not SyntheticComparison or type(case) is not dict
            or case.get("created_by") != "benchmark" or case.get("question") != spec.question
            or case.get("rules_of_proof") != spec.rules or problem != spec.question
            or type(evidence) is not list or len(evidence) != len(spec.refs)):
        return None
    values = {}
    for item in evidence:
        if type(item) is not dict:
            return None
        ref, content = item.get("ref"), item.get("content")
        if (type(ref) is not str or ref not in spec.refs or ref in values
                or item.get("kind") != "record" or item.get("reliability") != "primary_record"
                or item.get("added_by") != "benchmark" or type(content) is not str
                or not content.startswith(PREFIX) or len(content) > len(PREFIX) + 80):
            return None
        number = content[len(PREFIX):]
        if not _NUMBER.fullmatch(number) or hashlib.sha256(content.encode("utf-8")).hexdigest() != item.get("sha256"):
            return None
        value = forensics.parse_number(number)
        if value is None:
            return None
        values[ref] = value
    actual = Fraction(1)
    for ref in spec.factors:
        actual *= values[ref]
    return CheckedComparison(actual, values[spec.minimum], spec.refs)
