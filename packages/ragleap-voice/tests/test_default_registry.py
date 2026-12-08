"""Guards on the default registry and on automatic engine selection (docs/design/auto-engine-selection.md).

They pin the rules written down there. The last one fails on purpose when a second default engine declares a language that another
engine of the same kind already declares: ordering by name must not decide silently which model answers; a routing design comes first.
"""

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ragleap_voice import engines  # noqa: E402

EXPECTED = {"parler": "tts", "whisper": "stt"}


def test_default_registry_holds_exactly_the_intended_engines():
    assert {i.name: i.kind for i in engines()} == EXPECTED


def test_no_default_engine_is_third_party():
    assert [i.name for i in engines() if i.third_party] == []


def test_unexported_engines_are_not_registered_by_default():
    names = [i.name for i in engines()]
    assert not [n for n in names if "zonos" in n or "sherpa" in n]


def test_no_language_is_declared_by_two_default_engines_of_the_same_kind():
    seen = {}
    for i in engines():
        for language in i.capabilities.languages:
            seen.setdefault((i.kind, language), []).append(i.name)
    clash = {key: names for key, names in seen.items() if len(names) > 1}
    assert not clash, "a routing design must come first (docs/design/auto-engine-selection.md): %r" % (clash,)
