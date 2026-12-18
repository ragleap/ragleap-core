"""AI court mathematics: links inside one case (#1979, part of the toolkit #1973).

Plain code, standard library only: no network, no database, no files and no model. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}.

A link is an edge {"from", "to", "ref", "amount"?, "unit"?}: two opaque item ids (an account, a device, a document) and the evidence item
that records the link. An edge without an evidence ref is refused, and every result lists the refs behind each step, so a person can check
the record. Amounts are exact: whole numbers, fractions or decimals written as text; a float is refused.

This module works inside one case only and never reads across cases (#1936). It does not score items: no centrality, no communities and
no link prediction. Being on many paths or in a loop does not make an item suspicious; a bank, a shop or a school sits on many paths.
"""
import re
from collections import deque
from fractions import Fraction
from itertools import pairwise

from core.court import forensics

MAX_EDGES = 2000
MAX_RESULTS = 100
MAX_LENGTH = 12
MAX_STEPS = 200_000
MAX_UNIT = 20
_ITEM = re.compile(r"[A-Za-z0-9_.:-]{1,60}", re.ASCII)
_REF = re.compile(r"E[1-9][0-9]{0,5}", re.ASCII)
_FIELDS = {"from", "to", "ref", "amount", "unit"}
NOTE_LINK = "A link is what the cited evidence records between two items. It is not a relationship and it is not evidence of wrongdoing."
NOTE_HUB = "An item on many paths or in a loop can simply be a bank, a shop or a school. Being central does not make an item suspicious."
NOTE_LOOP = "A loop in the records shows that transfers went round; it does not show that the same money did, or why."


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _num(value: Fraction) -> dict:
    exact = str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"
    return {"exact": exact, "decimal": forensics.decimal_string(value, 12)}


def _item(value):
    return isinstance(value, str) and _ITEM.fullmatch(value) is not None


def _edges(edges):
    """The edges checked, as (list, None), or (None, failure)."""
    if not isinstance(edges, (list, tuple)) or len(edges) > MAX_EDGES:
        return None, _fail("bad_edges")
    out = []
    for i, e in enumerate(edges):
        if not isinstance(e, dict):
            return None, _fail("bad_edge", index=i)
        unknown = set(e) - _FIELDS
        if unknown:
            return None, _fail("unknown_field", index=i, field=min(unknown))
        if not _item(e.get("from")) or not _item(e.get("to")):
            return None, _fail("bad_item", index=i)
        if not isinstance(e.get("ref"), str) or _REF.fullmatch(e["ref"]) is None:
            return None, _fail("bad_ref", index=i)
        amount = None
        if "amount" in e:
            amount = forensics.parse_number(e["amount"])
            if amount is None or amount < 0:
                return None, _fail("bad_amount", index=i)
        unit = e.get("unit")
        if unit is not None and (not isinstance(unit, str) or not unit.strip() or len(unit) > MAX_UNIT or not unit.isprintable()):
            return None, _fail("bad_unit", index=i)
        out.append({"from": e["from"], "to": e["to"], "ref": e["ref"], "amount": amount, "unit": unit})
    return out, None


def _limit(value, high):
    return value if type(value) is int and 1 <= value <= high else None


def _ref_key(ref):
    return int(ref[1:])


def _neighbours(edges, directed):
    """item -> {next item: sorted refs}. Several edges between the same two items are one step with all their refs."""
    out = {}
    for e in edges:
        pairs = [(e["from"], e["to"])] if directed else [(e["from"], e["to"]), (e["to"], e["from"])]
        out.setdefault(e["from"], {})
        out.setdefault(e["to"], {})
        for a, b in pairs:
            out[a].setdefault(b, set()).add(e["ref"])
    return {a: {b: sorted(refs, key=_ref_key) for b, refs in nxt.items()} for a, nxt in out.items()}


def _steps(items, nbrs):
    return [{"from": a, "to": b, "refs": nbrs[a][b]} for a, b in pairwise(items)]


# ---------------------------------------------------------------- groups

