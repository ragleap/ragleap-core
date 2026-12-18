"""Arabic cardinal number normalization for benchmark text.

Standalone Modern Standard Arabic cardinal number words from zero through
trillions are turned into digits, including the conjunction و that joins the
parts of a number ("واحد وعشرون"), the dual forms ("ألفان", "مئتان") and the
accusative forms a transcript tends to produce ("ألفًا", "عشرين").

The ة-less unit forms a feminine noun takes ("ثلاث سنوات", "خمس دقائق", and
"ثماني" in front of عشرة) are read as units, a hundred written as two words
multiplies the unit in front of it ("ثلاث مائة" -> 300), and the conjunction
form وأحد counts only in front of a teen word, since folding would otherwise
turn "وأحد الأشخاص" ("and one of the people") into the number one.

Out of scope, as in the Turkish module: ordinals, dates, currency, decimals,
dialect forms (Egyptian, Gulf, Levantine, Maghrebi) and inflected forms that
are not part of a cardinal number.
"""
import re

_MARKS = re.compile("[\u064b-\u0652\u0670\u0640]")
_FORMS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه",
                        "ؤ": "و", "ئ": "ي"})


def _fold(word):
    """Strip the marks and unify the letter forms a transcript may vary on."""
    return _MARKS.sub("", word).translate(_FORMS)


def _keys(values):
    return {_fold(word): value for word, value in values.items()}


_UNITS = _keys({
    "صفر": 0, "واحد": 1, "واحدة": 1, "اثنان": 2, "اثنين": 2, "اثنتان": 2, "اثنتين": 2,
    "ثلاثة": 3, "أربعة": 4, "خمسة": 5, "ستة": 6, "سبعة": 7, "ثمانية": 8, "تسعة": 9,
    # The ة-less forms go with a feminine noun ("ثلاث سنوات", "خمس دقائق") and
    # also stand in front of عشرة ("ثماني عشرة"); they are units all the same.
    "ثلاث": 3, "أربع": 4, "خمس": 5, "ست": 6, "سبع": 7, "ثمان": 8, "ثماني": 8, "تسع": 9,
})
_TEENS = _keys({"عشر": 10, "عشرة": 10})
_TENS = _keys({
    "عشرون": 20, "عشرين": 20, "ثلاثون": 30, "ثلاثين": 30, "أربعون": 40, "أربعين": 40,
    "خمسون": 50, "خمسين": 50, "ستون": 60, "ستين": 60, "سبعون": 70, "سبعين": 70,
    "ثمانون": 80, "ثمانين": 80, "تسعون": 90, "تسعين": 90,
})
_HUNDREDS = _keys({
    "مائة": 100, "مئة": 100, "مائتان": 200, "مئتان": 200, "مائتين": 200, "مئتين": 200,
    "ثلاثمائة": 300, "أربعمائة": 400, "خمسمائة": 500, "ستمائة": 600, "سبعمائة": 700,
    "ثمانمائة": 800, "تسعمائة": 900,
})
_SCALES = _keys({
    "ألف": 10 ** 3, "ألفا": 10 ** 3, "آلاف": 10 ** 3, "ألفان": 2 * 10 ** 3, "ألفين": 2 * 10 ** 3,
    "مليون": 10 ** 6, "ملايين": 10 ** 6, "مليونان": 2 * 10 ** 6, "مليونين": 2 * 10 ** 6,
    "مليار": 10 ** 9, "مليارات": 10 ** 9, "ملياران": 2 * 10 ** 9, "مليارين": 2 * 10 ** 9,
    "تريليون": 10 ** 12, "تريليونات": 10 ** 12,
    "تريليونان": 2 * 10 ** 12, "تريليونين": 2 * 10 ** 12,
})
_DUAL_SCALES = {_fold(word) for word in (
    "ألفان", "ألفين", "مليونان", "مليونين", "ملياران", "مليارين",
    "تريليونان", "تريليونين")}
