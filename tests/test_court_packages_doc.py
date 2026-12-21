"""docs/court-packages.md says what core/court/packages.py does: its functions, records, codes, limits and what it does not do."""
import inspect
import pathlib
import re

from core.court import ledger, orchestrator, prooflog, rods, specialist_cards

DOCS = pathlib.Path(__file__).resolve().parent.parent / "docs"
KEYS = ("id", "question", "field", "inputs", "budget", "max_depth", "deadline", "must_cite", "allowed_tools")


def _module():
    from core.court import packages                 # imported here so that each test reports its own failure
    return packages


def _page():
    return (DOCS / "court-packages.md").read_text(encoding="utf-8")


def _flat():
    return " ".join(_page().split())


def _section(name):
    found = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(name), _page(), re.S | re.M)
    assert found, "no section " + name
    return found.group(1)


def _words(text):
    return set(re.findall(r"`([a-z_]+)`", text))


def _row(label, value):
    """The page has a table row with this text in its first cell and this number, alone, in another one."""
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in _page().splitlines() if line.strip().startswith("|")]
    return any(label in cells[0] and str(value) in [re.split(r"[ ,]", c)[0] for c in cells[1:]] for cells in rows)


# ================================================================ the whole page (the lists grow with the module)

FUNCTIONS = ["define", "share", "state"]
REFUSALS = ("package_exists", "duplicate_id", "unknown_field", "unknown_tool", "unknown_evidence", "depth_over_limit", "deadline_passed", "too_big",
            "too_many_packages", "too_many_merged", "too_many_children", "over_budget")
ERRORS = {"bad_records", "too_many_records", "bad_chain", "chain_not_verified", "log_not_whole", "bad_budget", "bad_now", "bad_evidence", "bad_packages",
          "bad_package", "bad_owners", "bad_catalogue", "bad_weights", "bad_count", "bad_limits", "bad_limit", "unknown_limit"}


def test_the_page_has_no_jekyll_tags_and_says_that_nothing_calls_the_module_yet():
    page = _page()
    assert "{{" not in page and "{%" not in page
    assert "library only, nothing calls it yet" in page and "#1924" in page and "`core/court/packages.py`" in page


def test_every_function_has_its_own_heading_and_no_heading_names_a_function_that_does_not_exist():
    P = _module()
    public = sorted(n for n, f in inspect.getmembers(P, inspect.isfunction) if not n.startswith("_") and f.__module__ == P.__name__)
    assert public == sorted(FUNCTIONS)
    headings = [h[3:].strip() for h in _page().splitlines() if h.startswith("## ")]
    assert sorted(h for h in headings if re.fullmatch(r"[a-z][a-z0-9_]*", h)) == sorted(FUNCTIONS)
    for name in FUNCTIONS:                                                       # each with its arguments, in order
        shown = re.search(r"`%s\((.*?)\)`" % name, _flat())
        assert shown and re.findall(r"[a-z_]+(?=[,=)]|$)", re.sub(r"=[^,]*", "", shown.group(1))) == list(inspect.signature(getattr(P, name)).parameters), name


def test_the_refusal_codes_in_the_page_are_the_ones_in_the_code_and_the_other_way_round():
    assert _module().REFUSALS == REFUSALS
    listed = re.findall(r"^- `([a-z_]+)`", _section("Refusal codes"), re.M)
    assert tuple(listed) == REFUSALS


def test_the_error_codes_in_the_page_are_the_ones_in_the_code_and_the_other_way_round():
    source = inspect.getsource(_module())
    in_code = set(re.findall(r'_fail\("([a-z_]+)"', source))
    assert in_code <= ERRORS, sorted(in_code - ERRORS)
    listed = re.findall(r"^- `([a-z_]+)`", _section("Error codes"), re.M)
    assert set(listed) == ERRORS and len(listed) == len(ERRORS)


def test_the_page_uses_no_contractions():
    assert not re.findall(r"\b(?:\w+n['\u2019]t|\w+['\u2019](?:ll|re|ve|d|m)|it['\u2019]s|that['\u2019]s)\b", _page(), re.I)


