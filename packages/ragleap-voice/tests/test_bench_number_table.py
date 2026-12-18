"""The table of number-normalization languages in bench.metrics (issue #2087)."""
import pathlib
import subprocess
import sys

import pytest

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
from ragleap_voice.bench import metrics, normalize, normalizer_version


def test_new_table_row_reaches_both_functions(monkeypatch):
    row = metrics.NumberLanguage("xx", "numbers_de", "numbers-xx.1")
    monkeypatch.setattr(metrics, "NUMBER_LANGUAGES", (*metrics.NUMBER_LANGUAGES, row))

    assert normalizer_version(numbers="xx") == "1+numbers-xx.1"
    assert normalize("Einundzwanzig Äpfel", numbers="xx") == "21 äpfel"


def test_type_error_lists_every_table_row(monkeypatch):
    row = metrics.NumberLanguage("xx", "numbers_de", "numbers-xx.1")
    monkeypatch.setattr(metrics, "NUMBER_LANGUAGES", (*metrics.NUMBER_LANGUAGES, row))

    with pytest.raises(TypeError, match=r"'ar', 'te', or 'xx'$"):
        normalizer_version(numbers=1)


def test_language_modules_load_only_when_used():
    script = """
import sys
sys.path.insert(0, sys.argv[1])

def loaded():
    return sorted(m for m in sys.modules if m.startswith("ragleap_voice.bench.numbers_"))

from ragleap_voice.bench import metrics, normalize, normalizer_version
assert loaded() == [], loaded()
for language in metrics.NUMBER_LANGUAGES:
    normalizer_version(language.code)
assert loaded() == [], loaded()
normalize("vingt et un", numbers="fr")
assert loaded() == ["ragleap_voice.bench.numbers_fr"], loaded()
"""
    result = subprocess.run([sys.executable, "-c", script, str(SRC)],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
