"""Opt-in replay of #2681's independently supplied recorded replies.

This is historical reply playback, not a fresh model run or a claim about
current prompt quality. No transcript is checked in, fetched, or printed.
Set RAGLEAP_2681_REPLIES to the original JSONL locally and DATABASE_URL to a
dedicated test database, then run:
    python -m pytest -q tests/test_court_recorded_replay_2681.py

The digest and offsets pin the exact recording discussed in #2681. The
current decoder rejects the historical invalid critic label rather than
silently treating it as an empty set of objections.
"""
import hashlib
import json
import os
from pathlib import Path
import uuid

import pytest

from core import document_store
from core.court import crossexam, ledger, prooflog, role_provenance, roles, run

FIXTURES = Path(__file__).resolve().parents[1] / "benchmarks/court_cases_self_thinking.json"
RECORDING_SHA256 = "420ef304c4f0e154df80b7f569ffa907c08a99e26d27018d65858bdf94856483"

# Offsets into the 44-reply historical recording, not model output fixtures.
CASES = [
    ("nth-stock-reconciliation-a", 30, 32, "cannot decide", None, "return-count record"),
    ("nth-stock-reconciliation-b", 32, 36, "critic_failed", None, None),
    ("nth-meter-review-a", 36, 38, "cannot decide", None, "end-reading record"),
    ("nth-meter-review-b", 38, 44, "cannot decide", None, "conclusion_rests_on_assumption"),
]


@pytest.fixture(scope="module")
def recorded_replies():
    path = os.environ.get("RAGLEAP_2681_REPLIES")
    if not path:
        pytest.skip("optional historical reply file not supplied")
    url = os.environ.get("DATABASE_URL", "")
    assert url.split("?", 1)[0].rsplit("/", 1)[-1].endswith("_test"), "dedicated test database required"
    try:
        with Path(path).open("rb") as source:
            raw = source.read(128 * 1024 + 1)
    except OSError:
        pytest.fail("cannot open the supplied historical reply file", pytrace=False)
    assert len(raw) <= 128 * 1024, "unexpected recording size"
    assert hashlib.sha256(raw).hexdigest() == RECORDING_SHA256, "unexpected recording digest"
    try:
        records = [json.loads(line) for line in raw.decode("utf-8-sig").splitlines() if line.strip()]
    except (UnicodeError, ValueError):
        pytest.fail("invalid historical recording format", pytrace=False)
    assert len(records) == 44, "unexpected recording length"
    return records


@pytest.fixture
def case_ids():
    ids = []
    yield ids
    conn = document_store._connect()
    try:
        for cid in ids:
            conn.cursor().execute("DELETE FROM court_cases WHERE id = %s", (cid,))
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize("name,start,stop,expected,value,reason", CASES)
def test_recorded_replay(recorded_replies, case_ids, name, start, stop, expected, value, reason):
    fixtures = {case["id"]: case for case in json.loads(FIXTURES.read_text())["cases"]}
    c = fixtures[name]
    assert c["metadata"]["fixture_origin"] == "synthetic"
    created = ledger.create_case("pytest-recorded-2681-" + uuid.uuid4().hex, c["question"],
                                 rules_of_proof=c["rules_of_proof"], token_budget=c["token_budget"])
    assert created["ok"]
    cid = created["case"]["id"]
    case_ids.append(cid)
    for e in c["evidence"]:
        got = ledger.add_evidence(cid, e["content"], kind=e["kind"], reliability=e["reliability"])
        assert got.get("ref") == e["ref"]

    # Only recorded replies reach the real decoder. No network or fresh retry.
    queued = {}
    for row in recorded_replies[start:stop]:
        queued.setdefault(row["role"], []).append(row)

    def take(role):
        assert queued.get(role), "unexpected replay request for " + role
        row = queued[role].pop(0)
        shaped = roles._shaped(role, roles._last_object(row["reply"]))
        if role != "criticise":
            assert shaped is not None, "recorded reply could not be decoded"
        return row, shaped

    def answer(*_):
        row, shaped = take("answer")
        return role_provenance.authored(shaped, row["model"]) if "text" in shaped else shaped

    def criticise(*_):
        _, shaped = take("criticise")
        return shaped

    def defend(*_):
        row, shaped = take("defend")
        return role_provenance.authored(shaped, row["model"])

    def relevance(*_):
        return take("relevance")[1]["answers"]

    out = run.run_case(cid, c["question"], lambda *_: [], answer, rounds=3,
                       criticise=criticise, defend=defend, relevance=relevance,
                       final=True, engine_check=True, tokens=c["token_budget"])
    assert all(not remaining for remaining in queued.values()), "recorded replies were not consumed"
    assert prooflog.verify(cid)["ok"]
    records = prooflog.read(cid, limit=1000)["records"]
    if expected == "critic_failed":
        # In the original run, Stock B closed at 41 with the invalid 'why or how'
        # label discarded. Current #2694 rejects that reply: no reliable verdict.
        assert out.get("ok") is False
        assert out.get("error") == "critic_failed"
        assert crossexam.state(records)["questions"] == []
        assert out.get("state") != "closed"
        return

    assert out.get("ok") is True
    assert out["state"] == expected
    assert out.get("value") == value
    assert any(reason in why for item in out["open"] for why in item["why"])
    if name == "nth-meter-review-b":
        assert [r["payload"]["type"] for r in records
                if r["payload"].get("crossexam") == "admission"] == ["assumption", "assumption"]
