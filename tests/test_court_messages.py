"""AI court: typed compact messages between agents (draft for stage #1880; run the mutation checks before packaging)."""
import inspect
import json
import uuid

import pytest

from core.court import messages as M

CASE = str(uuid.uuid4())


def ok(**kw):
    args = dict(case=CASE, seq=1, sender="adv1", to="clerk", kind="claim", claim="C1", evidence=["E1", "E2"], text="The car was red.")
    args.update(kw)
    r = M.make(**args)
    assert r["ok"], r
    return r["message"]


def retoken(msg):
    return M._estimate(M.canonical({k: v for k, v in msg.items() if k != "tokens"}))


def test_a_message_has_a_token_count_and_a_digest_that_covers_everything_else():
    m = ok()
    assert m["v"] == 1 and m["tokens"] > 0 and len(m["digest"]) == 64 and m["from"] == "adv1" and m["evidence"] == ["E1", "E2"]
    assert M.validate(m) == {"ok": True}
    for key, value in (("text", "The car was blue."), ("seq", 2), ("to", "judge1"), ("evidence", ["E1"]), ("claim", "C2"), ("kind", "objection")):
        changed = dict(m, **{key: value})
        changed["tokens"] = retoken(changed)  # the count is right, so only the digest is stale
        assert M.validate(changed) == {"ok": False, "error": "digest_mismatch"}, key


def test_the_digest_does_not_depend_on_the_order_the_keys_were_written():
    m = ok()
    shuffled = {k: m[k] for k in reversed(list(m))}
    assert M.digest(shuffled) == m["digest"] and M.canonical(shuffled) == M.canonical(m)


def test_the_wire_form_round_trips_and_is_compact():
    m = ok()
    w = M.to_wire(m)["wire"]
    assert " " not in w.replace("The car was red.", "") and M.from_wire(w) == {"ok": True, "message": m}
    assert len(w) < 400 and json.loads(w)["digest"] == m["digest"]
    assert M.to_wire({k: v for k, v in m.items() if k != "digest"})["ok"]                     # a message without its digest gets one on the wire


@pytest.mark.parametrize("wire,code", [
    (None, "too_big"), (5, "too_big"), ("x" * 6001, "too_big"), ("not json", "not_json"), ("[1]", "not_a_message"), ("null", "not_a_message"),
    ('{"v":1}', "missing_field"), ("[" * 5000, "not_json"),
])
def test_bad_wire_text_is_refused(wire, code):
    assert M.from_wire(wire)["error"] == code and M.from_wire(wire)["ok"] is False


def test_a_wire_message_without_a_digest_is_refused():
    m = ok()
    bare = json.dumps({k: v for k, v in m.items() if k != "digest"})
    assert M.from_wire(bare) == {"ok": False, "error": "digest_missing"}


@pytest.mark.parametrize("change,code", [
    (dict(v=2), "bad_version"), (dict(v=True), "bad_version"), (dict(case="x"), "bad_case"), (dict(case=5), "bad_case"), (dict(seq=0), "bad_seq"),
    (dict(seq=True), "bad_seq"), (dict(seq="1"), "bad_seq"), (dict(**{"from": ""}), "bad_name"), (dict(to="a b"), "bad_name"), (dict(to="x" * 61), "bad_name"),
    (dict(kind="rumour"), "bad_kind"), (dict(claim="c1"), "bad_claim_ref"), (dict(claim="C01"), "bad_claim_ref"), (dict(evidence="E1"), "bad_evidence_refs"),
    (dict(evidence=["E1", "E1"]), "bad_evidence_refs"), (dict(evidence=["e1"]), "bad_evidence_refs"), (dict(evidence=["E%d" % i for i in range(1, 52)]), "bad_evidence_refs"),
    (dict(evidence_hash="xyz"), "bad_evidence_hash"), (dict(evidence_hash="A" * 64), "bad_evidence_hash"), (dict(text="x" * 501), "bad_text"),
    (dict(text="bad\x00byte"), "bad_text"), (dict(text=5), "bad_text"), (dict(tokens=-1), "bad_tokens"), (dict(tokens=1.5), "bad_tokens"), (dict(tokens=True), "bad_tokens"),
    (dict(extra=1), "unknown_field"), (dict(__class__=1), "unknown_field"),
])
def test_validation_refuses_each_kind_of_bad_message(change, code):
    base = {k: v for k, v in ok().items() if k != "digest"}
    r = M.validate(dict(base, **change))
    assert r["ok"] is False and r["error"] == code, (change, r)


