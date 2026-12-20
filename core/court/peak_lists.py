"""AI court checks for chemistry: compare a reported peak list with reference peak lists under a stated tolerance (part of #1984, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Inputs are exact: whole numbers, fractions or decimals written as text. A float is refused
because it is not exact.

Exact results: every difference, count, share and intensity ratio is an exact fraction, shown with a 12-place decimal next to it.

What this does and does not do: it pairs peaks that are already listed (a mass spectrum as m/z values, an infrared spectrum in cm^-1, a UV or
visible spectrum in nm, an NMR spectrum in ppm) with the peaks of reference lists the caller supplies, each with its source, and says "under
these assumptions the calculation gives: the reported list agrees with reference X on k of n peaks under tolerance T". It never says what a
substance is or that two spectra match; a qualified expert signs anything that names a substance match (#1996). It does not pick peaks from
raw data, holds no spectral library, downloads nothing, and gives no synthesis routes or quantities for making any substance (#1999).
"""
from bisect import bisect_left, bisect_right
from fractions import Fraction

from core.court import forensics, stats

MAX_PEAKS = 200
MAX_REFERENCES = 20
MAX_BITS = 256
MAX_LABEL = 240
MAX_SOURCE = 500
UNITS = ("m/z", "cm^-1", "nm", "ppm")
SIGNED_UNITS = ("ppm",)
TOLERANCE_KINDS = ("absolute", "relative")
PEAK_KEYS = (frozenset({"position"}), frozenset({"position", "intensity"}))
REPORTED_KEYS = frozenset({"unit", "source", "peaks"})
REFERENCE_KEYS = frozenset({"id", "version", "source", "source_date", "unit", "peaks"})
TOLERANCE_KEYS = frozenset({"kind", "value", "source"})
INTENSITY_KEYS = frozenset({"max_ratio", "source"})
MATCHING_RULE = ("A reported peak and a reference peak can pair when the absolute difference of their positions is at most the tolerance "
                 "(the boundary counts). All such pairs are taken closest first; ties go to the lower reference position, then the lower "
                 "reported position, then the earlier reference peak in its list, then the earlier reported peak in its list. A pair is "
                 "kept only when neither peak is already paired, so each reference peak pairs with at most one reported peak and each "
                 "reported peak with at most one reference peak.")
ASSUMPTIONS = ["both lists use the same unit and the same scale, and no unit is converted",
               "the reported positions were calibrated as their source says",
               "the tolerance and its source suit the instrument and the method",
               ("the reference entry was measured under conditions comparable to the reported one (for example ionisation energy, solvent, "
                "phase and resolution)")]
NOTE_NOT_ID = ("Agreement on peaks is not an identification and this result does not say what any substance is. Other substances can share "
               "these peaks, and a mixture can show peaks from several. A qualified expert signs anything that names a substance match (#1996).")
NOTE_MISSING = ("A reference peak missing from the reported list may be below the detection limit or cut by a reporting threshold. A reported "
                "peak with no partner may come from another substance, the background or noise.")
NOTE_GREEDY = ("Pairs are taken closest first. That is not a maximum matching: in a crowded region a different pairing could pair more "
               "peaks. Duplicate positions are kept as separate peaks.")
NOTE_INPUTS = "The peak lists are taken as given. Peak picking, calibration and the accuracy of the reference entry are not checked here."


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _num(value):
    return stats._num(value)


def _exact(raw):
    """An exact number, or None. Floats, bools, text that is not a number and anything with too many bits are refused."""
    if isinstance(raw, (bool, float)) or (type(raw) is int and raw.bit_length() > MAX_BITS):
        return None
    value = forensics.parse_number(raw)
    if value is None or value.numerator.bit_length() > MAX_BITS or value.denominator.bit_length() > MAX_BITS:
        return None
    return value


def _text(raw, limit):
    """Stripped text, or None when `raw` is not a plain str, is blank or is longer than `limit`."""
    if type(raw) is not str or len(raw) > limit or not raw.strip():
        return None
    return raw.strip()


def _peaks(raw, argument, unit):
    """([(position, intensity or None), ...], None) or (None, refusal)."""
    if type(raw) not in (list, tuple):
        return None, _fail("bad_peaks", argument=argument)
    if not raw:
        return None, _fail("empty_peaks", argument=argument)
    if len(raw) > MAX_PEAKS:
        return None, _fail("too_big", argument=argument)
    peaks = []
    for index, item in enumerate(raw):
        if type(item) is not dict or frozenset(item) not in PEAK_KEYS:
            return None, _fail("bad_peak", argument=argument, index=index)
        position = _exact(item["position"])
        if position is None or (unit not in SIGNED_UNITS and position <= 0):
            return None, _fail("bad_position", argument=argument, index=index)
        intensity = None
        if "intensity" in item:
            intensity = _exact(item["intensity"])
            if intensity is None or intensity <= 0:
                return None, _fail("bad_intensity", argument=argument, index=index)
        peaks.append((position, intensity))
    return peaks, None


