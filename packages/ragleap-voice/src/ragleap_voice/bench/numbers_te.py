"""Conservative normalization of standalone Telugu cardinal numbers.

Supports Telugu-script cardinal spellings from zero (సున్నా) through 99 crore
(999,999,999; 99 కోట్ల 99 లక్షల 99 వేల 999). Compositions use descending
hundred (వంద/నూరు/నూట), thousand (వేయి/వెయ్యి/వేలు/వేల), lakh
(లక్ష/లక్షలు/లక్షల), and crore (కోటి/కోట్లు/కోట్ల) scales.

Ordinals, fractions, collectives, decimals, and currency are outside scope and
protected from partial conversion. The parser is context-free, so "ఒక"
(which also functions like the indefinite article "a") is normalized wherever it
occurs. Spellings follow Unicode CLDR Telugu RBNF and standard Telugu grammar.
"""

_UNITS = {
    "సున్నా": 0,
    "సున్న": 0,
    "ఒకటి": 1,
    "ఒక": 1,
    "ఒక్క": 1,
    "రెండు": 2,
    "మూడు": 3,
    "నాలుగు": 4,
    "ఐదు": 5,
    "అయిదు": 5,
    "ఆరు": 6,
    "ఏడు": 7,
    "ఎనిమిది": 8,
    "తొమ్మిది": 9,
}

_TEENS = {
    "పది": 10,
    "పదకొండు": 11,
    "పన్నెండు": 12,
    "పదమూడు": 13,
    "పద్నాలుగు": 14,
    "పదునాలుగు": 14,
    "పదిహేను": 15,
    "పదునైదు": 15,
    "పదహారు": 16,
    "పదునారు": 16,
    "పదిహేడు": 17,
    "పదునేడు": 17,
    "పద్దెనిమిది": 18,
    "పదునెనిమిది": 18,
    "పందొమ్మిది": 19,
    "పంతొమ్మిది": 19,
}

_TENS = {
    "ఇరవై": 20,
    "ఇరువై": 20,
    "ముప్పై": 30,
    "ముప్ఫై": 30,
    "నలభై": 40,
    "నలుభై": 40,
    "యాభై": 50,
    "ఏభై": 50,
    "అరవై": 60,
    "అరువై": 60,
    "డెబ్బై": 70,
    "డెబ్భై": 70,
    "ఎనభై": 80,
    "ఎనుభై": 80,
    "తొంభై": 90,
    "తొంబై": 90,
}

_CLOSED_COMPOUNDS = {
    f"{tens_word}{unit_word}": tens_val + unit_val
    for tens_word, tens_val in _TENS.items()
    for unit_word, unit_val in _UNITS.items()
    if 1 <= unit_val <= 9 and unit_word not in ("ఒక", "ఒక్క")
}

_CLOSED_HUNDREDS = {
    "వంద": 100,
    "నూరు": 100,
    "రెండొందలు": 200,
    "ఇన్నూరు": 200,
    "మున్నూరు": 300,
    "నన్నూరు": 400,
    "ఏనూరు": 500,
    "ఆరునూరు": 600,
    "ఏడునూరు": 700,
    "ఎనమన్నూరు": 800,
    "తొమ్మన్నూరు": 900,
}

_HUNDRED_PREFIXES = {"నూట"}
_HUNDRED_WORDS = {"వంద", "వందలు", "వందల", "నూరు", "నూట"} | set(_CLOSED_HUNDREDS)

_SCALES = {
    "వేయి": 10**3,
    "వెయ్యి": 10**3,
    "వేలు": 10**3,
    "వేల": 10**3,
    "లక్ష": 10**5,
    "లక్షలు": 10**5,
    "లక్షల": 10**5,
    "కోటి": 10**7,
    "కోట్లు": 10**7,
    "కోట్ల": 10**7,
}
_SCALE_WORDS = set(_SCALES)

_CARDINALS = {}
_CARDINALS.update(_UNITS)
_CARDINALS.update(_TEENS)
_CARDINALS.update(_TENS)
_CARDINALS.update(_CLOSED_COMPOUNDS)

