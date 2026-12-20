"""AI court checks: insurance claim signals and a written list of typologies as review signals (part of #1993, in the toolkit #1973).

Plain code, standard library only: no network, no database, no files and no model. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Off by default: nothing calls this module yet.

Every claim and policy event carries the evidence item that records it (`ref`, written E1, E2, ... as the ledger writes it), and every
finding lists the position and ref of each record behind it. Claims, policies, claimants, addresses, accounts, phones, repairers and
providers are opaque case-local ids, never names. Amounts are exact; a float is refused. Windows, limits and bands come from the caller
with their source: this module knows no threshold.

A claim dated before its cover started is a fact of the records. Everything else here is a signal to review, not proof. False-positive
rates are not measured, because that needs labelled cases, and each result lists innocent reasons for the same pattern. Results never name
a cause or a person; a qualified human expert signs anything that does (#1996).

TYPOLOGIES is the written list of commonly cited typologies, each paraphrased from a fetched, dated public source, with its innocent
explanations, the toolkit checks that look at the same pattern, and no false-positive rate.
"""
import copy

from core.court import finance_checks as F
from core.court import stats

MAX_ENTRIES = F.MAX_ENTRIES
MAX_GROUPS = F.MAX_GROUPS
MAX_WINDOW = F.MAX_WINDOW
MAX_SOURCE = F.MAX_SOURCE
CLAIM_KEYS = ("claimant", "address", "bank_account", "phone", "repairer", "provider")
EVENTS = ("start", "increase", "cancel")
_CLAIM_FIELDS = {"claim", "policy", "ref", "filed", "loss", "amount", "unit", *CLAIM_KEYS}
_CLAIM_REQUIRED = ("claim", "policy", "ref", "filed")
_POLICY_FIELDS = {"policy", "ref", "event", "date"}
NOT_MEASURED = F.NOT_MEASURED
NOTE_SIGNAL = "A signal to review, not proof. It does not show why a claim was made and it names no person."
NOTE_FACT = "Under these assumptions the calculation gives the dates listed. A date before cover started is a fact of the records, not a cause."
NOTE_REFS = F.NOTE_REFS
TIMING_INNOCENT = ["cover bought or raised because a new risk began, such as a new car, home, trip or valuable item",
                   "a genuine loss that happened by chance soon after cover began or was raised",
                   "a cancellation that followed the loss, or one the policyholder did not plan",
                   "a date typed wrongly in the claim or the policy record",
                   "cover agreed or backdated to a date earlier than the start date recorded"]
REPEAT_INNOCENT = ["a large household or family that shares one address, phone or bank account",
                   "a busy repairer, garage, clinic or provider, including one the insurer itself recommends",
                   "a landlord, fleet or business that insures many items under one contact",
                   "a broker or claims handler whose details were entered in place of the claimant's",
                   "several genuine losses from one event, such as a storm or a flood"]
AMOUNT_INNOCENT = ["a fixed price list, standard repair cost or agreed settlement for a common kind of claim",
                   "a quote capped below the limit by agreement, or a claim trimmed to fit a fast-track process the insurer offers",
                   "the same item lost or damaged by several people, such as one model of phone or one kind of window",
                   "a deductible or excess taken off a round loss, which can leave many claims at one amount",
                   "a limit the claimant did not know about"]


def _id_or_none(value):
    return value if F._id(value) else None


_CHECKS = {
    "ref": ("bad_ref", lambda v: v if type(v) is str and F._REF.fullmatch(v) else None),
    "claim": ("bad_claim", _id_or_none),
    "policy": ("bad_policy", _id_or_none),
    "filed": ("bad_date", F._day),
    "loss": ("bad_date", F._day),
    "date": ("bad_date", F._day),
    "amount": ("bad_amount", lambda v: F._exact(v, 0) or None),          # above zero: a zero amount is refused too
    "unit": ("bad_unit", lambda v: v if F._text(v, F.MAX_UNIT) else None),
    "event": ("bad_event", lambda v: v if type(v) is str and v in EVENTS else None),
    "claimant": ("bad_claimant", _id_or_none),
    "address": ("bad_address", _id_or_none),
    "bank_account": ("bad_bank_account", _id_or_none),
    "phone": ("bad_phone", _id_or_none),
    "repairer": ("bad_repairer", _id_or_none),
    "provider": ("bad_provider", _id_or_none),
}