# "أحد عشر" and "اثنا عشر" start with a head that is not a number on its own,
# so the pair is read as one token.
_TEEN_HEADS = _keys({"أحد": 11, "إحدى": 11, "اثنا": 12, "اثني": 12, "اثنتا": 12, "اثنتي": 12})
# The same heads as written, before folding, so that وأحد ("and one of") is not
# read as the number واحد ("one").
_TEEN_HEAD_SPELLINGS = {"أحد", "إحدى", "اثنا", "اثني", "اثنتا", "اثنتي"}

_NUMBER_WORDS = set(_UNITS) | set(_TEENS) | set(_TENS) | set(_HUNDREDS) | set(_SCALES)


def _value_of(word):
    if word in _UNITS:
        return (_UNITS[word], "unit")
    if word in _TEENS:
        return (_TEENS[word], "teen")
    if word in _TENS:
        return (_TENS[word], "tens")
    if word in _HUNDREDS:
        return (_HUNDREDS[word], "hundred")
    return (_SCALES[word], "dual" if word in _DUAL_SCALES else "scale")


def numbers_to_digits(words):
    """Replace recognized runs of Arabic cardinal number words with digits."""
    folded = [_fold(word) for word in words]
    items = []
    index = 0
    while index < len(folded):
        word = folded[index]
        raw = words[index]
        # Folding turns وأحد into واحد, so the conjunction is read from the
        # spelling the transcript actually used.
        if raw.startswith("و") and raw[1:] in _TEEN_HEAD_SPELLINGS:
            if index + 1 < len(folded) and folded[index + 1] in _TEENS:
                items.append((_TEEN_HEADS[_fold(raw[1:])], "teen"))
                index += 2
                continue
            items.append(None)
            index += 1
            continue
        if (word in _TEEN_HEADS and index + 1 < len(folded)
                and folded[index + 1] in _TEENS):
            items.append((_TEEN_HEADS[word], "teen"))
            index += 2
            continue
        if word in _NUMBER_WORDS:
            items.append(_value_of(word))
        elif word.startswith("و") and word[1:] in _NUMBER_WORDS:
            items.append(_value_of(word[1:]))
        elif (word.startswith("و") and word[1:] in _TEEN_HEADS
                and index + 1 < len(folded) and folded[index + 1] in _TEENS):
            # "وأحد عشر" is 11, but "وأحد الأشخاص" ("and one of the people") is
            # prose, so the conjunction form counts only in front of a teen.
            items.append((_TEEN_HEADS[word[1:]], "teen"))
        else:
            items.append(None)
        index += 1

    out = []
    run = []
    for item, word in zip(items, words):
        if item is None:
            out.extend(_parse_run(run))
            run = []
            out.append(word)
        else:
            run.append(item)
    out.extend(_parse_run(run))
    return out


def _parse_run(run):
    if not run:
        return []
    total = 0
    section = 0
    last_kind = None
    last_scale = None
    out = []

    def flush():
        nonlocal total, section, last_kind, last_scale
        if total or section or last_kind is not None:
            out.append(str(total + section))
        total = section = 0
        last_kind = last_scale = None

    for value, kind in run:
        if kind == "teen":
            # ثلاثة عشر is 13: the teen word continues the unit in front of it.
            if last_kind not in (None, "unit"):
                flush()
            section += value
            last_kind = "teen"
        elif kind == "unit":
            if last_kind in ("unit", "teen", "tens"):
                flush()
            section += value
            last_kind = "unit"
        elif kind == "tens":
            # Arabic reads the unit first: واحد وعشرون is 21, not 1 and 20.
            if last_kind in ("tens", "teen"):
                flush()
            section += value
            last_kind = "tens"
        elif kind == "hundred":
            if last_kind in ("hundred", "teen"):
                flush()
            # "ثلاث مائة" is 300: a hundred written as two words multiplies the
            # unit in front of it, the way "ثلاثة آلاف" already multiplies by a scale.
            if last_kind == "unit" and 0 < section < 10:
                section *= value
            else:
                section += value
            last_kind = "hundred"
        elif kind == "dual":
            if section:
                flush()
            total += value
            last_scale = value
            last_kind = None
        else:
            if last_scale is not None and value >= last_scale:
                if total:
                    out.append(str(total))
                total = 0
                last_scale = None
            total += (section or 1) * value
            section = 0
            last_scale = value
            last_kind = None

    flush()
    return out
