"""Thinking blocks are also removed from streamed answers and from tree-of-thought answers (the non-streaming cleaner already was)."""
import os
import random
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from core import generation
from core.generation import GenerationService, NO_ANSWER, _strip_thinking_blocks, _ThinkingStreamFilter

CLOSED = [
    "<thought>I should cite [S2] and [S3]</thought>Answer [S1]", "<think>plan</think>Answer", "<thinking>plan</thinking>\n\nAnswer",
    "<reasoning>plan</reasoning>Answer", "a <THINK>b</Think> c", "<think>one</think>Answer<thought>two</thought> end",
    "<thought>a</thought><think>b</think>Answer", "Hello <think>x</think>", "<think>x</think>  \n Answer with  spaces ",
]
PLAIN = ["plain answer", "  keeps its spaces  ", "1 < 2 and <b>bold</b>", "a </think> stray close", "ends with <th", "ends with <", "<thi",
         "x <thinking", "<<think", "no tags at all, but a long enough sentence to cross several pieces."]


def _run(text, size=None, seed=None):
    """Feed `text` in pieces and return everything the filter sent."""
    f = _ThinkingStreamFilter()
    rnd = random.Random(seed)
    out, i = [], 0
    while i < len(text):
        n = size or rnd.randint(1, 7)
        out.append(f.feed(text[i:i + n]))
        i += n
    out.append(f.finish())
    return "".join(out)


@pytest.mark.parametrize("raw", CLOSED)
@pytest.mark.parametrize("size", [1, 2, 3, 5, 1000])
def test_streamed_text_equals_the_non_streaming_cleaner(raw, size):
    # The only allowed difference: spaces at the very end next to a removed block (the stream has already sent them).
    assert _run(raw, size).strip() == _strip_thinking_blocks(raw).strip()


@pytest.mark.parametrize("raw", CLOSED + PLAIN)
def test_any_way_of_cutting_the_text_gives_the_same_result(raw):
    want = _strip_thinking_blocks(raw).strip()
    for seed in range(25):
        assert _run(raw, seed=seed).strip() == want


@pytest.mark.parametrize("raw", PLAIN)
@pytest.mark.parametrize("size", [1, 2, 4, 1000])
def test_text_without_a_thinking_block_comes_out_unchanged_and_complete(raw, size):
    assert _run(raw, size) == raw


def test_a_tag_split_between_pieces_is_still_held_back_and_removed():
    f = _ThinkingStreamFilter()
    assert f.feed("Before <THI") == "Before "
    assert f.feed("NK>secret plan</Th") == ""
    assert f.feed("ink> after") == " after"
    assert f.finish() == ""


def test_held_back_text_that_is_not_a_tag_is_sent_with_the_next_piece():
    f = _ThinkingStreamFilter()
    assert f.feed("a <th") == "a "
    assert f.feed("is is text") == "<this is text"
    assert f.finish() == ""


def test_thinking_text_is_never_sent_while_the_block_is_open():
    f = _ThinkingStreamFilter()
    assert f.feed("<think>") == "" and f.feed("hidden 1 ") == "" and f.feed("hidden 2 ") == ""
    assert f.feed("</think>Visible") == "Visible"


def test_a_block_that_never_closes_is_dropped_and_nothing_visible_gives_the_no_answer_text():
    f = _ThinkingStreamFilter()
    assert f.feed("<think>cut off while thinking") == "" and f.finish() == NO_ANSWER
    g = _ThinkingStreamFilter()
    assert g.feed("Answer first <thought>and a block that never ends") == "Answer first "
    assert g.finish() == ""                                  # something was already sent: nothing more, no extra text


def test_the_held_back_text_stays_small_and_hostile_input_is_fast():
    import time
    f = _ThinkingStreamFilter()
    t0 = time.time()
    f.feed("<think>")
    for _ in range(20000):
        f.feed("x" * 50)
    assert len(f._buf) <= len("</thinking>")
    h = _ThinkingStreamFilter()
    assert h.feed("<" * 50000) + h.finish() == "<" * 50000
    assert time.time() - t0 < 5


def test_the_filter_does_not_use_a_regular_expression():
    import inspect
    assert "re." not in inspect.getsource(generation._ThinkingStreamFilter)


# ---- generate_answer_stream ----

def _service(chain=None):
    s = object.__new__(GenerationService)
    s.primary_config = {"provider": "p1", "api_key": "x", "model": "m", "base_url": None}
    s.provider = "p1"
    s._chain = chain or [s.primary_config]
    s._fallback_chain = lambda: s._chain
    s._record_stream_usage = lambda *a, **k: None
    return s