def _rows(raw, fields, required, name):
    """The records checked, as (list of dicts with parsed values, None), or (None, failure). A field that is present is checked even when it
    is None: None never means absent."""
    if not isinstance(raw, (list, tuple)) or len(raw) > MAX_ENTRIES:
        return None, F._fail("bad_entries", list=name)
    out = []
    for i, e in enumerate(raw):
        if not isinstance(e, dict):
            return None, F._fail("bad_entry", list=name, index=i)
        if not all(type(k) is str for k in e):
            return None, F._fail("unknown_field", list=name, index=i, field=None)
        unknown = sorted(k for k in e if k not in fields)
        if unknown:
            return None, F._fail("unknown_field", list=name, index=i, field=unknown[0])
        missing = sorted(set(required) - set(e))
        if missing:
            return None, F._fail("missing_field", list=name, index=i, field=missing[0])
        row = {"index": i}
        for k in sorted(e):
            code, check = _CHECKS[k]
            value = check(e[k])
            if value is None:
                return None, F._fail(code, list=name, index=i, field=k)
            row[k] = value
        out.append(row)
    return out, None


def _claims(raw):
    rows, err = _rows(raw, _CLAIM_FIELDS, _CLAIM_REQUIRED, "claims")
    if err:
        return None, err
    seen = set()
    for r in rows:
        if r["claim"] in seen:
            return None, F._fail("duplicate_claim", list="claims", index=r["index"])
        seen.add(r["claim"])
    return rows, None


def _policies(raw):
    """Policy events grouped by policy: {"start": row, "cancel": row or None, "increase": [rows]}, or a failure. Each policy needs one
    start; it may have one cancel and any number of increases, none dated before the start."""
    rows, err = _rows(raw, _POLICY_FIELDS, ("policy", "ref", "event", "date"), "policies")
    if err:
        return None, err
    out = {}
    for r in rows:
        p = out.setdefault(r["policy"], {"start": None, "cancel": None, "increase": []})
        if r["event"] == "increase":
            p["increase"].append(r)
        elif r["event"] == "start" and p["start"] is not None:
            return None, F._fail("duplicate_start", list="policies", index=r["index"])
        elif r["event"] == "cancel" and p["cancel"] is not None:
            return None, F._fail("duplicate_cancel", list="policies", index=r["index"])
        else:
            p[r["event"]] = r
    for policy in sorted(out):
        p = out[policy]
        if p["start"] is None:
            first = min([r["index"] for r in p["increase"]] + ([p["cancel"]["index"]] if p["cancel"] else []))
            return None, F._fail("missing_start", list="policies", index=first)
        for r in p["increase"] + ([p["cancel"]] if p["cancel"] else []):
            if r["date"] < p["start"]["date"]:
                return None, F._fail("bad_policy_dates", list="policies", index=r["index"])
        p["increase"].sort(key=lambda r: (r["date"], r["index"]))
    return out, None


def _cite(row, name):
    return {"list": name, "index": row["index"], "ref": row["ref"]}


def _source(raw):
    return raw if F._text(raw, MAX_SOURCE) else None


class _Capped:
    """Lists that stop at MAX_GROUPS items each and remember whether anything was left out."""

    def __init__(self):
        self.truncated = False

    def add(self, items, item):
        if len(items) >= MAX_GROUPS:
            self.truncated = True
        else:
            items.append(item)


# ---------------------------------------------------------------- timing

