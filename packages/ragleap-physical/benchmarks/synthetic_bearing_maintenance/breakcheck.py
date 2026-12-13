"""Prove benchmark checks catch intentional defects in disposable copies only."""
import argparse
import difflib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
MODULE = "bearing_log.py"
GEN = "test_bearing_log.py"
REPLAY = "test_bearing_replay.py"
MUTATIONS = (
    ("seed_guard", "if type(seed) is not int or not 0 <= seed <= 2**32 - 1:", "if False:", GEN, "test_bad_seed"),
    ("scenario_guard", "if scenario not in SCENARIOS:", "if False:", GEN, "test_bad_scenario"),
    ("unseeded_rng", "rng = Random(seed)", "rng = Random()", GEN, "test_repeatable_and_bounded"),
    ("ignored_seed", "rng = Random(seed)", "rng = Random(0)", GEN, "test_repeatable_and_bounded"),
    ("sequence_guard", "if not isinstance(rows, Sequence):", "if False:", GEN, "test_non_sequence"),
    ("row_cap", "if not 1 <= len(rows) <= STEPS:", "if False:", GEN, "test_row_cap"),
    ("sample_type", "if type(row) is not Sample:", "if False:", GEN, "test_no_label_in_telemetry"),
    ("time_guard", "if type(row.t_s) is not int or not last < row.t_s <= (STEPS - 1) * 60:", "if False:", GEN, "test_bad_time or test_time_order"),
    ("vibration_guard", "if type(row.vibration_m_s) not in (int, float) or not 0 <= row.vibration_m_s <= 0.1:", "if False:", GEN, "test_bad_vibration"),
    ("load_guard", "if type(row.load) not in (int, float) or not 0 <= row.load <= 1:", "if False:", GEN, "test_bad_load"),
    ("label_header", 'output = ["t_s,vibration_m_s,load"]', 'output = ["t_s,vibration_m_s,load,wear"]', GEN, "test_no_label_in_telemetry"),
    ("unknown_tail", "if i + HORIZON < STEPS else None)", "if i + HORIZON < STEPS else False)", GEN, "test_truth_contract"),
    ("maintenance_flag", 'i == 95 and scenario in ("wear", "weak_wear"),', "False,", GEN, "test_truth_contract"),
    ("replay_cap", "max_rows=STEPS)", "max_rows=STEPS + 1)", REPLAY, "test_replay_row_cap"),
    ("replay_label_allowance", 'Column("load", "load", "1", 0.0, 1.0),\n    ))', 'Column("load", "load", "1", 0.0, 1.0),\n    ), ignore=("wear",))', REPLAY, "test_replay_refuses_label_columns"),
)


def run(source, test_file, selector, expected, label, evidence):
    with tempfile.TemporaryDirectory(prefix="bearing-breakcheck-") as directory:
        root = Path(directory)
        compile(source, MODULE, "exec")
        (root / MODULE).write_text(source, encoding="utf-8")
        (root / test_file).write_bytes((HERE / test_file).read_bytes())
        xml = root / "result.xml"
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
        # When running from a checkout, retain access to the real package in src/.
        src = HERE.parent.parent / "src"
        env["PYTHONPATH"] = os.pathsep.join([str(root), str(src), env.get("PYTHONPATH", "")])
        result = subprocess.run([sys.executable, "-m", "pytest", "-q", test_file, "-k", selector,
                                 "--junitxml", str(xml)], cwd=root, env=env, capture_output=True,
                                text=True, timeout=60)
        log = f"exit={result.returncode}\n{result.stdout}\n{result.stderr}"
        (evidence / f"{label}.txt").write_text(log, encoding="utf-8")
        if not xml.is_file():
            raise RuntimeError(f"{label}: no test XML")
        (evidence / f"{label}.xml").write_bytes(xml.read_bytes())
        cases = ET.parse(xml).findall(".//testcase")
        failures = sum(case.find("failure") is not None for case in cases)
        errors = sum(case.find("error") is not None or case.find("skipped") is not None for case in cases)
        # A test import/collection error, skip or missing selection is not a detection.
        if not cases or errors or result.returncode != expected or (failures > 0) != (expected == 1):
            raise RuntimeError(f"{label}: unexpected result ({result.returncode}, {failures}, {errors})")
        print(f"{label}: {'detected' if expected else 'pristine PASS'}; {len(cases)} tests, {failures} failures, {errors} errors/skips")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--generator-only", action="store_true", help="does not qualify the replay adapter")
    args = parser.parse_args()
    evidence = args.evidence.resolve()
    if evidence == HERE or HERE in evidence.parents:
        parser.error("evidence must be outside the benchmark source folder")
    evidence.mkdir(parents=True, exist_ok=False)
    source = (HERE / MODULE).read_text(encoding="utf-8")
    selected = [item for item in MUTATIONS if not args.generator_only or item[3] == GEN]
    for label, old, new, test_file, selector in selected:
        if source.count(old) != 1:
            raise RuntimeError(f"{label}: exact mutation anchor not unique")
        mutated = source.replace(old, new, 1)
        (evidence / f"{label}.diff").write_text("".join(difflib.unified_diff(source.splitlines(True), mutated.splitlines(True),
                                                        fromfile=MODULE, tofile=MODULE)), encoding="utf-8")
        run(source, test_file, selector, 0, label + "-pristine", evidence)
        run(mutated, test_file, selector, 1, label + "-mutated", evidence)
    assert (HERE / MODULE).read_text(encoding="utf-8") == source
    print(f"{len(selected)}/{len(selected)} deliberate mutations detected; "
          + ("generator-only, replay unverified" if args.generator_only else "full benchmark mutation gate PASS"))


if __name__ == "__main__":
    main()
