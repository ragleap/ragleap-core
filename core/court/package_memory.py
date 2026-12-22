"""Memory and skills for one work package (#2084 part 1, part of #2079).

Plain code, standard library only: no database, network or model. Entries are passed in as DATA (no text: the caller
fetches the text of the chosen ids). Nothing here reads or changes core/memory_admin.py. The rules in code:
  - only entries a person approved AT THE CURRENT VERSION are used (an edit makes the approval stale);
  - text from a document, a model or an import can only become a PENDING entry;
  - an entry marked as holding personal data is never used from shared memory;
  - only entries of the same tenant, matching the package's tags, and fitting the token budget are chosen;
  - the report lists exactly which versions were used; working notes are thrown away when the package closes.
Who the "approver" is, is the caller's job: this code only checks that a name is there.
"""
import re
import threading

LAYERS = ("organisation", "skill")
STATES = ("active", "pending", "disabled")
SOURCES = ("human", "import", "document", "model")
MAX_ENTRIES = 1000
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}", re.ASCII)
_KEYS = {"id", "tenant", "layer", "version", "tokens", "tags", "state", "source", "approved_by", "approved_version", "personal"}


def _name(v):
    return isinstance(v, str) and _NAME.fullmatch(v) is not None


def _int(v, low, high):
    return type(v) is int and low <= v <= high


def _tags(v):
    return isinstance(v, list) and 0 < len(v) <= 20 and all(map(_name, v)) and len(set(v)) == len(v)


def valid_entry(e):
    return (isinstance(e, dict) and set(e) == _KEYS and _name(e["id"]) and _name(e["tenant"]) and e["layer"] in LAYERS
            and _int(e["version"], 1, 10**6) and _int(e["tokens"], 1, 100_000) and _tags(e["tags"])
            and e["state"] in STATES and e["source"] in SOURCES and type(e["personal"]) is bool
            and (e["approved_by"] is None or _name(e["approved_by"]))
            and (e["approved_version"] is None or _int(e["approved_version"], 1, 10**6)))


def usable(entry):
    """The reason an entry may not be used, or None if it may."""
    if entry["state"] == "disabled":
        return "disabled"
    if entry["state"] == "pending":
        return "pending"
    if entry["personal"]:
        return "personal"
    if entry["approved_by"] is None or entry["approved_version"] != entry["version"]:
        return "not_approved"
    return None


def select(entries, tenant, need_tags, budget_tokens, enabled=True, layers=LAYERS):
    """Pick the entries this package needs. Order: most matching tags, then the smallest, then id."""
    if not (_name(tenant) and _tags(list(need_tags) if isinstance(need_tags, (list, tuple)) else None)
            and _int(budget_tokens, 0, 10**7) and type(enabled) is bool
            and isinstance(entries, list) and len(entries) <= MAX_ENTRIES and isinstance(layers, tuple)
            and layers and all(l in LAYERS for l in layers)):
        return {"ok": False, "error": "bad_request"}
    for index, e in enumerate(entries):
        if not valid_entry(e):
            return {"ok": False, "error": "bad_entry", "index": index}
    if len({(e["tenant"], e["id"]) for e in entries}) != len(entries):
        return {"ok": False, "error": "duplicate_id"}
    if not enabled:
        return {"ok": True, "memory": "off", "chosen": [], "used_tokens": 0, "skipped": {}}
    need, skipped, ranked = set(need_tags), {}, []

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1
    for e in entries:
        if e["tenant"] != tenant:
            skip("other_tenant")
        elif e["layer"] not in layers:
            skip("other_layer")
        elif usable(e):
            skip(usable(e))
        elif not need & set(e["tags"]):
            skip("no_match")
        else:
            ranked.append((-len(need & set(e["tags"])), e["tokens"], e["id"], e))
    chosen, used = [], 0
    for _, tokens, _, e in sorted(ranked, key=lambda r: r[:3]):
        if used + tokens > budget_tokens:
            skip("over_budget")
            continue
        chosen.append(e["id"])
        used += tokens
    return {"ok": True, "memory": "on", "chosen": chosen, "used_tokens": used, "skipped": skipped}


def report(entries, tenant, chosen):
    """The lines for the case report: which version of which entry was used."""
    by_id = {e["id"]: e for e in entries if valid_entry(e) and e["tenant"] == tenant}
    if not (isinstance(chosen, list) and all(c in by_id for c in chosen)):
        return {"ok": False, "error": "unknown_entry"}
    return {"ok": True, "used": sorted(({"id": c, "layer": by_id[c]["layer"], "version": by_id[c]["version"]}
                                        for c in set(chosen)), key=lambda r: (r["layer"], r["id"]))}


def admit(proposal):
    """A proposal from any source becomes a PENDING entry, version 1, with no approval, whatever it claims."""
    keys = {"id", "tenant", "layer", "tokens", "tags", "source", "personal"}
    if not (isinstance(proposal, dict) and set(proposal) == keys):
        return {"ok": False, "error": "bad_proposal"}
    entry = {**proposal, "version": 1, "state": "pending", "approved_by": None, "approved_version": None}
    if not valid_entry(entry):
        return {"ok": False, "error": "bad_proposal"}
    if entry["personal"]:
        return {"ok": False, "error": "personal_data"}
    return {"ok": True, "entry": entry}


def approve(entry, approver):
    """A person approves the CURRENT version. Returns a new entry."""
    if not (valid_entry(entry) and _name(approver)) or entry["state"] == "disabled":
        return {"ok": False, "error": "bad_request"}
    return {"ok": True, "entry": {**entry, "state": "active", "approved_by": approver, "approved_version": entry["version"]}}


def edit(entry, tokens=None, tags=None):
    """An edit makes a new version; the old approval no longer covers it."""
    changed = {**entry, "version": entry["version"] + 1 if valid_entry(entry) else 0}
    if tokens is not None:
        changed["tokens"] = tokens
    if tags is not None:
        changed["tags"] = tags
    if not valid_entry(changed):
        return {"ok": False, "error": "bad_request"}
    return {"ok": True, "entry": changed}


class WorkingNotes:
    """Short notes inside one package. Free text, kept in memory only, gone when the package closes."""

    def __init__(self, max_notes=50, max_chars=2000):
        self._max_notes, self._max_chars = max_notes, max_chars
        self._lock, self._notes = threading.Lock(), {}

    def add(self, tenant, case, package, text):
        if not (all(map(_name, (tenant, case, package))) and isinstance(text, str) and 0 < len(text) <= self._max_chars):
            return {"ok": False, "error": "bad_request"}
        with self._lock:
            notes = self._notes.setdefault((tenant, case, package), [])
            if len(notes) >= self._max_notes:
                return {"ok": False, "error": "full"}
            notes.append(text)
            return {"ok": True, "count": len(notes)}

    def get(self, tenant, case, package):
        with self._lock:
            return list(self._notes.get((tenant, case, package), []))

    def close(self, tenant, case, package):
        with self._lock:
            return {"ok": True, "dropped": len(self._notes.pop((tenant, case, package), []))}