_UNSUPPORTED_MARKERS = {
    # Ordinals
    "ఒకటవ", "మొదటి", "రెండవ", "రెండో", "మూడవ", "మూడో", "నాల్గవ", "నాలుగవ",
    "ఐదవ", "అయిదవ", "ఆరవ", "ఏడవ", "ఎనిమిదవ", "తొమ్మిదవ", "పదవ",
    "వందవ", "నూరవ", "వేయవ", "లక్షవ", "కోటవ",
    # Fractions, decimals, percentages, collectives
    "సగం", "అర", "పావు", "ముప్పావు", "దశాంశం", "శాతం", "డజను",
    "వందలకొద్దీ", "వేలకొద్దీ", "లక్షలకొద్దీ", "కోట్లకొద్దీ",
}

_NUMBER_WORDS = (
    set(_CARDINALS)
    | _HUNDRED_WORDS
    | _SCALE_WORDS
    | _UNSUPPORTED_MARKERS
)
_MAX_VALUE = 99 * 10**7 + 99 * 10**5 + 99 * 10**3 + 999


def _parse_under_100(words):
    """Parse 1 or 2 words representing an integer in 0..99, or None."""
    if len(words) == 1:
        return _CARDINALS.get(words[0])
    if len(words) == 2:
        tens = _TENS.get(words[0])
        unit = _UNITS.get(words[1])
        if tens is not None and unit is not None and 1 <= unit <= 9 and words[1] not in ("ఒక", "ఒక్క"):
            return tens + unit
    return None


def _parse_hundreds(words):
    """Parse a 0..999 cardinal group before a scale or at the end of a run."""
    if not words:
        return None
    if len(words) == 1:
        if words[0] in _CLOSED_HUNDREDS:
            return _CLOSED_HUNDREDS[words[0]]
        return _parse_under_100(words)

    # "నూట <1..99>" or "వంద <1..99>" (101..199)
    if words[0] in ("నూట", "వంద"):
        rem = _parse_under_100(words[1:])
        if rem is not None and 1 <= rem <= 99:
            return 100 + rem
        return None

    # "<1..9> వందలు / వందల / వంద / నూరు" (+ optional <1..99>)
    for idx, word in enumerate(words):
        if word in ("వంద", "వందలు", "వందల", "నూరు"):
            if idx != 1:
                return None
            coeff = _UNITS.get(words[0])
            if coeff is None or coeff == 0:
                return None
            if word in ("వంద", "నూరు") and coeff != 1:
                return None
            if len(words) == 2:
                return coeff * 100
            rem = _parse_under_100(words[2:])
            if rem is not None and 1 <= rem <= 99:
                return coeff * 100 + rem
            return None

    return _parse_under_100(words)


def _parse_run(run):
    if not run:
        return []
    if any(word in _UNSUPPORTED_MARKERS for word in run):
        return run

    scales = [(i, _SCALES[w]) for i, w in enumerate(run) if w in _SCALES]
    if not scales:
        value = _parse_hundreds(run)
        if value is not None:
            return [str(value)]
        # Adjacent standalone cardinals (e.g. "మూడు నాలుగు" -> "3 4").
        if len(run) > 1 and all(w in _CARDINALS for w in run):
            return [str(_CARDINALS[w]) for w in run]
        return run

    total = 0
    previous_scale = _MAX_VALUE + 1
    start = 0
    for index, scale in scales:
        if scale >= previous_scale:
            return run
        group = run[start:index]
        if group:
            coefficient = _parse_hundreds(group)
            if coefficient is None or coefficient == 0:
                return run
            max_coefficient = (
                999 if previous_scale == _MAX_VALUE + 1 and scale == 10**3
                else (previous_scale // scale - 1 if previous_scale != _MAX_VALUE + 1 else 99)
            )
            if coefficient > max_coefficient:
                return run
        else:
            coefficient = 1
        total += coefficient * scale
        previous_scale = scale
        start = index + 1

    remainder_words = run[start:]
    if remainder_words:
        remainder = _parse_hundreds(remainder_words)
        if remainder is None or remainder == 0:
            return run
        if remainder >= previous_scale:
            return run
        total += remainder

    if total > _MAX_VALUE:
        return run
    return [str(total)]


def numbers_to_digits(words):
    """Replace valid Telugu cardinal runs with decimal digit tokens."""
    out, run = [], []
    for word in words:
        if word in _NUMBER_WORDS:
            run.append(word)
        else:
            out.extend(_parse_run(run))
            run = []
            out.append(word)
    out.extend(_parse_run(run))
    return out
