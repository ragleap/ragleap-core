"""Custody records for copies of evidence (issue #1848, first slice): plain code, no database."""

import copy
import hashlib

from core.court import custody


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


ORIGINAL_TEXT = "Interview recording, 12 minutes."
TRANSCRIPT = "Q: Where were you? A: At home."
REDACTED = "Q: Where were you? A: [redacted]."

ORIGINAL = {"ref": "E1", "sha256": sha(ORIGINAL_TEXT), "added_by": "clerk", "added_at": "2026-12-01T09:00:00+00:00"}


def copies():
    return [
        {"id": "C1", "parent": "E1", "operation": "transcribe", "actor": "transcriber",
         "at": "2026-12-01T10:00:00+00:00", "tool": "whisper-small 2026.11", "sha256": sha(TRANSCRIPT)},
        {"id": "C2", "parent": "C1", "operation": "redact", "actor": "reviewer",
         "at": "2026-12-01T11:00:00+00:00", "sha256": sha(REDACTED)},
    ]


def codes(result):
    return [p["code"] for p in result["problems"]]


def test_an_intact_chain_with_all_content_passes_every_check():
    result = custody.verify_chain(ORIGINAL, copies(), contents={"E1": ORIGINAL_TEXT, "C1": TRANSCRIPT, "C2": REDACTED})
    assert result["ok"] is True
    assert result["intact"] is True
    assert result["problems"] == []
    assert result["checks_not_run"] == []
    assert {"structure", "parents", "time_order", "hash:E1", "hash:C1", "hash:C2"} <= set(result["checks_run"])


def test_missing_content_is_reported_as_not_checked_never_as_passed():
    result = custody.verify_chain(ORIGINAL, copies(), contents={"C1": TRANSCRIPT})
    assert result["intact"] is True
    not_run = {c["check"]: c["reason"] for c in result["checks_not_run"]}
    assert set(not_run) == {"hash:E1", "hash:C2"}
    assert "no content supplied" in not_run["hash:C2"]
    assert result["fully_checked"] is False


def test_a_changed_copy_is_found():
    result = custody.verify_chain(ORIGINAL, copies(), contents={"C2": REDACTED + " edited later"})
    assert result["intact"] is False
    assert codes(result) == ["hash_mismatch"]
    assert result["problems"][0]["item"] == "C2"


def test_a_changed_original_is_found():
    result = custody.verify_chain(ORIGINAL, copies(), contents={"E1": "something else"})
    assert codes(result) == ["hash_mismatch"]
    assert result["problems"][0]["item"] == "E1"


def test_unknown_or_later_parent_breaks_the_chain():
    bad = copies()
    bad[0]["parent"] = "C9"
    assert "unknown_parent" in codes(custody.verify_chain(ORIGINAL, bad))

    reordered = list(reversed(copies()))
    assert "parent_not_earlier" in codes(custody.verify_chain(ORIGINAL, reordered))


def test_a_copy_dated_before_its_parent_is_flagged():
    bad = copies()
    bad[1]["at"] = "2026-12-01T09:30:00+00:00"
    result = custody.verify_chain(ORIGINAL, bad)
    assert codes(result) == ["dated_before_parent"]
    assert result["problems"][0]["item"] == "C2"

    first = copies()
    first[0]["at"] = "2026-11-30T23:00:00+00:00"
    assert codes(custody.verify_chain(ORIGINAL, first)) == ["dated_before_parent"]


def test_duplicate_ids_and_bad_fields_are_refused_with_a_code():
    dup = copies()
    dup[1]["id"] = "C1"
    assert custody.verify_chain(ORIGINAL, dup) == {"ok": False, "error": "duplicate_copy_id", "id": "C1"}

    for field, value, error in (("operation", "photoshop", "bad_operation"), ("sha256", "abc", "bad_sha256"),
                                ("at", "yesterday", "bad_time"), ("at", "2026-12-01T10:00:00", "bad_time"),
                                ("actor", "", "bad_actor"), ("id", "E2", "bad_copy_id"), ("color", "red", "unknown_field")):
        bad = copies()
        bad[0][field] = value
        assert custody.verify_chain(ORIGINAL, bad)["error"] == error, field

    assert custody.verify_chain({"ref": "E1"}, copies())["error"] == "bad_original"
    assert custody.verify_chain(ORIGINAL, "nope")["error"] == "bad_copies"
    assert custody.verify_chain(ORIGINAL, copies(), contents=["x"])["error"] == "bad_contents"


def test_an_original_without_copies_is_a_valid_chain():
    result = custody.verify_chain(ORIGINAL, [], contents={"E1": ORIGINAL_TEXT})
    assert result["intact"] is True and result["fully_checked"] is True


def test_report_never_calls_evidence_real_or_fake():
    result = custody.verify_chain(ORIGINAL, copies(), contents={"C2": "tampered"})
    text = repr(result).lower()
    assert "fake" not in text and "real" not in text and "authentic" not in text


def test_lineage_walks_back_to_the_original():
    assert custody.lineage(copies(), "C2") == {"ok": True, "path": ["C2", "C1", "E1"],
                                               "operations": ["redact", "transcribe"]}
    assert custody.lineage(copies(), "C9")["error"] == "unknown_copy"


def test_inputs_are_not_changed():
    given = copies()
    before = copy.deepcopy(given)
    custody.verify_chain(ORIGINAL, given, contents={"C1": TRANSCRIPT})
    custody.lineage(given, "C2")
    assert given == before


def test_digest_matches_the_ledger_hash():
    assert custody.digest(TRANSCRIPT) == sha(TRANSCRIPT)


def test_digest_never_raises_on_odd_input():
    assert custody.digest("\ud800") is None            # a lone surrogate cannot be written as UTF-8
    for odd in (None, 5, b"x", [], {}, 2.5):
        assert custody.digest(odd) is None
    assert custody.digest("") == sha("")


def test_lineage_refuses_an_unhashable_or_odd_copy_id():
    for odd in ([], {}, None, 5, ["C1"], ("C1",)):
        out = custody.lineage(copies(), odd)
        assert out["ok"] is False and out["error"] == "unknown_copy"
    assert custody.lineage(copies(), "C2")["ok"] is True


def test_verify_chain_counts_unreadable_content_as_a_mismatch():
    out = custody.verify_chain(ORIGINAL, copies(), {"E1": "\ud800"})
    assert out["ok"] is True and out["intact"] is False
    assert {"code": "hash_mismatch", "item": "E1"} in out["problems"]


def test_mixed_type_field_names_are_refused_not_raised():
    for extra in ({1: 0, "zz": 0}, {None: 1, "zz": 0}, {(1,): 2, "zz": 0}):
        bad = copies()
        bad[0].update(extra)
        assert custody.verify_chain(ORIGINAL, bad)["error"] == "unknown_field"
        assert custody.lineage(bad, "C1")["error"] == "unknown_field"
