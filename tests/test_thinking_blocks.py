"""Thinking blocks (<think>, <thinking>, <thought>, <reasoning>) written into a model's answer are removed before anyone sees them."""
import os
import sys
import time
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from core import generation
from core.generation import GenerationService, NO_ANSWER, _strip_thinking_blocks


def _service():
    service = object.__new__(GenerationService)
    service.primary_config = {"provider": "testprovider", "api_key": "x", "model": "m", "base_url": None}
    service.provider = "testprovider"
    return service


@pytest.mark.parametrize("raw,clean", [
    ("<thought>I should cite [S2] and [S3]</thought>Answer [S1]", "Answer [S1]"),
    ("<think>plan</think>Answer", "Answer"),
    ("<thinking>plan</thinking>\n\nAnswer", "Answer"),
    ("<reasoning>plan</reasoning>Answer", "Answer"),
    ("a <THINK>b</Think> c", "a  c"),
    ("<think>one</think>Answer<thought>two</thought> end", "Answer end"),
    ("<thought>a</thought><think>b</think>Answer", "Answer"),
])
def test_closed_blocks_are_removed(raw, clean):
    assert _strip_thinking_blocks(raw) == clean


@pytest.mark.parametrize("text", [
    "plain answer", "  keeps its spaces  ", "1 < 2 and <b>bold</b>", "a </think> stray close", "", "No answer generated.",
])
def test_text_without_a_thinking_block_is_returned_unchanged(text):
    assert _strip_thinking_blocks(text) == text


@pytest.mark.parametrize("raw", ["<think>cut off while thinking", "Answer first <thought>and then a block that never ends", "<think>x</think><think>y"])
def test_a_block_that_never_ends_leaves_no_answer(raw):
    assert _strip_thinking_blocks(raw) == NO_ANSWER


def test_only_thinking_leaves_no_answer():
    assert _strip_thinking_blocks("<think>all of it</think>") == NO_ANSWER
    assert _strip_thinking_blocks("<think>a</think>  <thought>b</thought> ") == NO_ANSWER


def test_hostile_input_is_fast():
    t0 = time.time()
    assert _strip_thinking_blocks("<think>" * 20000) == NO_ANSWER
    assert _strip_thinking_blocks("<think>x</think>" * 1500) == NO_ANSWER
    assert _strip_thinking_blocks("<" * 50000) == "<" * 50000
    assert time.time() - t0 < 3


def test_generate_answer_returns_only_the_visible_answer():
    service = _service()
    with patch.object(service, "_call_provider",
                      return_value=("<thought>draft [S2] [S3]</thought>30 days [S1].", {"finish_reason": "stop"})):
        result = service.generate_answer("question", [], max_tokens=100)
    assert result["answer"] == "30 days [S1]."


def test_generate_answer_with_only_thinking_gives_the_no_answer_text():
    service = _service()
    with patch.object(service, "_call_provider", return_value=("<think>never ends", {"finish_reason": "length"})):
        result = service.generate_answer("question", [], max_tokens=100)
    assert result["answer"] == NO_ANSWER


def test_the_cleaner_does_not_use_a_regular_expression():
    import inspect
    src = inspect.getsource(generation._strip_thinking_blocks)
    assert "re." not in src