def components(edges) -> dict:
    """Groups of items joined by any chain of links, ignoring direction. Largest group first, then by the first item."""
    checked, err = _edges(edges)
    if err:
        return err
    parent = {}

    def root(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e in checked:
        for x in (e["from"], e["to"]):
            parent.setdefault(x, x)
        a, b = root(e["from"]), root(e["to"])
        if a != b:
            parent[max(a, b)] = min(a, b)
    groups = {}
    for x in parent:
        groups.setdefault(root(x), {"items": [], "refs": set()})["items"].append(x)
    for e in checked:
        groups[root(e["from"])]["refs"].add(e["ref"])
    out = [{"items": sorted(g["items"]), "evidence": sorted(g["refs"], key=_ref_key)} for g in groups.values()]
    out.sort(key=lambda g: (-len(g["items"]), g["items"][0]))
    return {"ok": True, "groups": out, "items": len(parent), "links": len(checked), "notes": [NOTE_LINK]}


# ---------------------------------------------------------------- paths

def paths(edges, start, end, directed=True, max_length=MAX_LENGTH, limit=MAX_RESULTS) -> dict:
    """The shortest chains of links from `start` to `end`, and every chain without a repeated item up to `max_length` steps.
    Each list stops at `limit` and then says `truncated`. Each step lists the evidence refs that record it."""
    checked, err = _edges(edges)
    if err:
        return err
    if not isinstance(directed, bool):
        return _fail("bad_directed")
    n_max, n_limit = _limit(max_length, MAX_LENGTH), _limit(limit, MAX_RESULTS)
    if n_max is None:
        return _fail("bad_max_length")
    if n_limit is None:
        return _fail("bad_limit")
    nbrs = _neighbours(checked, directed)
    if not _item(start) or not _item(end) or start == end:
        return _fail("bad_item")
    if start not in nbrs or end not in nbrs:
        return _fail("unknown_item")

    dist, queue = {start: 0}, deque([start])
    while queue:
        a = queue.popleft()
        for b in sorted(nbrs[a]):
            if b not in dist:
                dist[b] = dist[a] + 1
                queue.append(b)
    shortest, short_cut, work = [], False, 0
    if end in dist:
        stack = [[start]]
        while stack:
            chain = stack.pop()
            work += 1
            if work > MAX_STEPS:
                short_cut = True
                break
            if chain[-1] == end:
                if len(shortest) >= n_limit:
                    short_cut = True
                    break
                shortest.append(chain)
                continue
            for b in sorted(nbrs[chain[-1]], reverse=True):
                if dist.get(b) == len(chain) and (b == end or dist[b] < dist[end]):
                    stack.append(chain + [b])

    found, cut, work = [], False, 0
    stack = [[start]]
    while stack and not cut:
        chain = stack.pop()
        work += 1
        if work > MAX_STEPS:
            cut = True
            break
        if chain[-1] == end:
            if len(found) >= n_limit:
                cut = True
                break
            found.append(chain)
            continue
        if len(chain) - 1 >= n_max:
            continue
        for b in sorted(nbrs[chain[-1]], reverse=True):
            if b not in chain:
                stack.append(chain + [b])
    found.sort(key=lambda c: (len(c), c))
    return {"ok": True, "start": start, "end": end, "directed": directed, "connected": end in dist,
            "shortest_length": dist.get(end), "shortest": [{"items": c, "steps": _steps(c, nbrs)} for c in shortest], "shortest_truncated": short_cut,
            "paths": [{"items": c, "steps": _steps(c, nbrs)} for c in found], "paths_truncated": cut, "max_length": n_max,
            "notes": [NOTE_LINK, NOTE_HUB]}


# ---------------------------------------------------------------- loops

def cycles(edges, max_length=MAX_LENGTH, limit=MAX_RESULTS) -> dict:
    """Directed loops: chains that come back to where they started without repeating an item. Each loop is listed once, starting from its
    smallest item. When every link in a loop has an amount in one unit, `smallest_amount` is the most the records allow to have gone all the
    way round."""
    checked, err = _edges(edges)
    if err:
        return err
    n_max, n_limit = _limit(max_length, MAX_LENGTH), _limit(limit, MAX_RESULTS)
    if n_max is None:
        return _fail("bad_max_length")
    if n_limit is None:
        return _fail("bad_limit")
    nbrs = _neighbours(checked, True)
    amounts = {}
    for e in checked:
        amounts.setdefault((e["from"], e["to"]), []).append((e["amount"], e["unit"]))
    loops, cut, work = [], False, 0
    for first in sorted(nbrs):
        stack = [[first]]
        while stack and not cut:
            chain = stack.pop()
            work += 1
            if work > MAX_STEPS:
                cut = True
                break
            for b in sorted(nbrs[chain[-1]], reverse=True):
                if b == first:
                    if len(loops) >= n_limit:
                        cut = True
                        break
                    loops.append(chain + [first])
                elif b > first and b not in chain and len(chain) < n_max:
                    stack.append(chain + [b])
        if cut:
            break
    out = []
    for loop in sorted(loops, key=lambda c: (len(c), c)):
        row = {"items": loop, "steps": _steps(loop, nbrs)}
        smallest = _smallest(loop, amounts)
        if smallest is not None:
            row["smallest_amount"] = smallest
        out.append(row)
    return {"ok": True, "loops": out, "truncated": cut, "max_length": n_max, "notes": [NOTE_LOOP, NOTE_LINK, NOTE_HUB]}


def _smallest(loop, amounts):
    """The smallest total recorded on any step of the loop, when every step has amounts in one unit; otherwise None."""
    totals, units = [], set()
    for a, b in pairwise(loop):
        recorded = amounts[(a, b)]
        if any(amount is None for amount, _ in recorded):
            return None
        units.update(unit for _, unit in recorded)
        totals.append(sum(amount for amount, _ in recorded))
    if len(units) > 1:
        return None
    return {"amount": _num(min(totals)), "unit": units.pop()}


# ---------------------------------------------------------------- money and goods in and out

def flow_balance(edges, expected=None) -> dict:
    """Exact inflow, outflow and net (in minus out) for every item, from the amounts on the links. Every link needs an amount, all in one
    unit. `expected` maps an item to a net figure someone claimed; every claim that does not match the records is listed."""
    checked, err = _edges(edges)
    if err:
        return err
    missing = [i for i, e in enumerate(checked) if e["amount"] is None]
    if missing:
        return _fail("missing_amount", index=missing[0])
    units = {e["unit"] for e in checked}
    if len(units) > 1:
        return _fail("mixed_units")
    if expected is None:
        expected = {}
    if not isinstance(expected, dict):
        return _fail("bad_expected")
    claims = {}
    for item, value in expected.items():
        amount = forensics.parse_number(value)
        if not _item(item) or amount is None:
            return _fail("bad_expected")
        claims[item] = amount
    flows = {}
    for e in checked:
        flows.setdefault(e["from"], {"in": Fraction(0), "out": Fraction(0), "refs": set()})
        flows.setdefault(e["to"], {"in": Fraction(0), "out": Fraction(0), "refs": set()})
        flows[e["from"]]["out"] += e["amount"]
        flows[e["to"]]["in"] += e["amount"]
        flows[e["from"]]["refs"].add(e["ref"])
        flows[e["to"]]["refs"].add(e["ref"])
    unknown = sorted(set(claims) - set(flows))
    if unknown:
        return _fail("unknown_item", item=unknown[0])
    rows = [{"item": x, "in": _num(f["in"]), "out": _num(f["out"]), "net": _num(f["in"] - f["out"]), "evidence": sorted(f["refs"], key=_ref_key)}
            for x, f in sorted(flows.items())]
    mismatches = [{"item": x, "claimed": _num(c), "computed": _num(flows[x]["in"] - flows[x]["out"])}
                  for x, c in sorted(claims.items()) if c != flows[x]["in"] - flows[x]["out"]]
    return {"ok": True, "unit": units.pop() if checked else None, "items": rows, "total": _num(sum(e["amount"] for e in checked)),
            "mismatches": mismatches, "matches": not mismatches,
            "assumptions": ["every transfer in the case is in the list; one that is missing changes every net figure it touches"],
            "notes": [NOTE_LINK]}