def test_missing_and_non_dict_messages():
    base = {k: v for k, v in ok().items() if k != "digest"}
    for key in M.REQUIRED:
        broken = {k: v for k, v in base.items() if k != key}
        assert M.validate(broken) == {"ok": False, "error": "missing_field", "field": key}
    for bad in (None, [], "x", 5):
        assert M.validate(bad) == {"ok": False, "error": "not_a_message"}


def test_each_kind_has_its_own_rule():
    assert M.make(CASE, 1, "a", "b", "claim", text="no ref")["error"] == "claim_needs_ref"
    assert M.make(CASE, 1, "a", "b", "vote", text="guilty")["error"] == "vote_needs_verdict"
    assert M.make(CASE, 1, "j1", "chief", "vote", text="likely")["ok"]
    assert M.make(CASE, 1, "a", "b", "evidence_request", text="  ")["error"] == "request_needs_text"
    assert M.make(CASE, 1, "a", "b", "evidence_request", text="Please add the 2014 weather log.")["ok"]
    assert M.make(CASE, 2, "crit1", "adv1", "objection", claim="C3", evidence=["E4"], text="E4 says 40, not 400.")["ok"]
    assert M.make(CASE, 3, "forensics", "clerk", "check_result", claim="C3", text="calculation verified")["ok"]


def test_ids_and_hashes_travel_instead_of_documents():
    h = M.evidence_hash(["a" * 64, "b" * 64])
    assert len(h) == 64 and h != M.evidence_hash(["b" * 64, "a" * 64])
    m = ok(evidence_hash_value=h, evidence=["E1", "E2", "E3"])
    assert m["evidence_hash"] == h and m["tokens"] < 120                                 # three evidence items, still a few dozen tokens


def test_make_refuses_what_validate_refuses():
    assert M.make("x", 1, "a", "b", "claim", claim="C1") == {"ok": False, "error": "bad_case"}
    assert M.make(CASE, 0, "a", "b", "claim", claim="C1")["error"] == "bad_seq"
    assert M.make(CASE, 1, "a", "b", "claim", claim="C1", text="x" * 501)["error"] == "bad_text"


def test_the_wire_limit():
    m = ok(evidence=["E%d" % i for i in range(1, 51)], text="x" * 500)
    assert M.to_wire(m)["ok"] and len(M.to_wire(m)["wire"]) <= M.MAX_WIRE


def test_the_module_is_plain_code():
    src = inspect.getsource(M)
    for token in ("socket", "requests", "subprocess", "open(", "import re\n", "float(", "pickle", "ev" + "al(", "ex" + "ec("):
        assert token not in src, token


def test_a_sender_cannot_state_its_own_token_count():
    m = ok()
    for lie in (0, m["tokens"] - 1, m["tokens"] + 1, 10 ** 6):
        r = M.validate(dict(m, tokens=lie))
        assert r == {"ok": False, "error": "tokens_mismatch"}, lie
    bare = {k: v for k, v in m.items() if k not in ("tokens", "digest")}
    bare["digest"] = M.digest(bare)  # a valid digest, but no token count: it would escape the budget
    assert M.from_wire(json.dumps(bare)) == {"ok": False, "error": "tokens_missing"}


@pytest.mark.parametrize("bad", ["E\u00b2", "E\u0663", "E\uff11", "E1\u00b2", "E0", "E01", "E", "E-1", "E 1", "E1" + "0" * 11])
def test_ids_are_ascii_digits_only_and_never_raise(bad):
    base = {k: v for k, v in ok().items() if k != "digest"}
    for key, value, code in (("evidence", [bad], "bad_evidence_refs"), ("claim", bad.replace("E", "C", 1), "bad_claim_ref")):
        assert M.validate(dict(base, **{key: value})) == {"ok": False, "error": code}, (key, bad)


@pytest.mark.parametrize("good", ["E1", "E10", "E123456789012"[:12]])
def test_plain_ids_pass(good):
    assert M.make(CASE, 1, "a", "b", "claim", claim="C1", evidence=[good], text="t")["ok"]


