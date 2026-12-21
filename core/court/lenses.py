"""AI court persona lenses (#2190, part of the nth agentic system #2079 and the strategy ladder #2157): look at a hard problem the way a
published method did, never as the person.

A lens is registry DATA, never code: the published works it is built from (each with a citation and a date), a date cut-off (the lens knows
nothing after it), the method habits written in those works and style notes taken from the text. No person is named in this source. Every
output carries the label "a perspective based on published works, not the person" and the list of sources, a lens refuses a question that
needs knowledge after its cut-off, and a lens output may not present text as a quotation of a person. What a lens produces is a hypothesis,
never a claim: calculations are checked in code, evidence is cited, the step is logged and the proof gates decide.

Plain code, standard library only, no model, no network, no database, no clock and no randomness. Nothing here writes: an answer carries
"entries" (one `note` record) and the caller appends them to the log, as with strategies.py. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Outside values are checked by exact type, and caller keys of mixed types are never sorted.
"""
import re
from datetime import date

VERSION = 1
LABEL = "a perspective based on published works, not the person"
MAX_LENSES = 100
MAX_SOURCES = 20
MAX_HABITS = 20
MAX_STYLE = 20
MAX_NAME = 80
MAX_TEXT = 400
MAX_CITATION = 300
FIELDS = ("id", "name", "text", "sources", "cutoff", "habits", "style")
REQUIRED = ("id", "name", "sources", "cutoff", "habits")
SOURCE_FIELDS = ("citation", "date")
_ID = re.compile(r"[a-z][a-z0-9_-]{0,39}", re.ASCII)
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", re.ASCII)


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _text(value, high):
    return type(value) is str and bool(value.strip()) and len(value) <= high and value.isprintable()


def _day(value):
    """A date written as YYYY-MM-DD, or None. Only this one form is read."""
    if type(value) is not str or not _DATE.fullmatch(value):
        return None
    try:
        return date(int(value[:4]), int(value[5:7]), int(value[8:]))
    except ValueError:
        return None


def _long(value, high):
    return type(value) in (list, tuple) and len(value) > high


def _texts(value, empty):
    """A list of distinct printable texts of at most MAX_TEXT characters, in the caller's order, or None."""
    if type(value) not in (list, tuple) or (not value and not empty):
        return None
    if not all(_text(v, MAX_TEXT) for v in value) or len(set(value)) != len(value):
        return None
    return list(value)


def _sources(value, cutoff):
    """The published works of a lens, in the caller's order: (list, None) or (None, refusal). A work dated after the cut-off is refused."""
    if type(value) not in (list, tuple) or not value:
        return None, _fail("bad_sources")
    if len(value) > MAX_SOURCES:
        return None, _fail("too_big", what="sources", limit=MAX_SOURCES)
    out, seen = [], set()
    for index, item in enumerate(value):
        if type(item) is not dict or len(item) != len(SOURCE_FIELDS) or not all(type(k) is str and k in SOURCE_FIELDS for k in item):
            return None, _fail("bad_source", index=index)
        when = _day(item["date"])
        if not _text(item["citation"], MAX_CITATION) or when is None:
            return None, _fail("bad_source", index=index)
        if item["citation"] in seen:
            return None, _fail("duplicate_source", index=index)
        if when > cutoff:
            return None, _fail("source_after_cutoff", index=index)
        seen.add(item["citation"])
        out.append({"citation": item["citation"], "date": item["date"]})
    return out, None


def validate_lens(record):
    """Check one lens record and return it in a normal form: {"ok": True, "lens": {...}}. Any field that is not in FIELDS is refused."""
    if type(record) is not dict:
        return _fail("bad_lens")
    for key in record:
        if type(key) is not str or key not in FIELDS:
            return _fail("unknown_field", field=key[:40] if type(key) is str else "?")
    for key in REQUIRED:
        if key not in record:
            return _fail("missing_field", field=key)
    lid = record["id"]
    if type(lid) is not str or not _ID.fullmatch(lid):
        return _fail("bad_id")
    if not _text(record["name"], MAX_NAME):
        return _fail("bad_name", lens=lid)
    if "text" in record and not _text(record["text"], MAX_TEXT):
        return _fail("bad_text", lens=lid)
    cutoff = _day(record["cutoff"])
    if cutoff is None:
        return _fail("bad_cutoff", lens=lid)
    sources, err = _sources(record["sources"], cutoff)
    if err:
        return dict(err, lens=lid)
    if _long(record["habits"], MAX_HABITS):
        return _fail("too_big", what="habits", limit=MAX_HABITS, lens=lid)
    habits = _texts(record["habits"], empty=False)
    if habits is None:
        return _fail("bad_habits", lens=lid)
    if _long(record.get("style"), MAX_STYLE):
        return _fail("too_big", what="style", limit=MAX_STYLE, lens=lid)
    style = _texts(record.get("style", []), empty=True)
    if style is None:
        return _fail("bad_style", lens=lid)
    out = {"id": lid, "name": record["name"], "sources": sources, "cutoff": record["cutoff"], "habits": habits, "style": style}
    if "text" in record:
        out["text"] = record["text"]
    return {"ok": True, "lens": out}


