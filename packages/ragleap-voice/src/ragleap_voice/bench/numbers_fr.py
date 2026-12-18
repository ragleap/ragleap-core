"""Standard French cardinal-number normalization for benchmark text.

This opt-in module recognizes standalone masculine cardinals from zéro through
the CLDR billiard scale (10**15), including French 70/80/90 composition. It does
not infer grammatical role, so ordinary uses of ``un`` can also be normalized.
Ordinals, dates, fractions, currency, inflections, and regional forms such as
French Canadian number words are outside scope.

The spellings and composition rules follow Unicode ICU's French RBNF data. The
source is cited at the exact ICU revision in the package README and tests. No
external word list is bundled or used at runtime.
"""

_UNITS = {
    "zéro": 0,
    "un": 1,
    "deux": 2,
    "trois": 3,
    "quatre": 4,
    "cinq": 5,
    "six": 6,
    "sept": 7,
    "huit": 8,
    "neuf": 9,
}
_TEENS = {
    "dix": 10,
    "onze": 11,
    "douze": 12,
    "treize": 13,
    "quatorze": 14,
    "quinze": 15,
    "seize": 16,
}
_TENS = {
    "vingt": 20,
    "trente": 30,
    "quarante": 40,
    "cinquante": 50,
    "soixante": 60,
}
_LARGE_SCALES = {
    "million": 10**6,
    "millions": 10**6,
    "milliard": 10**9,
    "milliards": 10**9,
    "billion": 10**12,
    "billions": 10**12,
    "billiard": 10**15,
    "billiards": 10**15,
}
_SINGULAR_SCALES = {"million", "milliard", "billion", "billiard"}
_PLURAL_SCALES = {"millions", "milliards", "billions", "billiards"}
_SCALE_WORDS = {"mille", *_LARGE_SCALES}
_NUMBER_WORDS = (
    set(_UNITS) | set(_TEENS) | set(_TENS) | _SCALE_WORDS
    | {"cent", "cents", "vingts"}
)
_UNDER_20_WORDS = set(_UNITS) | set(_TEENS)
_HUNDRED_WORDS = {"cent", "cents"}


def numbers_to_digits(words):
    """Replace recognized runs of French cardinal words with digits."""
    out, run = [], []
    for index, word in enumerate(words):
        next_word = words[index + 1] if index + 1 < len(words) else ""
        if word in _NUMBER_WORDS:
            run.append(word)
        elif word == "et" and run and next_word in _NUMBER_WORDS:
            # Keep both valid and malformed conjunctions together. Only the
            # French 21/31/41/51/61 and 71 patterns accept "et".
            run.append(word)
        else:
            out.extend(_parse_run(run))
            run = []
            out.append(word)
    out.extend(_parse_run(run))
    return out


def _parse_run(run):
    if not run:
        return []

    # As in the English normalizer, consecutive unit words may be read digit
    # by digit (for example, "un deux trois" -> "123").
    if len(run) > 1 and all(word in _UNITS for word in run):
        return ["".join(str(_UNITS[word]) for word in run)]

    value = _parse_cardinal(run)
    if value is not None:
        return [str(value)]

    # Do not partially rewrite malformed scale, hundred, or conjunction
    # sequences. Adjacent under-100 cardinals without those markers can still
    # be separate spoken values, e.g. "vingt trente" -> "20 30".
    if "vingts" in run and run != ["quatre", "vingts"]:
        return run
    if run == ["soixante", "onze"]:
        return run
    if any(word in _SCALE_WORDS | _HUNDRED_WORDS | {"et"} for word in run):
        return run

    values = []
    index = 0
    while index < len(run):
        for end in range(len(run), index, -1):
            value = _parse_under_100(run[index:end])
            if value is not None:
                values.append(str(value))
                index = end
                break
        else:
            return run
    return values


def _parse_under_20(words):
    if len(words) == 1:
        word = words[0]
        if word in _UNITS:
            return _UNITS[word]
        return _TEENS.get(word)
    if len(words) == 2 and words[0] == "dix" and words[1] in (
        "sept", "huit", "neuf"
    ):
        return 10 + _UNITS[words[1]]
    return None


