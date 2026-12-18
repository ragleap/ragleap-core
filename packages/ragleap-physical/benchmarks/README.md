# Repeatability experiment

Run `python -m pytest -q benchmarks/test_repeatability.py` and `python benchmarks/repeatability.py --runs 3 --steps 100 --output benchmarks/result.json` in each environment. Preserve each JSON report separately; compare `sha256` arrays only when the XML, inputs, seed metadata, and step count match. Reports include Python, MuJoCo, platform, processor, machine architecture and model hash. Identical hashes demonstrate bitwise agreement for the sampled trajectory only, not a general cross-version or cross-machine guarantee. The seed is metadata because the arm model has no stochastic elements. No network or hardware.

The `ragleap-physical cross-platform repeatability` workflow runs this experiment on Linux, Windows and macOS, then publishes a fingerprint comparison table in the workflow run summary. It reports differences rather than treating different hashes as failures or claiming general cross-machine repeatability.

| Environment | Python | MuJoCo | Same-environment exact | Cross-environment exact |
|---|---|---|---|---|
| Colab run 1 | pending | pending | unverified | unverified |
| Colab run 2 (different version, if available) | pending | pending | unverified | unverified |
| Python 3.10 runner | pending | pending | unverified | unverified |