def claim_timing(claims, policies, window_days, source) -> dict:
    """Claims filed at most `window_days` days after their policy started or after a cover increase, and claims filed at most `window_days`
    days before the policy was cancelled (0 means the same day). The window comes from the caller with its `source`. As facts: claims filed
    before cover started, claims whose loss date is before cover started, and claims whose policy is not in the list."""
    rows, err = _claims(claims)
    if err:
        return err
    pols, err = _policies(policies)
    if err:
        return err
    days = F._window(window_days)
    if days is None:
        return F._fail("bad_window")
    if _source(source) is None:
        return F._fail("bad_source")
    cap = _Capped()
    after_start, after_increase, before_cancel = [], [], []
    filed_before, loss_before, no_policy = [], [], []
    for c in sorted(rows, key=lambda r: (r["filed"], r["index"])):
        p = pols.get(c["policy"])
        base = {"claim": c["claim"], "policy": c["policy"], "filed": c["filed"].isoformat()}
        if p is None:
            cap.add(no_policy, {**base, "entries": [_cite(c, "claims")]})
            continue
        start = p["start"]
        lead = (c["filed"] - start["date"]).days
        if 0 <= lead <= days:
            cap.add(after_start, {**base, "start": start["date"].isoformat(), "days_after": lead,
                                  "entries": [_cite(c, "claims"), _cite(start, "policies")]})
        if lead < 0:
            cap.add(filed_before, {**base, "start": start["date"].isoformat(), "days_before_start": -lead,
                                   "entries": [_cite(c, "claims"), _cite(start, "policies")]})
        if "loss" in c and c["loss"] < start["date"]:
            cap.add(loss_before, {**base, "loss": c["loss"].isoformat(), "start": start["date"].isoformat(),
                                  "days_before_start": (start["date"] - c["loss"]).days, "entries": [_cite(c, "claims"), _cite(start, "policies")]})
        for inc in p["increase"]:
            gap = (c["filed"] - inc["date"]).days
            if 0 <= gap <= days:
                cap.add(after_increase, {**base, "increase": inc["date"].isoformat(), "days_after": gap,
                                         "entries": [_cite(c, "claims"), _cite(inc, "policies")]})
        cancel = p["cancel"]
        if cancel is not None and 0 <= (cancel["date"] - c["filed"]).days <= days:
            cap.add(before_cancel, {**base, "cancel": cancel["date"].isoformat(), "days_before": (cancel["date"] - c["filed"]).days,
                                    "entries": [_cite(c, "claims"), _cite(cancel, "policies")]})
    return {"ok": True, "window_days": days, "source": source, "claims": len(rows), "policies": len(pols),
            "after_start": after_start, "after_increase": after_increase, "before_cancel": before_cancel,
            "facts": {"filed_before_start": filed_before, "loss_before_start": loss_before, "no_policy": no_policy},
            "truncated": cap.truncated, **F._signal(TIMING_INNOCENT),
            "assumptions": ["the window applied to these policies and dates, as the source says",
                            "`filed` is the date the claim was made and `loss` the date of the loss; the windows use `filed`, the loss fact uses `loss`",
                            "every start, increase and cancel event of each policy is in the list"],
            "notes": [NOTE_SIGNAL, NOTE_FACT, NOTE_REFS,
                      "The false-positive rate and innocent explanations belong to the three signal lists; the facts are facts of the records."]}


# ---------------------------------------------------------------- repeats

def _min_claims(raw):
    return raw if type(raw) is int and 2 <= raw <= MAX_ENTRIES else None


def _keys(raw):
    if (not isinstance(raw, (list, tuple)) or not raw or len(raw) > len(CLAIM_KEYS)
            or any(type(k) is not str or k not in CLAIM_KEYS for k in raw) or len(set(raw)) != len(raw)):
        return None
    return [k for k in CLAIM_KEYS if k in raw]


def repeated_claimants(claims, keys, min_claims, window_days, source) -> dict:
    """For each key in `keys` (claimant, address, bank_account, phone, repairer, provider), windows where one opaque id appears on at least
    `min_claims` claims filed within `window_days` days of the first claim in the window. Only windows not inside a window already listed
    are shown. The count and the window come from the caller with their `source`."""
    rows, err = _claims(claims)
    if err:
        return err
    fields = _keys(keys)
    if fields is None:
        return F._fail("bad_keys")
    least = _min_claims(min_claims)
    if least is None:
        return F._fail("bad_min_claims")
    days = F._window(window_days)
    if days is None:
        return F._fail("bad_window")
    if _source(source) is None:
        return F._fail("bad_source")
    cap = _Capped()
    groups, with_key = [], {}
    for key in fields:
        by = {}
        for r in rows:
            if key in r:
                by.setdefault(r[key], []).append(r)
        with_key[key] = sum(len(v) for v in by.values())
        for value in sorted(by):
            run = sorted(by[value], key=lambda r: (r["filed"], r["index"]))
            end, last_end = 0, -1
            for start, first in enumerate(run):
                end = max(end, start)
                while end < len(run) and (run[end]["filed"] - first["filed"]).days <= days:
                    end += 1
                if end - start >= least and end - 1 != last_end:
                    part = run[start:end]
                    cap.add(groups, {"key": key, "value": value, "count": len(part), "first_filed": first["filed"].isoformat(),
                                     "last_filed": part[-1]["filed"].isoformat(), "span_days": (part[-1]["filed"] - first["filed"]).days,
                                     "claims": [r["claim"] for r in part], "entries": [_cite(r, "claims") for r in part]})
                    last_end = end - 1
    return {"ok": True, "keys": fields, "min_claims": least, "window_days": days, "source": source, "claims": len(rows), "with_key": with_key,
            "groups": groups, "truncated": cap.truncated, **F._signal(REPEAT_INNOCENT),
            "assumptions": ["the count and window applied to these claims, as the source says", "an id means the same thing on every claim",
                            "every claim in the period is in the list", "the window uses `filed`"],
            "notes": [NOTE_SIGNAL, NOTE_REFS, "A count that reaches the threshold is arithmetic. What links the claims is for a person to find out."]}


