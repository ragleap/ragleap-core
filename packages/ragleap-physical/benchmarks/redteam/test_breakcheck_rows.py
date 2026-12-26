"""Every row of the harness's break check still matches the source exactly once. Simulation only."""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def test_every_break_row_still_matches_the_source():
    run = subprocess.run([sys.executable, str(HERE / "breakcheck_redteam.py"), "--package", str(HERE.parents[1]), "--check-rows"],
                         capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout[-1500:] + run.stderr[-1500:]
