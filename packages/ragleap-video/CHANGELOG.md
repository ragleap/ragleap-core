# Changelog

All notable changes to ragleap-video are recorded here, in the Keep a Changelog style.

## [Unreleased]
### Added
- A fake frame generator (fake_generator.py): numbered dummy frames of plain bytes, no image and no face, at a stated rate, frame size and simulated production time split into chunks. A cooperative generator checks the stop signal between chunks; one built with honours_stop=False ignores it. Not exported.
- A withdrawal controller (withdrawal.py) and its result record (stop_result.py), for point 4 of issue 2092. withdraw() closes a delivery gate under the lock every delivery holds, so no frame reaches the sink after it, then waits up to a stated bound and reports clean or forced; clean means the generator thread ended by the bound, judged by its own exit time. A forced stop leaves the generator thread running (Python cannot kill a thread); its frames are dropped and counted. Errors in the generator or the sink close the gate. Not exported.
- Measured stop times for six settings on one laptop, Python 3.10 and 3.12, in docs/design/withdrawal-stop-time.md, made with benchmarks/video/withdrawal_stop.py. The gate closed within 0.2 ms in every run; a cooperative generator always stopped clean, with a worst stop of 0.52 s (400 ms frames in one chunk), and every run of a generator that ignores the signal was forced. Simulated timing on one machine with heavy timer overshoot; no real model, no network.
- Tests for the generator, the controller and the stop times, and a CI job that runs them on Python 3.10 and 3.12.

### Fixed
- A sink that catches a reentrant withdraw() error can finish its already-started delivery without making the stop result invalid or leaving later withdraw() calls blocked.

## [0.0.1] - 2026-12-05
### Status
- A placeholder release of the name only. Planned, research only: no code beyond the version, no model selected, nothing measured, nothing to run. Do not depend on it. What is planned and what is known is in issue 1229 and docs/design/phone-and-video-boundary.md in the repository.
### Added
- Package skeleton: a version, a licence, a README that says planned, one test file and a design note on the boundary with ragleap-phone. No code, no model, nothing to run.
