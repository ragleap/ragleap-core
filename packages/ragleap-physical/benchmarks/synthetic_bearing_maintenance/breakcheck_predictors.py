"""Detect deliberate predictor/evaluator defects in isolated source copies."""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
FILES = ("bearing_log.py", "predictors.py", "evaluate.py", "test_predictors.py")
MUTATIONS = (
    ("type_guard", "predictors.py", "if type(row) is not Sample:", "if False:", "test_only_telemetry"),
    ("subclass_guard", "predictors.py", "if type(row) is not Sample:", "if not isinstance(row, Sample):", "test_only_telemetry"),
    ("read_ahead", "predictors.py", "for row in samples:", "for row in tuple(samples):", "test_prefix_and_streaming"),
    ("future_score", "predictors.py", "score = row.vibration_m_s", "score = max(row.vibration_m_s, samples[-1].vibration_m_s)", "test_prefix_and_streaming"),
    ("window", "predictors.py", "WINDOW = 8", "WINDOW = 9", "test_fixed_and_trend_math"),
    ("forecast", "predictors.py", "FORECAST_STEPS = 5", "FORECAST_STEPS = 6", "test_fixed_and_trend_math"),
    ("negative_slope", "predictors.py", "max(0.0, slope)", "slope", "test_fixed_and_trend_math"),
    ("truth_leak", "evaluate.py", "scores(samples, trend=name == \"trend\")", "scores(truth, trend=name == \"trend\")", "test_predictor_inputs_and_label_independence"),
    ("length_guard", "evaluate.py", "if len(scored) != len(truth):", "if False:", "test_alignment"),
    ("time_guard", "evaluate.py", "if time != label.t_s:", "if False:", "test_alignment"),
    ("unknown_tail", "evaluate.py", "if label.positive is None:", "if False:", "test_count_and_unknown_tail"),
    ("threshold_boundary", "evaluate.py", "alarm = score >= threshold", "alarm = score > threshold", "test_count_and_unknown_tail"),
    ("undefined_metric", "evaluate.py", "return a / b if b else None", "return a / b if b else 0.0", "test_count_and_unknown_tail"),
    ("overlap_guard", "evaluate.py", "if set(DEVELOPMENT) & set(HELD_OUT):", "if False:", "test_seed_overlap"),
    ("heldout_tuning", "evaluate.py", "fit(tuple(runs(DEVELOPMENT)))", "fit(tuple(runs(HELD_OUT)))", "test_development_only_and_tie_break"),
    ("tie_break", "evaluate.py", 'c["f1"] or 0.0, c["threshold_m_s"]', 'c["f1"] or 0.0, -c["threshold_m_s"]', "test_development_only_and_tie_break"),
)


def run_variant(sources, selector, expected, output, name):
    with tempfile.TemporaryDirectory(prefix="bearing-predictor-break-") as d:
        root = Path(d)
        for filename, source in sources.items():
            compile(source, filename, "exec")
            (root / filename).write_text(source, encoding="utf-8", newline="\n")
        # Refuse a run that accidentally imports the original checkout instead.
        (root / "conftest.py").write_text(
            "from pathlib import Path\nimport bearing_log, predictors, evaluate\n"
            "assert all(Path(m.__file__).resolve().parent == Path(__file__).resolve().parent "
            "for m in (bearing_log, predictors, evaluate))\n", encoding="utf-8")
        xml = root / "result.xml"
        env = dict(os.environ, PYTHONPATH=str(root), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1")
        run = subprocess.run([sys.executable, "-m", "pytest", "-q", "test_predictors.py", "-k", selector,
                              "--junitxml", str(xml)], cwd=root, env=env, capture_output=True, text=True, timeout=60)
        (output / (name + ".txt")).write_text(f"exit={run.returncode}\n{run.stdout}\n{run.stderr}", encoding="utf-8")
        if not xml.is_file():
            raise RuntimeError(f"{name}: no JUnit report")
        (output / (name + ".xml")).write_bytes(xml.read_bytes())
        cases = ET.parse(xml).findall(".//testcase")
        failures = sum(c.find("failure") is not None for c in cases)
        errors = sum(c.find("error") is not None or c.find("skipped") is not None for c in cases)
        if (not cases or errors or run.returncode != expected or
                (failures > 0) != (expected == 1) or any(not c.get("name", "").startswith(selector) for c in cases)):
            raise RuntimeError(f"{name}: unexpected results: exit={run.returncode}, failures={failures}, errors/skips={errors}")
        return {"exit": run.returncode, "tests": [c.get("name") for c in cases], "failures": failures, "errors_or_skips": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    output = parser.parse_args().evidence.resolve()
    if output == HERE or HERE in output.parents:
        parser.error("evidence must be outside benchmark source")
    output.mkdir(parents=True, exist_ok=False)
    originals = {f: (HERE / f).read_bytes() for f in FILES}
    sources = {f: b.decode("utf-8").replace("\r\n", "\n") for f, b in originals.items()}
    records = []
    for name, module, old, new, selector in MUTATIONS:
        source = sources[module]
        if source.count(old) != 1:
            raise RuntimeError(f"{name}: ambiguous mutation anchor")
        mutant = dict(sources, **{module: source.replace(old, new, 1)})
        (output / (name + ".diff")).write_text("".join(difflib.unified_diff(source.splitlines(True),
            mutant[module].splitlines(True), fromfile=module, tofile=module)), encoding="utf-8")
        pristine = run_variant(sources, selector, 0, output, name + "-pristine")
        broken = run_variant(mutant, selector, 1, output, name + "-mutated")
        records.append({"mutation": name, "pristine": pristine, "mutated": broken})
        print(f"{name}: detected, {broken['failures']} intended failure(s), zero errors/skips")
    if any((HERE / f).read_bytes() != b for f, b in originals.items()):
        raise RuntimeError("original source changed")
    (output / "summary.json").write_text(json.dumps({"detected": len(records), "total": len(MUTATIONS),
        "source_sha256": {f: hashlib.sha256(b).hexdigest() for f, b in originals.items()}, "results": records},
        indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{len(records)}/{len(MUTATIONS)} deliberate mutations detected")


if __name__ == "__main__":
    main()