@pytest.mark.parametrize("name", ["\u00e9cole", "\u0430dv", "a\u00b2", "adv\u202e1"])
def test_names_are_ascii_so_look_alike_letters_cannot_pass(name):
    assert M.make(CASE, 1, name, "b", "claim", claim="C1", evidence=["E1"], text="t") == {"ok": False, "error": "bad_name"}


@pytest.mark.parametrize("case", ["A" * 36, "-" * 36, str(uuid.uuid4()).replace("-", "x"), str(uuid.uuid4()).upper(), str(uuid.uuid4()) + " "])
def test_the_case_id_is_a_lower_case_uuid(case):
    assert M.make(case, 1, "a", "b", "claim", claim="C1", evidence=["E1"], text="t") == {"ok": False, "error": "bad_case"}


def test_a_non_string_digest_is_refused_not_raised():
    assert M.validate(dict(ok(), digest=5)) == {"ok": False, "error": "digest_mismatch"}


def test_the_vote_words_are_the_court_verdicts():
    from core.court.tokens import VERDICTS
    for v in VERDICTS:
        assert M.make(CASE, 1, "judge1", "chief", "vote", text=v)["ok"], v
    assert M.make(CASE, 1, "judge1", "chief", "vote", text="guilty")["error"] == "vote_needs_verdict"


def test_limits_are_exact_at_both_sides():
    assert M.make(CASE, 1, "a" * 60, "b" * 60, "claim", claim="C1", evidence=["E1"], text="t")["ok"]
    assert M.make(CASE, 1, "a" * 61, "b", "claim", claim="C1", evidence=["E1"], text="t")["error"] == "bad_name"
    assert M.make(CASE, 1, "a.b-c_D9", "b", "claim", claim="C1", evidence=["E1"], text="t")["ok"]
    assert M.make(str(uuid.uuid4()) + "0", 1, "a", "b", "claim", claim="C1", evidence=["E1"], text="t")["error"] == "bad_case"
    assert M.make(CASE, 1, "a", "b", "claim", claim="C1", evidence=["E%d" % i for i in range(1, 51)], text="t")["ok"]
    assert M.make(CASE, 1, "a", "b", "claim", claim="C1", evidence=["E1"], text="x" * 500)["ok"]
    assert M.make(CASE, 1, "a", "b", "claim", claim="C1", evidence=["E1"], text="x" * 500 + "y")["error"] == "bad_text"
    for h in ("a" * 63, "a" * 65, "a" * 60):
        assert M.make(CASE, 1, "a", "b", "claim", claim="C1", evidence=["E1"], evidence_hash_value=h, text="t")["error"] == "bad_evidence_hash"
    assert M.make(CASE, 1, "a", "b", "claim", claim="C1", evidence=["E1"], evidence_hash_value="a" * 64, text="t")["ok"]


def test_text_may_hold_newline_and_tab_but_no_other_control_character():
    for good in ("a\nb", "a\tb"):
        assert M.make(CASE, 1, "a", "b", "claim", claim="C1", evidence=["E1"], text=good)["ok"]
    for bad in ("a\x1fb", "a\rb", "a\x00b", "a\x0bb"):
        assert M.make(CASE, 1, "a", "b", "claim", claim="C1", evidence=["E1"], text=bad)["error"] == "bad_text"


def test_the_token_estimate_is_a_quarter_of_the_characters_rounded_up():
    assert [M._estimate(x) for x in ("", "a", "abcd", "abcde", "a" * 8, "a" * 9)] == [0, 1, 1, 2, 2, 3]


def test_empty_fields_are_left_out_of_the_message():
    m = M.make(CASE, 1, "a", "b", "claim", claim="C1")["message"]
    assert "text" not in m and "evidence" not in m and "evidence_hash" not in m
    m2 = M.make(CASE, 1, "a", "b", "claim", claim="C1", evidence=["E1"], evidence_hash_value="b" * 64, text="t")["message"]
    assert m2["evidence"] == ["E1"] and m2["evidence_hash"] == "b" * 64 and m2["text"] == "t"
    assert "claim" not in M.make(CASE, 1, "a", "b", "evidence_request", text="more files?")["message"]


def test_the_evidence_hash_is_over_the_item_hashes_in_order():
    import hashlib
    assert M.evidence_hash(["a", "b"]) == hashlib.sha256(b"a\nb").hexdigest()
    assert M.evidence_hash(["ab"]) != M.evidence_hash(["a", "b"]) and M.evidence_hash(["a", "b"]) != M.evidence_hash(["b", "a"])