def _parse_under_100(words):
    if not words:
        return None
    if len(words) <= 2:
        value = _parse_under_20(words)
        if value is not None:
            return value
    if len(words) == 1:
        word = words[0]
        if word in _TENS:
            return _TENS[word]
        return _parse_under_20(words)

    if words[0] == "quatre":
        if len(words) == 2 and words[1] in ("vingt", "vingts"):
            return 80
        if len(words) >= 3 and words[1] == "vingt":
            remainder = _parse_under_20(words[2:])
            if remainder is not None and 1 <= remainder <= 19:
                return 80 + remainder
        return None

    base = _TENS.get(words[0])
    if base is None:
        return None
    tail = words[1:]
    if base in (20, 30, 40, 50):
        if len(tail) == 1 and tail[0] in _UNITS and _UNITS[tail[0]] >= 2:
            return base + _UNITS[tail[0]]
        if tail == ["et", "un"]:
            return base + 1
        return None

    # Soixante forms 70-79. Seventy-one is "soixante et onze"; the other
    # numbers use "soixante-dix" through "soixante-dix-neuf".
    if base == 60:
        if tail == ["et", "un"]:
            return 61
        if tail == ["et", "onze"]:
            return 71
        remainder = _parse_under_20(tail)
        if remainder is not None and 10 <= remainder <= 19 and remainder != 11:
            return 60 + remainder
    return None


def _parse_under_1000(words, following_scale=None):
    if not words:
        return None

    # Mille is a numeral, while million and larger scales are nouns.
    # An exact eighty at the end of a scale coefficient agrees accordingly.
    if following_scale is not None and words[-2:] in (
        ["quatre", "vingt"], ["quatre", "vingts"]
    ):
        expected = "vingt" if following_scale == "mille" else "vingts"
        if words[-1] != expected:
            return None

    if words[0] == "cent":
        if len(words) == 1:
            return 100
        remainder = _parse_under_100(words[1:])
        if remainder is None or remainder == 0:
            return None
        return 100 + remainder

    if len(words) >= 2 and words[0] in _UNITS and 2 <= _UNITS[words[0]] <= 9:
        multiplier = _UNITS[words[0]]
        if words[1] in _HUNDRED_WORDS:
            tail = words[2:]
            if words[1] == "cents":
                # The plural also survives before a scale noun.
                if tail or following_scale == "mille":
                    return None
                return multiplier * 100
            if not tail:
                # A bare multiplied cent is standard before mille only.
                return multiplier * 100 if following_scale == "mille" else None
            remainder = _parse_under_100(tail)
            if remainder is None or remainder == 0:
                return None
            return multiplier * 100 + remainder

    return _parse_under_100(words)


def _parse_under_million(words, following_scale=None):
    if not words:
        return None
    if "mille" not in words:
        return _parse_under_1000(words, following_scale=following_scale)
    if words.count("mille") != 1:
        return None

    split_at = words.index("mille")
    left, right = words[:split_at], words[split_at + 1:]
    if left == ["un"]:
        # Standard French uses "mille", not "un mille".
        return None
    if left:
        coefficient = _parse_under_1000(left, following_scale="mille")
        if coefficient is None or not 2 <= coefficient <= 999:
            return None
    else:
        coefficient = 1
    if right:
        remainder = _parse_under_1000(right, following_scale=following_scale)
        if remainder is None or remainder == 0:
            return None
    else:
        remainder = 0
    return coefficient * 1000 + remainder


def _parse_cardinal(words):
    if not words:
        return None
    if not any(word in _SCALE_WORDS for word in words):
        return _parse_under_1000(words)

    total = 0
    remaining = list(words)
    previous_scale = None
    saw_scale = False

    while remaining:
        scale_index = next(
            (index for index, word in enumerate(remaining) if word in _SCALE_WORDS),
            None,
        )
        if scale_index is None:
            tail = _parse_under_1000(remaining)
            if tail is None or tail == 0:
                return None
            return total + tail

        scale_word = remaining[scale_index]
        group = remaining[:scale_index]
        scale = 1000 if scale_word == "mille" else _LARGE_SCALES[scale_word]

        if scale_word == "mille" and not group:
            coefficient = 1
        else:
            if not group:
                return None
            coefficient = _parse_under_million(group, following_scale=scale_word)
            if coefficient is None or coefficient == 0:
                return None

        if scale_word == "mille":
            if group == ["un"] or coefficient > 999999:
                return None
        elif scale_word in _SINGULAR_SCALES:
            if coefficient != 1 or group != ["un"]:
                return None
        elif scale_word in _PLURAL_SCALES and coefficient <= 1:
            return None

        if previous_scale is not None and scale >= previous_scale:
            return None
        total += coefficient * scale
        previous_scale = scale
        saw_scale = True
        remaining = remaining[scale_index + 1:]

    return total if saw_scale else None