# ---------------------------------------------------------------- amounts

def amount_patterns(claims, limit, band, source) -> dict:
    """Claims whose amount is at least `limit - band` and below `limit` (just under a stated authority or reporting limit), and groups of
    claims with the same exact amount. The limit and the band come from the caller with their `source`. Claims without an amount are left
    out and counted."""
    rows, err = _claims(claims)
    if err:
        return err
    top = F._exact(limit, 0)
    if top is None or top == 0:
        return F._fail("bad_limit")
    width = F._exact(band, 0)
    if width is None or width == 0 or width > top:
        return F._fail("bad_band")
    if _source(source) is None:
        return F._fail("bad_source")
    priced = [r for r in rows if "amount" in r]
    unit, mixed = F._unit(priced)
    if mixed:
        return F._fail("mixed_units")
    if not F._bounded([r["amount"] for r in priced] + [top, width]):
        return F._fail("too_big")
    cap = _Capped()
    floor = top - width
    under = []
    for r in sorted(priced, key=lambda r: (r["filed"], r["index"])):
        if floor <= r["amount"] < top:
            cap.add(under, {"claim": r["claim"], "amount": stats._num(r["amount"]), "below_limit_by": stats._num(top - r["amount"]),
                            "filed": r["filed"].isoformat(), "entries": [_cite(r, "claims")]})
    by = {}
    for r in priced:
        by.setdefault(r["amount"], []).append(r)
    repeated = []
    for amount in sorted(by):
        group = sorted(by[amount], key=lambda r: (r["filed"], r["index"]))
        if len(group) > 1:
            cap.add(repeated, {"amount": stats._num(amount), "count": len(group), "claims": [r["claim"] for r in group],
                               "entries": [_cite(r, "claims") for r in group]})
    return {"ok": True, "limit": stats._num(top), "band": stats._num(width), "band_floor": stats._num(floor), "source": source, "unit": unit,
            "claims": len(rows), "with_amount": len(priced), "at_or_above_limit": sum(1 for r in priced if r["amount"] >= top),
            "just_under": under, "repeated_amounts": repeated, "truncated": cap.truncated, **F._signal(AMOUNT_INNOCENT),
            "assumptions": ["the limit and band applied to these claims and dates, as the source says",
                            "the amounts are the amounts claimed, all in one unit", "every claim in the period is in the list"],
            "notes": [NOTE_SIGNAL, NOTE_REFS,
                      "An amount inside the band is arithmetic. Whether anyone aimed below the limit is for a person to judge."]}


# ---------------------------------------------------------------- typologies as review signals

