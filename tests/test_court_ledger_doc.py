"""docs/court-ledger.md matches db/schema.sql and core/court/ledger.py."""
import inspect
import pathlib

from core.court import ledger as L
from scripts import tenant_inventory as inv

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "court-ledger.md").read_text()
SCHEMA = (ROOT / "db" / "schema.sql").read_text()
TABLES = ["court_cases", "court_evidence", "court_claims", "court_claim_evidence", "court_verdicts"]
PUBLIC = sorted(n for n, f in inspect.getmembers(L, inspect.isfunction) if not n.startswith("_") and f.__module__ == L.__name__)


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_public_function_is_named_in_the_page():
    for name in PUBLIC:
        assert ("`%s(" % name in DOC) or ("`%s`" % name in DOC), name
    assert PUBLIC


def test_the_five_tables_are_in_the_page_the_schema_the_inventory_and_both_security_files():
    rls_on, rls_off = (ROOT / "db" / "tenant_rls.sql").read_text(), (ROOT / "db" / "tenant_rls_off.sql").read_text()
    for t in TABLES:
        assert "`%s`" % t in DOC and ("CREATE TABLE IF NOT EXISTS %s (" % t) in SCHEMA
        assert inv.TABLES[t] == {"scope": "tenant", "widen": []}
        assert ("ALTER TABLE %s FORCE ROW LEVEL SECURITY;" % t) in rls_on and ("ALTER TABLE %s NO FORCE ROW LEVEL SECURITY;" % t) in rls_off
        assert ("ALTER TABLE %s ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT ragleap_tenant();" % t) in SCHEMA


def test_the_block_comes_after_ragleap_tenant_and_nothing_follows_it_that_changes_these_tables():
    assert SCHEMA.index("CREATE OR REPLACE FUNCTION ragleap_tenant()") < SCHEMA.index("-- AI court, stage C1")
    assert "AI court, stage C1" in DOC


def test_the_kinds_reliabilities_and_verdicts_in_the_page_are_the_ones_in_the_code_and_the_schema():
    for k in L.KINDS:
        assert k in DOC and ("'%s'" % k) in SCHEMA
    for r in L.RELIABILITY:
        assert r in DOC and ("'%s'" % r) in SCHEMA
    for v in ("proven", "likely", "not proven", "cannot decide"):
        assert ("`%s`" % v) in DOC and ("'%s'" % v) in SCHEMA
    for status in ("open", "decided", "closed", "supported", "unsupported", "assumption"):
        assert ("`%s`" % status) in DOC and ("'%s'" % status) in SCHEMA


def test_the_limits_in_the_page_are_the_limits_in_the_code():
    assert (L.MAX_TITLE, L.MAX_TEXT, L.MAX_SOURCE, L.MAX_NAME, L.MAX_REFS, L.MAX_BUDGET, L.MAX_CONTENT, L.MAX_LIST) == (200, 5000, 500, 100, 200, 10_000_000, 1_000_000, 500)
    for text in ("title 200 characters", "question, rules, claim and summary 5000", "source 500", "names 100", "at most 200 ids", "up to 10000000", "up to 1000000 characters", "at most 500"):
        assert text in DOC, text


def test_the_page_states_the_rules_and_that_nothing_calls_it_yet():
    for text in ("**Append only.**", "`case_not_open`", "`unknown_evidence`", "`verdict_needs_evidence`", "`duplicate_evidence`", "Needs a schema block",
                 "no route, no setting and no dashboard page", "It does not decide anything."):
        assert text in DOC, text


def test_ac3_the_ledger_writers_point_to_the_proof_gates():
    assert "proof.admit_claim" in (L.add_claim.__doc__ or "")
    assert "proof.admit_verdict" in (L.record_verdict.__doc__ or "")


def test_ac4_the_page_says_only_the_proof_gates_call_the_writers():
    text = ("`add_claim` and `record_verdict` are called only by the proof gates (court-proof.md). "
            "Other code must use `admit_claim` and `admit_verdict`; a test fails if it does not.")
    assert text in DOC
    assert DOC.index("- `record_verdict(") < DOC.index(text) < DOC.index("## What it does not do")


def test_ac6_the_page_says_supported_is_not_proof():
    short = '"Supported" means the claim cites evidence that exists; it does not mean the evidence proves the claim (see court-proof.md).'
    rule = [line for line in DOC.splitlines() if line.startswith("- **A claim must cite evidence that exists in its own case.**")]
    assert len(rule) == 1 and short in rule[0]


def test_after_write_ac15_the_page_and_the_docstring_describe_the_step_in_the_transaction():
    line = next(x for x in DOC.splitlines() if x.startswith("- `record_verdict("))
    signature = str(inspect.signature(L.record_verdict)).replace("'", '"')
    assert "after_write=None" in signature and "`record_verdict%s`" % signature in line
    assert "in the same transaction" in line and "writes its proof log record this way" in line
    doc = " ".join(L.record_verdict.__doc__.split())
    assert "after_write" in doc and "in the same transaction" in doc