def test_non_ascii_text_is_written_as_escapes_and_round_trips():
    m = ok(text="caf\u00e9 \U0001f600")
    assert "\\u00e9" in M.canonical(m) and M.canonical(m).isascii()
    wire = M.to_wire(m)["wire"]
    assert wire.isascii() and M.from_wire(wire) == {"ok": True, "message": m}


def test_too_many_unknown_fields_are_listed_in_short():
    base = {k: v for k, v in ok().items() if k != "digest"}
    extra = {"zz%d" % i: 1 for i in range(7)}
    r = M.validate(dict(base, **extra))
    assert r["error"] == "unknown_field" and r["fields"] == ["zz0", "zz1", "zz2", "zz3", "zz4"]
    long_key = "k" * 50
    assert M.validate(dict(base, **{long_key: 1}))["fields"] == ["k" * 30]


def _wire_length_message(target):
    """A valid message whose wire form is exactly `target` characters: emoji count 12, accented letters 6, plain letters 1."""
    probe = M.make(CASE, 1, "a", "b", "claim", claim="C1", evidence=["E1"], text="x")["message"]
    fixed = len(M.canonical(probe)) - 1 + len(',"digest":""') + 64
    for emoji in range(0, 501):
        for accent in range(0, 501 - emoji):
            for digits in range(0, 5):  # a longer text has a longer token count: more digits
                plain = target - fixed - digits - 12 * emoji - 6 * accent
                if not (0 < emoji + accent + plain <= 500 and plain >= 0):
                    continue
                text = "\U0001f600" * emoji + "\u00e9" * accent + "x" * plain
                r = M.make(CASE, 1, "a", "b", "claim", claim="C1", evidence=["E1"], text=text)
                if r["ok"] and len(M.canonical(r["message"])) + len(',"digest":""') + 64 == target:
                    return r["message"]
    raise AssertionError("no message of that size")


def test_the_wire_size_limit_is_exact():
    at = _wire_length_message(M.MAX_WIRE)
    out = M.to_wire(at)
    assert out["ok"] and len(out["wire"]) == M.MAX_WIRE
    assert M.from_wire(out["wire"]) == {"ok": True, "message": at}
    over = _wire_length_message(M.MAX_WIRE + 1)
    assert M.to_wire(over) == {"ok": False, "error": "too_big"}
    assert M.from_wire("x" * (M.MAX_WIRE + 1)) == {"ok": False, "error": "too_big"}
    assert M.from_wire("x" * M.MAX_WIRE) == {"ok": False, "error": "not_json"}


def test_deeply_nested_wire_text_is_refused_not_raised():
    assert M.from_wire("[" * 5000) == {"ok": False, "error": "not_json"}


def test_evidence_must_be_a_list():
    base = {k: v for k, v in ok().items() if k != "digest"}
    for bad in (("E1",), {"E1": 1}, {"E1"}):
        assert M.validate(dict(base, evidence=bad)) == {"ok": False, "error": "bad_evidence_refs"}


# ---------------------------------------------------------------- questions

ASKS = ("why", "where", "what", "when", "who", "how", "how much", "what if", "what else")
OLDER_KINDS = {"claim": dict(claim="C1"), "evidence_request": dict(text="Please add the log."), "check_result": dict(claim="C1", text="verified"),
               "objection": dict(claim="C1", text="E4 says 40."), "vote": dict(text="likely")}


def test_a_question_is_a_kind_with_its_own_ask_field_and_the_version_stays_1():
    assert M.KINDS == ("claim", "evidence_request", "check_result", "objection", "vote", "question")
    assert M.FIELDS[-1] == "ask" and M.ASKS == ASKS and M.VERSION == 1


@pytest.mark.parametrize("word", ASKS)
@pytest.mark.parametrize("more", [{}, {"text": "Which page shows it?"}, {"evidence": ["E1"]}, {"text": "Which page shows it?", "evidence": ["E1"]}])
def test_a_question_with_each_ask_word_is_accepted_and_survives_the_wire(word, more):
    r = M.make(CASE, 1, "crit1", "adv1", "question", claim="C1", ask=word, **more)
    assert r["ok"], r
    m = r["message"]
    assert m["kind"] == "question" and m["ask"] == word and m["claim"] == "C1"
    assert {k: m[k] for k in ("text", "evidence") if k in m} == more
    assert M.validate(m) == {"ok": True}
    assert M.from_wire(M.to_wire(m)["wire"]) == {"ok": True, "message": m}