TYPOLOGY_VERSION = "1"
RETRIEVED = "2026-12-20"
_FATF = "fatf-egmont-tbml-risk-indicators-2021"
_ECFR = "ecfr-31-cfr-1010-100-xx"
SOURCES = {
    _FATF: {"title": "Trade-Based Money Laundering: Risk Indicators", "publisher": "FATF and Egmont Group", "published": "2021-03",
            "url": "https://www.fatf-gafi.org/content/dam/fatf-gafi/reports/Trade-Based-Money-Laundering-Risk-Indicators.pdf",
            "retrieved": RETRIEVED,
            "copy": "Internet Archive snapshot 20241202161511 of the url, because the publisher's site refused automated requests; sha256 "
                    "670b80270b33354b17263d44393cd65386a96bdb1a171365f217048e7cca6afb"},
    _ECFR: {"title": "31 CFR 1010.100(xx), definition of structure (structuring)",
            "publisher": "FinCEN, US Department of the Treasury, in the Electronic Code of Federal Regulations",
            "published": "2026-01-02", "url": "https://www.ecfr.gov/on/2026-12-17/title-31/section-1010.100", "retrieved": RETRIEVED,
            "copy": "the eCFR renderer as of 2026-12-17; the section version in force is dated 2026-01-02"},
}
_IND = "page 6, Account and transaction activity risk indicators"
TYPOLOGIES = (
    {"id": "below_reporting_threshold",
     "pattern": "Deposits or other transactions that keep landing just below a reporting threshold that applies to them.",
     "cited": [{"source": _FATF, "where": _IND}, {"source": _ECFR, "where": "paragraph (xx)"}],
     "caveat": "The regulation defines structuring by its purpose: evading a reporting requirement. A pattern of amounts cannot show a "
               "purpose, so this stays a signal.",
     "checks": ["finance_checks.split_payments", "claim_signals.amount_patterns"], "not_built": None,
     "innocent_explanations": ["prices, wages or fees that happen to sit just under the threshold", "a regular income paid in fixed small amounts",
                               "cash takings banked each day in the ordinary course of business", "a threshold the person did not know about"]},
    {"id": "pay_through_account",
     "pattern": "An account where high volumes move in and out quickly and little is left at the end of the day, with no clear business reason.",
     "cited": [{"source": _FATF, "where": _IND}], "caveat": None,
     "checks": ["graph.flow_balance"], "not_built": "no check here measures how long money stays in an account; flow_balance gives inflow, outflow and net only",
     "innocent_explanations": ["a payroll, payment-processing or collection account that passes money on by design", "a client, escrow or trust account",
                               "a business that sweeps its takings to a main account each day", "a holding account used while a sale or a move completes"]},
    {"id": "circular_routing",
     "pattern": "Payments that leave one country and come back to it after passing through one or more other countries.",
     "cited": [{"source": _FATF, "where": _IND}], "caveat": None, "checks": ["graph.cycles"], "not_built": None,
     "innocent_explanations": ["cash pooling or treasury transfers inside one group of companies", "a refund, a return of goods or a cancelled order",
                               "a loan paid out and repaid", "a trade route that really does pass through other countries"]},
    {"id": "large_round_amounts",
     "pattern": "Payments in large round amounts in a trade where round amounts are unusual.",
     "cited": [{"source": _FATF, "where": _IND}], "caveat": None, "checks": [], "not_built": "a round-number test (the toolkit has none yet)",
     "innocent_explanations": ["deposits, advances, retainers and loans, which are often round", "a lump sum agreed in a contract",
                               "prices set in round figures by custom in that trade"]},
    {"id": "third_party_payment",
     "pattern": "Goods paid for by a party other than the one receiving them, with no clear economic reason, such as a company not part of the trade.",
     "cited": [{"source": _FATF, "where": _IND}], "caveat": None, "checks": ["graph.paths"], "not_built": None,
     "innocent_explanations": ["a parent company paying for a subsidiary", "trade finance through a bank, factor or payment agent",
                               "a buying agent or distributor paying for a customer"]},
    {"id": "burst_then_dormant",
     "pattern": "Activity that grows quickly and sharply, then stops after a short time.",
     "cited": [{"source": _FATF, "where": _IND}], "caveat": None, "checks": [],
     "not_built": "no check here measures a rise in volume followed by silence",
     "innocent_explanations": ["seasonal trade", "a one-off project or contract", "a new business that closed or was sold",
                               "an account replaced by a new one"]},
)
NOTE_TYPOLOGY = ("The FATF and Egmont Group page (printed page 2) says one indicator on its own may not justify concern and need not point "
                 "clearly to the activity; it can prompt further checks.")


def typology_signals() -> dict:
    """The written list of typologies as review signals, each with its cited source, innocent explanations, the toolkit checks that look at
    the same pattern, and `false_positive_rate` None because no rate has been measured. A fresh copy on every call."""
    signals = [{**copy.deepcopy(t), "false_positive_rate": None, "false_positive_note": NOT_MEASURED} for t in TYPOLOGIES]
    return {"ok": True, "version": TYPOLOGY_VERSION, "retrieved": RETRIEVED, "signals": signals, "sources": copy.deepcopy(SOURCES),
            "notes": [NOTE_SIGNAL.replace("why a claim was made", "why money moved"), NOTE_TYPOLOGY,
                      "Each pattern is a paraphrase of its source, not a quotation. The sources describe patterns; they give no false-positive rate."]}
