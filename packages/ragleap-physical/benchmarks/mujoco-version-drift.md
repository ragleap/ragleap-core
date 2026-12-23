# MuJoCo version drift

The version matrix runs the simulation-only repeatability benchmark on pinned MuJoCo releases with the same Python version, platform family, seed, step count and run count. Its workflow summary reports the exact versions and full SHA-256 fingerprints. A changed fingerprint is evidence of drift for this sampled trajectory only; it is not a general compatibility or safety claim.

The matrix currently tests MuJoCo 3.17.0 and 4.1.0 on Python 3.13. The workflow summary is the run-specific result table; no result is claimed until that workflow completes.