def _peak_list(raw, argument, keys):
    """(fields, None) or (None, refusal). Fields hold the stripped labels, the unit and the parsed peaks."""
    if type(raw) is not dict or frozenset(raw) != keys:
        return None, _fail("bad_peak_list", argument=argument)
    unit = raw["unit"]
    if type(unit) is not str or unit not in UNITS:
        return None, _fail("unknown_unit", argument=argument)
    fields = {"unit": unit}
    source = _text(raw["source"], MAX_SOURCE)
    if source is None:
        return None, _fail("missing_source", argument=argument)
    fields["source"] = source
    for key in ("id", "version", "source_date"):
        if key in keys:
            label = _text(raw[key], MAX_LABEL)
            if label is None:
                return None, _fail("bad_reference_label", argument=argument, field=key)
            fields[key] = label
    peaks, refusal = _peaks(raw["peaks"], argument, unit)
    if refusal:
        return None, refusal
    fields["peaks"] = peaks
    return fields, None


def _tolerance(raw, unit):
    """((kind, value, source), None) or (None, refusal). A relative tolerance is a plain fraction of the reference position, below 1."""
    if type(raw) is not dict or frozenset(raw) != TOLERANCE_KEYS:
        return None, _fail("bad_tolerance")
    kind = raw["kind"]
    if type(kind) is not str or kind not in TOLERANCE_KINDS:
        return None, _fail("bad_tolerance")
    value = _exact(raw["value"])
    if value is None or value <= 0 or (kind == "relative" and value >= 1):
        return None, _fail("bad_tolerance")
    source = _text(raw["source"], MAX_SOURCE)
    if source is None:
        return None, _fail("missing_source", argument="tolerance")
    if kind == "relative" and unit in SIGNED_UNITS:
        return None, _fail("relative_tolerance_on_ppm")
    return (kind, value, source), None


def _intensity_check(raw):
    """(None, None) when not asked for, ((max_ratio, source), None), or (None, refusal)."""
    if raw is None:
        return None, None
    if type(raw) is not dict or frozenset(raw) != INTENSITY_KEYS:
        return None, _fail("bad_intensity_check")
    max_ratio = _exact(raw["max_ratio"])
    if max_ratio is None or max_ratio < 1:
        return None, _fail("bad_intensity_check")
    source = _text(raw["source"], MAX_SOURCE)
    if source is None:
        return None, _fail("missing_source", argument="intensity_check")
    return (max_ratio, source), None


def _allowed(tolerance, reference_position):
    kind, value, _ = tolerance
    return value if kind == "absolute" else value * abs(reference_position)


def _match(reference, reported, tolerance):
    """The kept pairs as (reference index, reported index), in reference order, under MATCHING_RULE."""
    order = sorted(range(len(reported)), key=lambda j: (reported[j][0], j))
    positions = [reported[j][0] for j in order]
    candidates = []
    for i, (f, _) in enumerate(reference):
        limit = _allowed(tolerance, f)
        for k in range(bisect_left(positions, f - limit), bisect_right(positions, f + limit)):
            j = order[k]
            r = reported[j][0]
            candidates.append((abs(r - f), f, r, i, j))
    candidates.sort()
    used_reference, used_reported, pairs = set(), set(), []
    for _, _, _, i, j in candidates:
        if i not in used_reference and j not in used_reported:
            used_reference.add(i)
            used_reported.add(j)
            pairs.append((i, j))
    return sorted(pairs)


def _tolerance_text(tolerance, unit):
    kind, value, _ = tolerance
    if kind == "absolute":
        return f"an absolute tolerance of {forensics.decimal_string(value)} {unit}"
    return f"a relative tolerance of {forensics.decimal_string(value)} of the reference position"


def _largest(peaks):
    values = [intensity for _, intensity in peaks if intensity is not None]
    return max(values) if values else None


def _intensities(check, pairs, reference, reported):
    """The per-pair ratio check: each list is scaled to its own largest intensity, and a pair is within when the ratio of the scaled reported
    intensity to the scaled reference intensity lies between 1 / max_ratio and max_ratio (both ends count)."""
    max_ratio, source = check
    top_reference, top_reported = _largest(reference), _largest(reported)
    rows, compared, within = [], 0, 0
    for i, j in pairs:
        ref_i, rep_i = reference[i][1], reported[j][1]
        if ref_i is None or rep_i is None:
            rows.append({"reference_index": i, "reported_index": j, "compared": False, "reason": "no_intensity"})
            continue
        ref_scaled, rep_scaled = ref_i / top_reference, rep_i / top_reported
        ratio = rep_scaled / ref_scaled
        ok = 1 / max_ratio <= ratio <= max_ratio
        compared += 1
        within += ok
        rows.append({"reference_index": i, "reported_index": j, "compared": True, "reported_scaled": _num(rep_scaled),
                     "reference_scaled": _num(ref_scaled), "ratio": _num(ratio), "within": ok})
    return {"max_ratio": _num(max_ratio), "source": source, "scaled_to": "the largest intensity in each list", "pairs": rows,
            "compared": compared, "within": within, "outside": compared - within, "not_compared": len(pairs) - compared,
            "note": "A ratio check for each pair, not a score. Relative intensities depend on the instrument and its settings."}