def validate_registry(registry):
    """Check a registry of lenses: {"version": 1, "lenses": [record, ...]}. Returns the lenses in a normal form, sorted by id."""
    if type(registry) is not dict or not all(type(k) is str and k in ("version", "lenses") for k in registry):
        return _fail("bad_registry")
    if type(registry.get("version")) is not int or registry["version"] != VERSION:
        return _fail("bad_registry", where="version")
    raw = registry.get("lenses")
    if type(raw) not in (list, tuple) or not raw:
        return _fail("bad_registry", where="lenses")
    if len(raw) > MAX_LENSES:
        return _fail("too_big", what="lenses", limit=MAX_LENSES)
    found = {}
    for index, record in enumerate(raw):
        made = validate_lens(record)
        if not made["ok"]:
            return _fail("bad_registry", where=f"lenses.{index}", reason=made)
        if made["lens"]["id"] in found:
            return _fail("duplicate_lens", lens=made["lens"]["id"])
        found[made["lens"]["id"]] = made["lens"]
    return {"ok": True, "registry": {"version": VERSION, "lenses": [found[k] for k in sorted(found)]}}


# ---------------------------------------------------------------- the quotation rule

MAX_DRAFT = 20_000
MAX_QUOTE = 1000                # characters between one pair of quotation marks that the check reads
MAX_SHOWN = 20
MAX_CUT = 300
QUOTE_REFUSAL = ("A lens output may not present text as a quotation of a person. Say it as a perspective based on published works, "
                 "without quotation marks and a name or a verb of saying.")
_N = "{1," + str(MAX_QUOTE) + "}"
_QUOTE = ('(?:"[^"\\n]' + _N + '"|\u201c[^\u201c\u201d\\n]' + _N + '\u201d|\u00ab[^\u00ab\u00bb\\n]' + _N + '\u00bb'
          '|\u201e[^\u201c\u201d\u201e\\n]' + _N + '[\u201c\u201d]|(?<![A-Za-z])\'[^\'\\n]' + _N + "'(?![A-Za-z]))")
_SAY = (r"(?i:said|says|wrote|writes|stated|states|remarked|remarks|declared|declares|observed|observes|noted|notes|told|tells|replied|"
        r"replies|argued|argues|asked|asks|added|adds|explained|explains|insisted|insists|claimed|claims|recalled|recalls|put it|puts it)")
_WHO = r"(?:[A-Z][\w.'-]{0,40}(?:[ \t]{1,3}[A-Z][\w.'-]{0,40}){0,3}|(?i:he|she|they|I|we|the[ \t]{1,3}[a-z]{1,30}))"
_QUOTED = (
    re.compile(_QUOTE + r"[ \t]{0,3},?[ \t]{0,3}(?:" + _WHO + r"[ \t]{1,3}(?:once[ \t]{1,3})?)?" + _SAY + r"\b"),     # "...", said X / "..." X wrote
    re.compile(r"\b" + _SAY + r"(?:[ \t]{1,3}to[ \t]{1,3}[\w.'-]{1,40})?[ \t]{0,3}[:,]?[ \t]{0,3}" + _QUOTE),     # X wrote: "..." / as X put it, "..."
    re.compile(r"\b(?i:according[ \t]{1,3}to|in[ \t]{1,3}the[ \t]{1,3}words[ \t]{1,3}of)[ \t]{1,3}[^,:\n\"]{1,80}[,:]?[ \t]{0,3}" + _QUOTE),
    re.compile(_QUOTE + r"\s{0,3}(?:-{1,2}|\u2013|\u2014|\u2015)[ \t]{0,3}[A-Z]"),                                # "..." - X
)


def check_quotation(draft):
    """Refuse a draft lens output that presents text as a direct quotation attributed to someone: words in quotation marks with a verb of
    saying or a name next to them ("..." said X, X wrote: "...", according to X, "...", "..." - X). Code cannot tell a real person from an
    invented one, so every attributed quotation is refused. Run it on the draft itself, before the label and the sources are attached."""
    if type(draft) is not str:
        return _fail("bad_draft")
    if len(draft) > MAX_DRAFT:
        return _fail("too_big", what="draft", limit=MAX_DRAFT)
    found = sorted((m.start(), m.group(0)[:MAX_CUT]) for pattern in _QUOTED for m in pattern.finditer(draft))
    if found:
        return _fail("presented_as_quotation", found=[text for _, text in found][:MAX_SHOWN], says=QUOTE_REFUSAL)
    return {"ok": True}
