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
from decimal import ROUND_CEILING, Decimal, localcontext
from fractions import Fraction

from core.court import forensics, probability, stats, study_checks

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


# ---------------------------------------------------------------- one locus

def _theta(theta, theta_source):
    """(theta, source or None, None) or (None, None, refusal). A theta above 0 needs its source; 0 needs none."""
    value = study_checks._exact(theta)
    if value is None or not 0 <= value <= MAX_THETA:
        return None, None, _fail("bad_theta")
    if value == 0:
        return value, None, None
    source = _label(theta_source, MAX_SOURCE)
    if source is None:
        return None, None, _fail("missing_theta_source")
    return value, source, None


def _frequency(table, locus, allele):
    """(frequency, raised, None) or (None, None, refusal). Below the table's minimum rule, if it has one, the minimum is used."""
    if type(allele) is not str or not allele.strip():
        return None, None, _fail("bad_allele")
    alleles = table["loci"][locus]
    if allele not in alleles:
        return None, None, _fail("allele_not_in_table", locus=locus, allele=allele[:MAX_LABEL])
    value, minimum = alleles[allele], table["minimum"]
    if minimum is not None and value < minimum["value"]:
        return minimum["value"], True, None
    if value == 0:
        return None, None, _fail("zero_frequency", locus=locus, allele=allele)
    return value, False, None


def _product_rule(p, q, same):
    return p * p if same else 2 * p * q


def _balding_nichols(p, q, same, theta):
    """NRC II equations 4.10a (homozygote) and 4.10b (heterozygote). At theta = 0 both reduce to the product rule."""
    bottom = (1 + theta) * (1 + 2 * theta)
    if same:
        return (2 * theta + (1 - theta) * p) * (3 * theta + (1 - theta) * p) / bottom
    return 2 * (theta + (1 - theta) * p) * (theta + (1 - theta) * q) / bottom


FORMULAS = {
    ("product", True): "p^2 (homozygote, product rule, NRC II equation 4.1a)",
    ("product", False): "2pq (heterozygote, product rule, NRC II equation 4.1b)",
    ("theta", True): "[2*theta + (1 - theta)*p] * [3*theta + (1 - theta)*p] / [(1 + theta)*(1 + 2*theta)] (homozygote, NRC II equation 4.10a)",
    ("theta", False): "2 * [theta + (1 - theta)*p] * [theta + (1 - theta)*q] / [(1 + theta)*(1 + 2*theta)] (heterozygote, NRC II equation 4.10b)",
}
NOTE_GIVEN = "The genotype is given: a laboratory typed it. This code does not call genotypes from raw data and does not check the typing."
NOTE_CONDITIONAL = ("With theta above 0 this is the Balding-Nichols conditional match probability: the chance of seeing the genotype again in an "
                    "unrelated person of the same subpopulation, given that it has been seen once. For rare alleles it is much larger than the product rule value.")
NOTE_EXPERT = "Under these assumptions only. It names no one and does not show a match or a source; a qualified expert signs anything that does (#1996)."
NOTE_TABLE = "The allele frequencies are estimates from the table's sample, not known values; a different sample or population gives other numbers."
ASSUMPTION_HWE = "within the population the two alleles at a locus are independent (Hardy-Weinberg proportions)"
ASSUMPTION_THETA = "the population structure is described by the stated theta (alleles shared by common ancestry in a subpopulation)"
ASSUMPTION_UNRELATED = "the person compared is unrelated to the source of the profile: relatives share alleles and make a match more likely"
ASSUMPTION_POPULATION = "the table's population is the right population for the person compared"


def _genotype(table, locus, allele_a, allele_b, theta):
    """(row dict, None) or (None, refusal) for one locus of a validated table."""
    p, raised_a, refusal = _frequency(table, locus, allele_a)
    if refusal:
        return None, refusal
    q, raised_b, refusal = _frequency(table, locus, allele_b)
    if refusal:
        return None, refusal
    same = allele_a == allele_b
    value = _product_rule(p, q, same) if theta == 0 else _balding_nichols(p, q, same, theta)
    if value > 1:
        return None, _fail("genotype_frequency_above_one", locus=locus)
    used = [{"allele": allele_a, "frequency": _num(p), "raised_to_minimum": raised_a}]
    if not same:
        used.append({"allele": allele_b, "frequency": _num(q), "raised_to_minimum": raised_b})
    return {"locus": locus, "alleles": [allele_a, allele_b], "genotype": "homozygote" if same else "heterozygote", "frequencies_used": used,
            "formula": FORMULAS[("product" if theta == 0 else "theta", same)], "genotype_frequency": value}, None