def _compare(reported, reference, tolerance):
    """The shared core of compare_peaks and rank_references: pairs, lists and exact totals."""
    pairs = _match(reference["peaks"], reported["peaks"], tolerance)
    paired_reference = {i for i, _ in pairs}
    paired_reported = {j for _, j in pairs}
    rows, total, largest = [], Fraction(0), None
    for i, j in pairs:
        f, r = reference["peaks"][i][0], reported["peaks"][j][0]
        gap = abs(r - f)
        total += gap
        largest = gap if largest is None or gap > largest else largest
        rows.append({"reference_index": i, "reported_index": j, "reference_position": _num(f), "reported_position": _num(r),
                     "difference": _num(r - f), "abs_difference": _num(gap), "allowed": _num(_allowed(tolerance, f))})
    n, m, k = len(reference["peaks"]), len(reported["peaks"]), len(pairs)
    return {"pairs": pairs, "rows": rows, "n": n, "m": m, "k": k, "total": total, "largest": largest,
            "share": Fraction(k, n), "share_reported": Fraction(k, m),
            "unmatched": [{"index": j, "position": _num(p)} for j, (p, _) in enumerate(reported["peaks"]) if j not in paired_reported],
            "missing": [{"index": i, "position": _num(p)} for i, (p, _) in enumerate(reference["peaks"]) if i not in paired_reference]}


def _reference_echo(reference):
    return {key: reference[key] for key in ("id", "version", "source", "source_date")} | {"n_peaks": len(reference["peaks"])}


def _tolerance_echo(tolerance, unit):
    kind, value, source = tolerance
    return {"kind": kind, "value": _num(value), "unit": unit if kind == "absolute" else "fraction of the reference position", "source": source}


def _agreement(reference, k, n, tolerance, unit):
    return (f"Under these assumptions the calculation gives: the reported list agrees with reference {reference['id']} version "
            f"{reference['version']} on {k} of {n} reference peaks under {_tolerance_text(tolerance, unit)}.")


# ---------------------------------------------------------------- one reference

def compare_peaks(reported, reference, tolerance, intensity_check=None) -> dict:
    """Pair the peaks of a reported list with the peaks of one reference list under a stated tolerance, by MATCHING_RULE.

    `reported` is {"unit", "source", "peaks"}; `reference` is {"id", "version", "source", "source_date", "unit", "peaks"}; each peak is
    {"position"} or {"position", "intensity"}. `tolerance` is {"kind": "absolute" or "relative", "value", "source"}. With `intensity_check`
    {"max_ratio", "source"}, each pair where both peaks carry an intensity is also checked as a ratio, never as a score."""
    rep, refusal = _peak_list(reported, "reported", REPORTED_KEYS)
    if refusal:
        return refusal
    ref, refusal = _peak_list(reference, "reference", REFERENCE_KEYS)
    if refusal:
        return refusal
    if rep["unit"] != ref["unit"]:
        return _fail("unit_mismatch")
    tol, refusal = _tolerance(tolerance, rep["unit"])
    if refusal:
        return refusal
    check, refusal = _intensity_check(intensity_check)
    if refusal:
        return refusal
    result = _compare(rep, ref, tol)
    n, m, k = result["n"], result["m"], result["k"]
    return {"ok": True, "unit": rep["unit"], "reported": {"source": rep["source"], "n_peaks": m}, "reference": _reference_echo(ref),
            "tolerance": _tolerance_echo(tol, rep["unit"]), "matching_rule": MATCHING_RULE,
            "matched": result["rows"], "reported_unmatched": result["unmatched"], "reference_missing": result["missing"],
            "counts": {"reference": n, "reported": m, "matched": k, "reported_unmatched": m - k, "reference_missing": n - k},
            "share_of_reference_matched": _num(result["share"]), "share_of_reported_matched": _num(result["share_reported"]),
            "total_abs_difference": _num(result["total"]),
            "largest_abs_difference": _num(result["largest"]) if result["largest"] is not None else None,
            "intensity": _intensities(check, result["pairs"], ref["peaks"], rep["peaks"]) if check else None,
            "statement": _agreement(ref, k, n, tol, rep["unit"]),
            "assumptions": list(ASSUMPTIONS),
            "notes": [NOTE_NOT_ID, NOTE_MISSING, NOTE_GREEDY, NOTE_INPUTS]}