def _stream(service, pieces_by_provider):
    def fake(config, prompt, temp, max_tok, holder=None):
        for p in pieces_by_provider[config["provider"]]:
            if isinstance(p, Exception):
                raise p
            yield p
    with patch.object(service, "_stream_provider", side_effect=fake):
        return list(service.generate_answer_stream("q", [], max_tokens=50))


def test_the_streamed_answer_has_no_thinking_in_it():
    out = _stream(_service(), {"p1": ["<thi", "nk>draft [S2]</th", "ink>30 days ", "[S1]."]})
    assert "".join(out) == "30 days [S1]." and all("think" not in x for x in out)


def test_the_cut_short_note_still_comes_after_the_visible_answer():
    s = _service()
    holder = {}

    def fake(config, prompt, temp, max_tok, result_holder=None):
        result_holder["finish_reason"] = "length"
        yield "<think>x</think>Partial answer, ends with <th"
    with patch.object(s, "_stream_provider", side_effect=fake):
        out = "".join(s.generate_answer_stream("q", [], max_tokens=50))
    assert out.startswith("Partial answer, ends with <th") and out.endswith("output limit.]_") and "x</think>" not in out


def test_a_provider_that_fails_while_only_thinking_falls_through_to_the_next():
    s = _service([{"provider": "p1"}, {"provider": "p2"}])
    out = _stream(s, {"p1": ["<think>hmm ", RuntimeError("boom")], "p2": ["Real answer."]})
    assert "".join(out) == "Real answer."


def test_a_provider_that_fails_after_visible_text_still_says_so():
    s = _service([{"provider": "p1"}, {"provider": "p2"}])
    out = _stream(s, {"p1": ["Start <think>x</think>of it ", RuntimeError("boom")], "p2": ["never used"]})
    assert "".join(out) == "Start of it \n[Error: generation interrupted]"


# ---- tree of thought ----

def _tot_service(replies):
    s = object.__new__(GenerationService)
    s.primary_config = {"provider": "p1", "api_key": "x", "model": "m", "base_url": None}
    s.provider = "p1"
    it = iter(replies)
    s._call_provider = lambda *a, **k: (next(it), {"finish_reason": "stop"})
    return s


def test_tree_of_thought_candidates_lose_their_thinking():
    s = _tot_service(["<think>draft one</think>Answer A", "<thought>draft two</thought>Answer B", "<think>third</think>Answer C", "2"])
    out = s.tree_of_thought("q", [], 0.5)
    assert out["answer"] == "Answer B" and "draft" not in out["answer"] and "draft" not in out["reasoning"] and "third" not in out["reasoning"]


def test_a_candidate_cut_off_while_thinking_is_not_a_candidate():
    s = _tot_service(["<think>never ends", "Answer B", "<think>x</think>", "1"])
    assert s.tree_of_thought("q", [], 0.5) is None           # only one real candidate: the caller falls back to the normal answer
    s = _tot_service(["<think>never ends", "Answer B", "Answer C", "2"])
    out = s.tree_of_thought("q", [], 0.5)
    assert out["answer"] == "Answer C" and "never ends" not in out["reasoning"]


def test_numbers_inside_the_judges_thinking_do_not_decide_the_pick():
    s = _tot_service(["Answer A", "Answer B", "Answer C", "<think>maybe 1, no 3</think>2"])
    assert s.tree_of_thought("q", [], 0.5)["answer"] == "Answer B"
    s = _tot_service(["Answer A", "Answer B", "Answer C", "<think>only thinking 3", "<think>again 3</think>2"])
    assert s.tree_of_thought("q", [], 0.5)["answer"] == "Answer B"


def test_generate_answer_in_tree_of_thought_mode_returns_the_clean_answer():
    s = _tot_service(["<think>a</think>Answer A", "<think>b</think>Answer B", "<think>c</think>Answer C", "1"])
    s._trim_chunks_to_budget = lambda c: c
    result = s.generate_answer("q", [], tot_mode=True, max_tokens=50)
    assert result["answer"] == "Answer A" and "think" not in result["reasoning"]


def test_spaces_a_removed_block_leaves_in_front_are_not_sent_but_other_spaces_are():
    assert _run("<think>x</think>  \n Answer", 1000) == "Answer"
    assert _run("<think>x</think>  \n Answer", 2) == "Answer"
    assert _run("  keeps <think>x</think>y", 3) == "  keeps y"
    assert _run("  no block here", 3) == "  no block here"