def _assumptions(theta):
    return [ASSUMPTION_HWE if theta == 0 else ASSUMPTION_THETA, ASSUMPTION_UNRELATED, ASSUMPTION_POPULATION]


def genotype_frequency(locus, allele_a, allele_b, frequencies, theta, theta_source=None) -> dict:
    """The genotype frequency at one locus for two given alleles (the same allele twice for a homozygote), from the allele frequency table
    `frequencies`. With theta 0 it is the product rule: p^2 for a homozygote, 2pq for a heterozygote. With theta above 0 (and its source) it is
    NRC II equations 4.10a and 4.10b (Balding and Nichols)."""
    table, refusal = _table(frequencies)
    if refusal:
        return refusal
    if type(locus) is not str or not locus.strip():
        return _fail("bad_locus")
    if locus not in table["loci"]:
        return _fail("locus_not_in_table", locus=locus[:MAX_LABEL])
    value, source, refusal = _theta(theta, theta_source)
    if refusal:
        return refusal
    row, refusal = _genotype(table, locus, allele_a, allele_b, value)
    if refusal:
        return refusal
    g = row.pop("genotype_frequency")
    return {"ok": True, **row, "genotype_frequency": _num(g), "theta": _num(value), "theta_source": source, "table": _table_info(table),
            "statement": f"Under these assumptions the calculation gives a genotype frequency of {_num(g)['decimal']} at locus {locus}.",
            "assumptions": _assumptions(value),
            "notes": [NOTE_GIVEN, NOTE_TABLE] + ([NOTE_CONDITIONAL] if value else []) + [NOTE_EXPERT]}


# ---------------------------------------------------------------- a whole profile

MAX_ONE_IN_BITS = 3000
SHORT_DIGITS = 3
SCIENTIFIC_DIGITS = 4
PROFILE_FIELDS = ("profile_id", "loci")
ASSUMPTION_LOCI = "the loci are independent of each other (linkage equilibrium), so the genotype frequencies multiply"
ROUNDING_RULE = (f"N is 1 divided by the random match probability, rounded down to a whole number; the short form keeps {SHORT_DIGITS} significant "
                 "digits, cut down, not rounded. Rounding down makes N smaller, so the profile is never shown as rarer than the arithmetic gives.")
NOTE_FALLACY = ("The random match probability is the chance that an unrelated person chosen at random from this population has this profile. It is "
                "not the chance that someone other than the person tested is the source, and 1 minus it is not the chance that the person tested is "
                "the source: reading it either way is the prosecutor's fallacy.")
NOTE_POPULATION = ("A rare profile is not a unique one. For how many other people in a population of a given size are expected to share it, pass the "
                   "random match probability to probability.match_probability. A profile found by searching a database needs the number of "
                   "profiles searched as well.")
NOTE_HANDOFF = ("`match_probability_input` is the exact random match probability as text for probability.match_probability(input, population). "
                "It is None when that function cannot take it as text: the text is longer than it reads (pass Fraction(exact) instead) or the "
                "probability is below its floor of 1e-80 (then that function refuses it in any form).")
NOTE_PARTIAL = "Partial profile: some loci of the table were not typed. Fewer loci give a larger random match probability; the result covers the typed loci only."
NOTE_MIXTURE = "single-source profiles only; mixtures need an expert and other methods"
NOTE_SINGLE = "A homozygote is written as the same allele twice. A single allele can mean an allele dropped out; that needs an expert."


