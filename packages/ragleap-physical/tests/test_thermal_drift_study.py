import importlib.util
from pathlib import Path
import sys

_study_path = Path(__file__).resolve().parents[1] / "benchmarks" / "thermal_drift_study.py"
_spec = importlib.util.spec_from_file_location("thermal_drift_study", _study_path)
_study = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _study
_spec.loader.exec_module(_study)


def test_approved_controller_copes_with_slow_drift_but_loses_most_gain_at_fast_drift():
    results = _study.run_study()
    slow_without = results[(0.08, False)]
    slow_with = results[(0.08, True)]
    fast_without = results[(1.0, False)]
    fast_with = results[(1.0, True)]

    assert slow_with < slow_without * 0.5
    assert fast_with >= fast_without * 0.9