def test_the_digest_covers_the_ask_word():
    m = M.make(CASE, 1, "crit1", "adv1", "question", claim="C1", ask="why")["message"]
    for word in ASKS[1:]:
        changed = dict(m, ask=word)
        changed["tokens"] = retoken(changed)
        assert M.validate(changed) == {"ok": False, "error": "digest_mismatch"}, word


@pytest.mark.parametrize("bad", ["Why", " why", "why ", "howmuch", "", 5, True, None, ["why"]])
def test_an_ask_that_is_not_exactly_one_of_the_words_is_refused(bad):
    question = {"v": 1, "case": CASE, "seq": 1, "from": "crit1", "to": "adv1", "kind": "question", "claim": "C1", "text": "Which page?"}
    assert M.validate(dict(question, ask=bad)) == {"ok": False, "error": "bad_ask"}
    assert M.make(CASE, 1, "crit1", "adv1", "question", claim="C1", text="Which page?", ask=bad) == {"ok": False, "error": "bad_ask"}


@pytest.mark.parametrize("bad", [{1, 2}, object(), b"why"])
def test_an_ask_that_json_cannot_hold_is_refused_not_raised(bad):
    assert M.make(CASE, 1, "crit1", "adv1", "question", claim="C1", ask=bad) == {"ok": False, "error": "bad_ask"}
    assert M.make(CASE, 1, "a", "b", "claim", claim="C1", ask=bad) == {"ok": False, "error": "bad_ask"}


def test_a_question_without_an_ask_word_or_without_a_claim_is_refused():
    assert M.make(CASE, 1, "crit1", "adv1", "question", claim="C1", text="Which page?") == {"ok": False, "error": "bad_ask"}
    assert M.make(CASE, 1, "crit1", "adv1", "question", ask="why", text="Which page?") == {"ok": False, "error": "question_needs_claim"}


@pytest.mark.parametrize("kind", sorted(OLDER_KINDS))
def test_the_older_kinds_do_not_take_an_ask_word(kind):
    assert M.make(CASE, 1, "a", "b", kind, **OLDER_KINDS[kind])["ok"]
    assert M.make(CASE, 1, "a", "b", kind, ask="why", **OLDER_KINDS[kind]) == {"ok": False, "error": "bad_ask"}


def test_the_digest_and_the_wire_text_of_an_older_message_have_not_moved():
    r = M.make("3f2b8c1a-5d4e-4f6a-8b7c-9d0e1f2a3b4c", 7, "adv1", "clerk", "claim", claim="C3", evidence=["E1", "E12"],
               text="The car was red (caf\u00e9, 14:05).")
    digest = "a30b5f852f0edd797bb29dfe6de29315a96eff914044e2fe5b290ac7f1122764"
    wire = ('{"case":"3f2b8c1a-5d4e-4f6a-8b7c-9d0e1f2a3b4c","claim":"C3","evidence":["E1","E12"],"from":"adv1","kind":"claim","seq":7,'
            '"text":"The car was red (caf\\u00e9, 14:05).","to":"clerk","tokens":47,"v":1,"digest":"%s"}' % digest)
    assert r["message"]["digest"] == digest
    assert M.to_wire(r["message"]) == {"ok": True, "wire": wire}
    assert M.from_wire(wire) == {"ok": True, "message": r["message"]}


def test_make_refuses_values_that_cannot_be_written_as_text_instead_of_raising():
    for odd in (lambda: 1, b"x", object(), {"a": 1}, [1], 2.5, ("E1",)):
        for fields in ({"claim": odd}, {"text": odd}, {"evidence": [odd]}, {"evidence_hash_value": odd}, {"case": odd}, {"sender": odd}, {"to": odd}):
            args = {"case": CASE, "seq": 1, "sender": "a", "to": "b", "kind": "claim", "claim": "C1"}
            args.update(fields)
            out = M.make(**args)
            assert out["ok"] is False and isinstance(out["error"], str), (fields, out)
    assert M.make(CASE, 1, "a", "b", "claim", claim="C1")["ok"] is True