def _profile(raw, table):
    """(profile id, list of (locus, a, b)) and None, or (None, None) and a refusal. Loci stay in the caller's order."""
    if not _plain_dict(raw) or set(raw) != set(PROFILE_FIELDS):
        return None, None, _fail("bad_profile", fields=list(PROFILE_FIELDS))
    profile_id = _label(raw["profile_id"], MAX_LABEL)
    if profile_id is None:
        return None, None, _fail("bad_profile_id")
    loci = raw["loci"]
    if not _plain_dict(loci) or not loci or any(not key.strip() for key in loci):
        return None, None, _fail("bad_profile_loci")
    if len(loci) > MAX_LOCI:
        return None, None, _fail("too_big")
    typed = []
    for locus, alleles in loci.items():
        if locus not in table["loci"]:
            return None, None, _fail("locus_not_in_table", locus=locus[:MAX_LABEL])
        if type(alleles) not in (list, tuple) or not alleles:
            return None, None, _fail("bad_alleles", locus=locus)
        if len(alleles) > 2:
            return None, None, _fail("mixture_refused", locus=locus, reason=NOTE_MIXTURE)
        if len(alleles) == 1:
            return None, None, _fail("single_allele_at_locus", locus=locus, reason=NOTE_SINGLE)
        typed.append((locus, alleles[0], alleles[1]))
    return profile_id, typed, None


def _one_in(rmp):
    """(N, short text) or None when N is too long to show: N = floor(1 / rmp), the short form cut to SHORT_DIGITS significant digits."""
    n = rmp.denominator // rmp.numerator
    if n.bit_length() > MAX_ONE_IN_BITS:
        return None
    digits = str(n)
    if len(digits) <= SHORT_DIGITS:
        return n, f"1 in {digits}"
    return n, f"1 in {digits[0]}.{digits[1:SHORT_DIGITS]} x 10^{len(digits) - 1}"


def _scientific(value):
    """The value to SCIENTIFIC_DIGITS significant digits, rounded up, written as "d.ddd x 10^e". Rounding up never shows the probability as
    smaller (the profile as rarer) than the exact value. Display only; the exact form is kept."""
    with localcontext() as ctx:
        ctx.prec, ctx.rounding = SCIENTIFIC_DIGITS, ROUND_CEILING
        mantissa, exponent = format(Decimal(value.numerator) / Decimal(value.denominator), "e").split("e")
    return f"{mantissa} x 10^{int(exponent)}"


def _handoff(rmp):
    """The exact text that probability.match_probability accepts for this probability, or None when it would refuse it."""
    text = _num(rmp)["exact"]
    return text if forensics.parse_number(text) is not None and rmp >= probability.MIN_P else None


def profile_rmp(profile, frequencies, theta, theta_source=None) -> dict:
    """The random match probability of a single-source profile: the product of the genotype frequencies over its loci (see
    genotype_frequency), with "1 in N" rounded down. `profile` is {"profile_id": opaque text, "loci": {locus: [allele, allele]}}."""
    table, refusal = _table(frequencies)
    if refusal:
        return refusal
    profile_id, typed, refusal = _profile(profile, table)
    if refusal:
        return refusal
    value, source, refusal = _theta(theta, theta_source)
    if refusal:
        return refusal
    rows, rmp = [], Fraction(1)
    for locus, a, b in typed:
        row, refusal = _genotype(table, locus, a, b, value)
        if refusal:
            return refusal
        rmp *= row["genotype_frequency"]
        rows.append({**row, "genotype_frequency": _num(row["genotype_frequency"])})
    shown = _one_in(rmp)
    if shown is None:
        return _fail("too_big")
    n, short = shown
    typed_loci = {locus for locus, _, _ in typed}
    missing = [locus for locus in table["loci"] if locus not in typed_loci]
    return {"ok": True, "profile_id": profile_id, "loci": rows, "loci_used": len(rows), "partial": bool(missing), "loci_not_typed": missing,
            "random_match_probability": _num(rmp), "random_match_probability_scientific": _scientific(rmp), "one_in": n, "one_in_short": short, "rounding_rule": ROUNDING_RULE,
            "match_probability_input": _handoff(rmp),
            "theta": _num(value), "theta_source": source, "table": _table_info(table),
            "statement": (f"Under these assumptions the calculation gives a random match probability of about {_scientific(rmp)} ({short}) for "
                          f"profile {profile_id} at {len(rows)} {'locus' if len(rows) == 1 else 'loci'}."),
            "assumptions": _assumptions(value) + [ASSUMPTION_LOCI],
            "notes": [NOTE_GIVEN, NOTE_TABLE, NOTE_FALLACY, NOTE_POPULATION, NOTE_HANDOFF] + ([NOTE_PARTIAL] if missing else [])
            + ([NOTE_CONDITIONAL] if value else []) + [NOTE_EXPERT]}