# ================================================================ packages: the definition, the budget sum and merged duplicates

def test_the_nine_keys_are_in_a_table():
    assert _module().KEYS == KEYS
    rows = re.findall(r"^\| `([a-z_]+)` \|", _section("The package"), re.M)
    assert tuple(rows) == KEYS


def test_the_page_names_who_reads_the_clock_and_the_database():
    flat = _flat()
    for text in ("`prooflog.read`", "`after=0`", "`prooflog.verify", "`ledger.list_evidence", "`token_budget`"):
        assert text in flat, text


def test_the_records_of_a_definition_are_on_the_page():
    words = _words(_section("Records"))
    assert {"note", "defined", "merged", "packages", "package", "owner", "key", "into", "differs", "refusal", "gate", "subject", "codes"} <= words
    assert set(KEYS[1:]) <= words


def test_the_numbers_of_the_limits_table_are_the_numbers_in_the_code():
    for label, number in (("records in one call", rods.MAX_RECORDS), ("packages in a case", orchestrator.MAX_PACKAGES), ("merged ids in a case", orchestrator.MAX_PACKAGES),
                          ("packages of one owner", orchestrator.MAX_CHILDREN), ("question", rods.MAX_TEXT), ("inputs of a package", rods.MAX_INPUTS),
                          ("tools of a package", specialist_cards._MAX_REFERENCES), ("payload text of an entry", prooflog.MAX_PAYLOAD),
                          ("case budget", ledger.MAX_BUDGET), ("deadline text", 40), ("evidence rows", 5000)):
        assert _row(label, number), (label, number)
    assert (rods.MAX_RECORDS, orchestrator.MAX_PACKAGES, orchestrator.MAX_CHILDREN, rods.MAX_TEXT, rods.MAX_INPUTS, specialist_cards._MAX_REFERENCES,
            prooflog.MAX_PAYLOAD, ledger.MAX_BUDGET) == (5000, 64, 8, 2000, 50, 24, 20_000, 10_000_000)


def _all_on_the_page(sentences):
    flat = _flat()
    for sentence in sentences:
        assert sentence in flat, sentence


def test_the_page_states_the_limits_of_a_definition():
    _all_on_the_page((
        "Nothing calls this module yet, and nothing here starts or stops an agent.",
        "The caller writes the entries. An entry that was not written did not happen.",
        "Then write every entry of the answer with `prooflog.append`, in order, before anyone reads the log for the next call.",
        "Two callers must not decide from the same reading of the log.",
        "Two definitions can then both be accepted although the case has room for only one, and the record written second does not count.",
        "Use one controller for a case, or keep the row of the case in `court_cases` locked (`SELECT ... FOR UPDATE`) in a transaction of the caller, "
        "from the reading to `prooflog.append(..., cur=cur)`.",
        "`prooflog.read` and `prooflog.verify` use their own connection, so they see the new records only after the commit. Commit before the next reading.",
        "The id `define` is reserved",
        "One package whose budget alone is above `case_tokens` is refused with `over_budget`.",
        "`owners` names exactly the packages of the call.",
        "Inputs are stored in the order of their numbers, tools in alphabetical order.",
        "The module does not split a question. The clerk's packages come from the caller, and `define` only checks them.",
        "A record of the right form counts. Anyone who can add a log record can add one.",
        "The chain is the caller's word. The module checks that the records are the whole log, not that no record was changed.",
        "The case budget is the number the caller passes. Pass the same number each time.",
        "Role shares are not checked here.",
        "`allowed_tools` is recorded and checked against the catalogue. Nothing here checks what an agent calls.",
        "An owner is a name supplied by the caller. The module cannot prove who an agent is.",
        "Upper and lower case do not count when two questions are compared, as in the rods: `CO` and `Co` are the same question here.",
        "Two questions with other words that mean the same are not merged.",
        "A log with more than 5000 records cannot be used.",
        "`state` checks the form of recorded packages again, not the catalogues or the ledger.",
        "A package never changes. More evidence means a new package."))
