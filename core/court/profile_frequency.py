"""AI court genetics: genotype frequency and random match probability of a given DNA profile (part of #1984, toolkit #1973, maths from #1974).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Inputs are exact: whole numbers, fractions or decimals written as text. A float is refused
because it is not exact. Every result is an exact fraction, shown with a 12-place decimal.

What this does and does not do: it takes a profile that a laboratory has already typed (two alleles at each locus) and allele frequencies from
a table the caller supplies with its source, population and date, and it computes what the arithmetic gives under stated assumptions. It never
calls genotypes from raw data (no peaks, no electropherograms), it does not handle mixtures, it treats profile ids as opaque labels and it never
names a person. A random match probability is not the chance that someone else is the source, and it does not show a match or a source; a
qualified expert signs anything that names a person or a match (#1996).
"""
from fractions import Fraction

from core.court import stats, study_checks

MAX_LOCI = 100
MAX_ALLELES = 200
MAX_LABEL = 100
MAX_SOURCE = 500
MAX_THETA = Fraction(1, 4)
SUM_TOLERANCE = Fraction(1, 100)
TABLE_FIELDS = ("name", "version", "population", "source", "source_date", "loci")
OPTIONAL_TABLE_FIELDS = ("minimum_frequency",)
MINIMUM_FIELDS = ("value", "rule", "source")
LABEL_FIELDS = ("name", "version", "population")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _num(value):
    return stats._num(value)


def _label(raw, limit):
    return raw.strip() if type(raw) is str and raw.strip() and len(raw) <= limit else None


def _plain_dict(raw):
    """True for a dict whose keys are all text. Key types are checked one by one: nothing here sorts or compares caller keys."""
    return type(raw) is dict and all(type(key) is str for key in raw)


# ---------------------------------------------------------------- the allele frequency table

def _minimum(raw):
    """(None, None) when the table has no minimum rule, (rule dict, None) or (None, refusal)."""
    if raw is None:
        return None, None
    if not _plain_dict(raw) or set(raw) != set(MINIMUM_FIELDS):
        return None, _fail("bad_minimum_frequency", fields=list(MINIMUM_FIELDS))
    value = study_checks._exact(raw["value"])
    rule, source = _label(raw["rule"], MAX_SOURCE), _label(raw["source"], MAX_SOURCE)
    if value is None or not 0 < value <= 1 or rule is None or source is None:
        return None, _fail("bad_minimum_frequency", fields=list(MINIMUM_FIELDS))
    return {"value": value, "rule": rule, "source": source}, None


def _locus_table(locus, alleles):
    """(dict allele -> Fraction, None) or (None, refusal) for one locus of the table."""
    if not _plain_dict(alleles) or not alleles or any(not key.strip() or len(key) > MAX_LABEL for key in alleles):
        return None, _fail("bad_locus_table", locus=locus)
    if len(alleles) > MAX_ALLELES:
        return None, _fail("too_big", locus=locus)
    parsed = {}
    for allele, raw in alleles.items():
        value = study_checks._exact(raw)
        if value is None or not 0 <= value <= 1:
            return None, _fail("bad_frequency", locus=locus, allele=allele)
        parsed[allele] = value
    if sum(parsed.values()) > 1 + SUM_TOLERANCE:
        return None, _fail("frequencies_sum_above_one", locus=locus)
    return parsed, None


def _table(raw):
    """(table dict, None) or (None, refusal). The table must carry its name, version, population, source and source date."""
    if not _plain_dict(raw):
        return None, _fail("bad_table", fields=list(TABLE_FIELDS))
    keys = set(raw)
    if not set(TABLE_FIELDS) <= keys or not keys <= set(TABLE_FIELDS + OPTIONAL_TABLE_FIELDS):
        return None, _fail("bad_table", fields=list(TABLE_FIELDS))
    labels = {}
    for field in LABEL_FIELDS:
        labels[field] = _label(raw[field], MAX_LABEL)
        if labels[field] is None:
            return None, _fail("bad_table_label", field=field)
    source = _label(raw["source"], MAX_SOURCE)
    if source is None:
        return None, _fail("missing_source")
    source_date = _label(raw["source_date"], MAX_LABEL)
    if source_date is None:
        return None, _fail("missing_source_date")
    minimum, refusal = _minimum(raw.get("minimum_frequency"))
    if refusal:
        return None, refusal
    loci = raw["loci"]
    if not _plain_dict(loci) or not loci or any(not key.strip() or len(key) > MAX_LABEL for key in loci):
        return None, _fail("bad_loci")
    if len(loci) > MAX_LOCI:
        return None, _fail("too_big")
    parsed = {}
    for locus, alleles in loci.items():
        parsed[locus], refusal = _locus_table(locus, alleles)
        if refusal:
            return None, refusal
    return {**labels, "source": source, "source_date": source_date, "minimum": minimum, "loci": parsed}, None


def _table_info(table):
    out = {field: table[field] for field in ("name", "version", "population", "source", "source_date")}
    minimum = table["minimum"]
    out["minimum_frequency"] = None if minimum is None else {"value": _num(minimum["value"]), "rule": minimum["rule"], "source": minimum["source"]}
    return out
