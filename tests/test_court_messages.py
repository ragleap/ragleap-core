"""AI court #1880: compact typed messages between agents. Plain code, no database: every test tries to get a bad message through."""
import json

import pytest

from core.court import messages as M
from core.court import tokens as T

H1 = "a" * 64
H2 = "b" * 64


def claim(**kw):
    args = dict(sender="adv1", receiver="critic1", kind="claim", text="Revenue in 2020 was 4,200.", claim="C1",
                evidence=["E1"], hashes=[H1])
    args.update(kw)
    return M.make(**args)


# ---------------------------------------------------------------- a message that should pass

def test_a_claim_message_carries_ids_and_hashes_and_its_own_token_count():
    got = claim()
    assert got["ok"], got
    m = got["message"]
    assert (m["sender"], m["receiver"], m["kind"], m["claim"]) == ("adv1", "critic1", "claim", "C1")
    assert m["evidence"] == ["E1"] and m["hashes"] == [H1]
    assert m["tokens"] == M.count(m) and m["tokens"] == T.estimate_tokens(json.dumps({k: v for k, v in m.items() if k != "tokens"}, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
    assert m["tokens"] <= M.MAX_MESSAGE_TOKENS


def test_the_same_message_is_always_the_same_bytes_and_the_same_hash():
    a, b = claim()["message"], claim()["message"]
    assert a == b and M.digest(a) == M.digest(b)
    assert len(M.digest(a)) == 64 and set(M.digest(a)) <= set(M.HEX)
    assert M.digest(claim(text="Revenue was 4,201.")["message"]) != M.digest(a)


def test_an_evidence_request_asks_in_text_and_cites_nothing():
    got = M.make("critic1", "investigator1", "evidence_request", text="Is there a bank statement for March?", claim="C1")
    assert got["ok"] and "evidence" not in got["message"] and got["message"]["claim"] == "C1"


def test_a_check_result_names_the_checker_and_what_it_found():
    got = M.make("checker1", "judge1", "check_result", checker="numbers", result="pass", evidence=["E1"], hashes=[H1])
    assert got["ok"], got


def test_a_vote_carries_one_of_the_four_verdicts():
    for verdict in T.VERDICTS:
        assert M.make("judge1", "chief", "vote", verdict=verdict)["ok"]
    assert M.make("judge1", "chief", "vote", verdict="guilty")["error"] == "bad_verdict"


def test_an_objection_names_the_claim_it_objects_to():
    assert M.make("critic1", "adv1", "objection", claim="C1", text="E1 does not say 2020.")["ok"]
    assert M.make("critic1", "adv1", "objection", text="no")["error"] == "missing_claim"


# ---------------------------------------------------------------- what is refused

def test_an_unknown_kind_is_refused():
    assert M.make("adv1", "judge1", "thought", text="hidden")["error"] == "unknown_kind"


def test_a_field_that_is_not_in_the_format_is_refused_so_no_document_rides_along():
    m = claim()["message"]
    m["document"] = "x" * 10000
    assert M.check(m)["error"] == "unknown_field"
    assert M.check(m)["fields"] == ["document"]
    assert M.digest(m) == "" and M.render(m) == "" and M.to_record(m)["ok"] is False


def test_a_claim_without_evidence_or_without_a_claim_id_is_refused():
    assert claim(evidence=[], hashes=[])["error"] == "missing_evidence"
    assert claim(claim="")["error"] == "missing_claim"
    assert claim(text="   ")["error"] == "missing_text"


def test_every_evidence_id_needs_its_hash_and_a_hash_is_64_hex():
    assert claim(hashes=[])["error"] == "hash_count"
    assert claim(hashes=[H1, H2])["error"] == "hash_count"
    assert claim(hashes=["a" * 63])["error"] == "bad_hash"
    assert claim(hashes=["A" * 64])["error"] == "bad_hash"
    assert claim(hashes=[None])["error"] == "bad_hash"


def test_ids_must_look_like_ids():
    assert claim(claim="claim one")["error"] == "bad_claim"
    assert claim(claim="C0")["error"] == "bad_claim"
    assert claim(evidence=["E1", "E1"], hashes=[H1, H2])["error"] == "duplicate_evidence"
    assert claim(evidence=["the file"], hashes=[H1])["error"] == "bad_evidence"
    assert claim(evidence=["E1", 7], hashes=[H1, H2])["error"] == "bad_evidence"


def test_an_evidence_request_cannot_carry_evidence_it_has_not_got():
    assert M.make("critic1", "investigator1", "evidence_request", text="March?", evidence=["E1"], hashes=[H1])["error"] == "refs_not_allowed"


def test_a_message_to_yourself_is_refused():
    assert M.make("adv1", "adv1", "claim", text="t", claim="C1", evidence=["E1"], hashes=[H1])["error"] == "self_message"
    assert M.make("", "judge1", "vote", verdict="proven")["error"] == "bad_sender"
    assert M.make("adv1", "a" * 41, "vote", verdict="proven")["error"] == "bad_receiver"


def test_long_prose_is_refused_because_ids_travel_not_documents():
    got = claim(text="x" * (M.MAX_TEXT + 1))
    assert got["error"] == "text_too_long" and got["limit"] == M.MAX_TEXT and got["length"] == M.MAX_TEXT + 1
    assert M.make("adv1", "judge1", "vote", verdict="proven", text="x" * M.MAX_TEXT)["ok"]


def test_a_message_over_the_token_cap_is_refused_even_with_every_field_in_order():
    many = ["E%d" % i for i in range(1, M.MAX_EVIDENCE + 1)]
    got = M.make("adv1", "critic1", "claim", claim="C1", evidence=many, hashes=[H1] * len(many), text="y" * M.MAX_TEXT)
    assert got["error"] == "message_too_long" and got["tokens"] > M.MAX_MESSAGE_TOKENS
    assert M.make("adv1", "critic1", "claim", claim="C1", evidence=many[:1], hashes=[H1], text="y")["ok"]


def test_a_token_count_the_sender_wrote_is_not_taken_on_trust():
    m = claim()["message"]
    m["tokens"] = 1
    got = M.check(m)
    assert got["error"] == "tokens_mismatch" and got["computed"] == M.count(m)


def test_a_check_result_is_about_something_and_says_what_it_found():
    assert M.make("checker1", "judge1", "check_result", checker="numbers", result="pass")["error"] == "missing_ref"
    assert M.make("checker1", "judge1", "check_result", result="pass", evidence=["E1"], hashes=[H1])["error"] == "missing_checker"
    assert M.make("checker1", "judge1", "check_result", checker="numbers", evidence=["E1"], hashes=[H1])["error"] == "missing_result"
    assert M.make("checker1", "judge1", "check_result", checker="numbers", result="maybe", evidence=["E1"], hashes=[H1])["error"] == "bad_result"


# ---------------------------------------------------------------- nothing raises, and the log row

@pytest.mark.parametrize("junk", [None, 0, "message", [], {}, {"sender": 1}, {"sender": "a", "receiver": "b", "kind": []},
                                  {"sender": "a", "receiver": "b", "kind": "claim", "text": 5},
                                  {"sender": "a", "receiver": "b", "kind": "claim", "text": "t", "evidence": "E1"},
                                  {"sender": "a", "receiver": "b", "kind": "claim", "text": "t", "evidence": ["E1"], "hashes": "x"},
                                  {"sender": "a", "receiver": "b", "kind": "vote", "verdict": ["proven"]},
                                  {"sender": "a", "receiver": "b", "kind": "check_result", "checker": None, "result": "pass"}])
def test_junk_comes_back_as_an_error_and_never_raises(junk):
    for call in (M.check, M.count, M.digest, M.to_record, M.render):
        out = call(junk)
        assert isinstance(out, (dict, str, int))
    assert M.check(junk)["ok"] is False


def test_the_log_row_carries_the_hash_of_exactly_what_is_stored():
    got = M.to_record(claim()["message"])
    assert got["ok"] and got["record"]["kind"] == "message"
    assert got["record"]["hash"] == M.digest(got["record"]["message"])
    assert got["record"]["hash"] == M.digest(claim()["message"])


def test_the_readable_line_shows_why():
    line = M.render(M.make("adv1", "critic1", "claim", claim="C1", evidence=["E1", "E2"], hashes=[H1, H2], text="Revenue was 4,200.")["message"])
    assert line == "adv1 -> critic1 claim C1 cites E1,E2: Revenue was 4,200."
    assert M.render(M.make("judge2", "chief", "vote", verdict="not proven")["message"]) == "judge2 -> chief vote verdict not proven"
    assert M.render({"kind": "claim"}) == ""


def test_the_constants_the_page_names_are_the_constants_in_the_code():
    assert (M.MAX_TEXT, M.MAX_EVIDENCE, M.MAX_MESSAGE_TOKENS, M.HASH_CHARS) == (400, 20, 400, 64)
    assert M.KINDS == ("claim", "evidence_request", "check_result", "objection", "vote")
    assert set(M.RESULTS) == {"pass", "fail", "inconclusive"}
