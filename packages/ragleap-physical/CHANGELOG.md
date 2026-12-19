# Changelog

All notable changes are listed here. Format: Keep a Changelog.

## [Unreleased]

### Fixed
- Energy adapter inputs above the finite-float range now raise the documented validation errors instead of leaking `OverflowError`.

### Added
- A standard-library, seeded pytest fuzzer now feeds hostile plain data to `Observation.from_raw`, including oversized numbers and lists, malformed types, long strings, deep nesting and duplicate IDs. It requires either `ValidationError` or a bounded observation with no duplicate IDs; it does not use third-party fuzzing dependencies.
- `FakeEnergySiteAdapter` now reports an invented daily peak-tariff flag and dimensionless multiplier, plus the largest sampled site-power value. The tariff schedule is configurable and included in the model fingerprint. The multiplier is not a currency price, and sampled peak power is not a utility billing-window average. The constructor signature and public API snapshot were updated.
- Conformance measurement, not a conformance claim: the official MCP conformance suite (@modelcontextprotocol/conformance 0.1.16, and 0.2.0-alpha.12 as an informative run) was run against the server at the observe level on 2026-12-14. The stable version exits with code 0 in 7 of 32 server scenarios and the alpha in 18 of 65. The other scenarios test features the server does not implement (resources, prompts, sampling, elicitation, logging, completion, progress, tasks, input_required) or are listed here. Some scenarios pass only because they check the shape of a tool result (an unknown tool gives a well-formed error result). Differences that are not defects: the server refuses any request that carries an Origin header unless it is in allowed_origins (the suite expects a loopback origin to be accepted), and its -32022 list names the handshake versions as well as 2026-07-28 (one alpha check on that list fails and the reason is not understood).

- An invented six-axis MuJoCo arm model with joint limits and workspace-envelope tests, using the existing generic servo adapter.

### Fixed
- The MCP server and operator console now route standard-library HTTP errors through the bounded lingering-close path, including unsupported methods with request bodies.
- The simulated machine-tool adapter has a default-off `thermal_drift_um_per_part` parameter for the invented drift study; the public API snapshot is updated.
- The MCP server ignores spaces and tabs around the values of the MCP-Protocol-Version, Mcp-Method and Mcp-Name headers, and it refuses a stateless request that lacks the protocol version or the client capabilities in its `_meta` with error -32602 and HTTP 400 (a request is stateless if its `_meta` carries the protocol version, if its MCP-Protocol-Version header names 2026-07-28, or if it is a server/discover request). Requests of the handshake versions are answered exactly as before.

## [0.0.7] - 2026-12-13

### Added
- CI: a Windows job and a macOS job run the test suite on every change to this package (Python 3.11 and 3.13 on Windows, 3.10 and 3.13 on macOS). They are informative for now, not blocking, and their results are not a claim of Windows or macOS support.
- The red-team harness has three more classes, for the memory caps (S11), the dry run and the workspace box (S6) and the simulated-adapter flag (S13). The flag class first reported two behaviours of main as known, not as findings (a truthy value that is not True was accepted, and a flag changed after the Bridge was built was not noticed); the Bridge now refuses both. S12 has no class (no honest probe) and S3 is covered only indirectly.
- A page `docs/versioning.md` states what the version numbers 0.0.x, 0.1.0 and 1.0.0 are meant to promise and the conditions for entering each. A version number is a label, not a safety claim.
- A break-it review of the busy refusal of the operator console (`tests/test_console_busy_linger_review.py`): the refusal is lingered and counted, a flood of silent refused clients does not delay a stop, helpers do not leak threads or sockets, the helper cap holds, a client that sends more than 1 MiB is cut off, and a helper that cannot start does not leak its slot.
- A benchmark (`benchmarks/console_burst.py`, tests `benchmarks/test_console_burst.py`) opens a burst of connections to the operator console from another process and prints the spread of the opening time over repeated runs, for the refusal closed in the accept loop (a stand-in, not the earlier code), the helper threads with a listen queue of 5 and of 128, and optionally 512. It prints a table and does not pass or fail on timing. The review tests of the busy refusal are stronger: a counter test, a stuck-helper test that fails when no refusal lingers, and a burst test.
- CI: a Windows job (`ragleap-physical-windows-repeat.yml`) repeats three console tests many times on Python 3.11 and 3.13 and counts the failures, so that a change to the busy refusal is judged by a rate and not by one run. It is informative, starts by hand, and runs on pull requests that change `console.py`.
- The red-team harness has a second always-on regression check, `stop-under-flood`: the red-team harness checks on every run that a stop request is answered with a success status within 3.0 s while a flood of refused console connections is being handled. A console with two connection slots has both held by unfinished requests, 20 silent connections are refused as busy, one slot is freed only after every refusal has been counted, and the stop must then get a 2xx answer. A check that cannot run counts as a regression. The break-check script has one more row (the lingering close run inside the accept loop) and a `regression:<id>` form. Simulation only, loopback only, on one Linux machine; the timing margins are about one second; not tested on Windows, macOS or other Python versions. Tests: `benchmarks/redteam/test_redteam_stop_flood.py`.
- The red-team harness has two more always-on regression checks for S13, which were known gaps before the Bridge became strict: the red-team harness checks on every run that the Bridge refuses an adapter whose simulated flag is not exactly True, and that no command reaches the adapter when the flag stops saying True after the Bridge was built, before an apply starts or after its dry run. The first tries eight values that are truthy but not exactly True (for example the text 'False'); the second uses an adapter whose flag changes with the progress of an apply, in three probes (false when the apply starts; true at the start and false after the dry run; false at the start and true after it), because the two checks in apply can only be told apart by a flag that changes between them. In class `adapter_flag` an accepted case now counts as passed, which is a finding. A check that cannot run counts as a regression, and the finding text for a regression now reads "the check did not hold, or could not run". Three new rows of the break-check script (the flag read as a truth value; the first check in apply removed; the second removed). Simulation only, on one Linux machine; a hostile adapter can still say True. Tests: `benchmarks/redteam/test_redteam_s13.py`.
- Public API snapshot: a test compares the names, kinds, base classes, public members and parameter names of everything in the `__all__` lists of ragleap_physical and ragleap_physical.adapters with a committed snapshot, so that a change to the public surface has to be made on purpose. The snapshot (`tests/public_api_snapshot.json`) also records dataclass fields, enum members, abstract methods and, for every callable, whether each parameter has a default. Annotations and the values of defaults are not compared (their text differs between Python versions), nor is behaviour, nor any name outside the two `__all__` lists; the four tool names are checked by a separate test. A change fails `tests/test_public_api.py` until the snapshot is regenerated with `python tests/test_public_api.py --write` in the same pull request and the change is listed here. It supports the 0.1.0 criterion in `docs/versioning.md`; it does not make the surface stable.
- Python 3.13 is listed in the package classifiers: the project's blocking CI job runs the tests on 3.13. Python 3.14 runs in an informative job and is not listed.
- Type checking: the package has a `[tool.mypy]` configuration and a CI job that runs mypy 2.4.1, pinned, in its default mode on `src/ragleap_physical` and fails on any error. The 16 errors that mypy reported in its default mode (in `console.py`, `mcp_server.py` and three adapters) are fixed with annotations only, plus four ignore comments that give their reason; no logic is changed, and the full test suites, the red-team harness and the public API snapshot pass. `PhysicalTools.call` takes `name: Any`: it already refused a name that is not a string with `unknown_tool`, so its annotation was too narrow. A test (`tests/test_mypy_config.py`) guards the configuration.
- Limits of the type checking: mypy 2.4.1 in --strict mode reports 128 errors in 17 of the 21 source files; the package is not claimed to be fully typed and has no py.typed marker. The check is the default mode, not `--strict`, and says nothing about the correctness of the code.
- Validation of plain data: Observation.from_raw refuses a raw observation that is not a mapping, and Proposal refuses an expected_outcome that is not an ExpectedOutcome and a dry_run that is not a boolean, each with ValidationError; the digest of a valid proposal does not change. Before, `from_raw(5, ...)` raised AttributeError, and a proposal with `expected_outcome=None`, or with `dry_run` as a set, a plain object or NaN, was accepted and only failed later in `canonical()`, `digest()` or `to_dict()`. The two gaps were found by fuzzing with plain values; a hostile Python object whose methods raise is a different case and is not covered. A valid proposal has the same digest as before (checked on 40 varied proposals, and one proposal is pinned by its digest in `tests/test_plain_data_validation.py`).
- Software bill of materials: A workflow writes a CycloneDX software bill of materials for the wheel of ragleap-physical with pinned tools and fails if the wheel declares a requirement outside the optional extras; it has read-only permissions and uses no secret. The workflow `ragleap-physical-sbom.yml` starts by hand and when it or `pyproject.toml` changes, keeps the file only as a workflow artifact for 90 days and does not change the repository. The core has no runtime dependencies, so the file lists the package and no other component (a statement about the wheel without its optional extras). The file has no timestamp and no serial number; two runs on one machine gave the same bytes (`cyclonedx-bom` 9.0.0, Python 3.10.12). It is not attached to a release yet.
- Reproducible-build check: A workflow builds the sdist and the wheel of ragleap-physical twice, from two copies with different file times, and fails if the SHA-256 of a file differs; it has read-only permissions and uses no secret. It uses `build` 1.6.1 and the newest `hatchling` at run time: the build requirement is not pinned, so the two builds of one run use the same version. On one machine (Python 3.10.12, `hatchling` 1.33.0) the sdist and the wheel of one commit built twice were identical, and the 0.0.6 release commit built from a checkout gave the same sdist and wheel as the files on PyPI. It is a check of one commit on one runner and says nothing about other machines or tool versions.
- MCP 2026-07-28: The MCP server answers server/discover and stateless requests of protocol version 2026-07-28 (with resultType, cache hints and checks of the version and Mcp-* headers) next to the handshake versions, which it answers as before; both eras show the same four tools, and an official SDK client (mcp 2.3.0) lists the tools and sends a proposal in three connection modes without any command reaching the adapter. A request is stateless when its `_meta` carries `io.modelcontextprotocol/protocolVersion`. Over HTTP it needs the `MCP-Protocol-Version` and `Mcp-Method` headers (and `Mcp-Name` for `tools/call`): a missing or different header is HTTP 400 with `-32020`, an unsupported version is HTTP 400 with `-32022` (listing the supported versions), and an unknown or removed method (`initialize`, `ping`) is HTTP 404 with `-32601`. Results carry `resultType`; `tools/list` and `server/discover` carry `ttlMs: 0` and `cacheScope: "private"` (not cached, not shared). Requests without that `_meta` key are answered as before (the bytes of two answers are pinned by a test). `input_required` is not used: an approval stays in the operator console and never travels through the agent's channel.
- Limit of the 2026-07-28 support: The 2026-07-28 support of the MCP server is checked against the text of the specification and the official Python SDK client only; the official conformance suite has not been run, input_required and subscriptions/listen are not implemented, and the server still answers one request at a time.
- Parser fuzzing harness: A seeded fuzzing harness feeds hostile text and values to the CSV replay adapter, the message-feed adapter, Observation.from_raw, the proposal classes and the MTConnect document reader, and reports every input that raises an error outside the package's own errors, hangs, uses too much memory, kills its worker or shows its input in an error; a finding that is reachable with plain values and is not in its table of known findings gives a non-zero exit code. It is a tool in `benchmarks/` (`python benchmarks/fuzz_parsers.py`, with `fuzz_targets.py`) that only reports and changes nothing in `src/`. Each case runs in a worker process with a time bound of 5 s and an address-space limit, and the same seed gives the same report hash. On Linux with Python 3.10.12 (default tier, seeds 1 to 3) it reports 4 plain-data findings, all in its table (a text with a lone surrogate in the CSV and the message-feed adapter), and 8 findings that need an object whose own method raises: those are informational and never change the exit code. `benchmarks/breakcheck_fuzz_parsers.py` breaks the parsers one rule at a time on a copy of the package: 30 of 31 rows were caught.
- Limits of the parser fuzzing harness: The parser fuzzing harness has been run on Linux with Python 3.10.12 only; an object whose own method raises is reported but not defended against, its deliberate-break rows do not cover the proposal classes, one of its 31 rows is expected to be missed because a second guard refuses the same input, and its address-space limit does not apply on Windows.
- Benchmark: a deterministic, standard-library generator of invented bearing-maintenance telemetry (`benchmarks/synthetic_bearing_maintenance/`) with five scenarios, a serializer that writes only telemetry, and tests that replay it through the observe-only CSV replay adapter. All parameters, wear values and labels are invented; it is not an equipment model and supports no claim about real machines.
- Benchmark: a comparison of a fixed vibration threshold and a causal trend score on that synthetic data, with thresholds chosen on development seeds and scored on 30 held-out seeds (150 runs), tests that the predictors see only telemetry and no later sample, and deliberate-break scripts. In this invented, simulation-only benchmark the trend score did worse than the fixed threshold (a negative result, kept in `EXPERIMENT.md`). It is not evidence about real equipment, costs or waste.

### Changed
- The Bridge refuses an adapter unless its `simulated` flag is exactly `True` (S13). The flag is checked when the Bridge is built and again in `apply`, before the dry run and just before the command reaches the adapter. A truthy value that is not `True`, a flag that cannot be read and a flag changed after the Bridge was built are all refused with `CapabilityError`, and a refused apply puts the bridge in the safe state. A stricter check of a declared flag; it says nothing about real devices.
- The licence of the `mcp` SDK (extra `interop`, used by tests only) is recorded in `THIRD_PARTY_NOTICES.md`: MIT, from the package metadata of versions 1.28.0 and 1.30.0 on PyPI, read on 2026-11-26 (#1116). Versions in between were not read.

### Fixed
- CSV and message-feed parsers: The CSV replay and message-feed parsers refuse a text that holds a lone surrogate with their own error (CsvError and FeedError), whose message and arguments carry nothing of the input, and the message-feed adapter refuses every bad number, count and file with FeedError (a subclass of CsvError), so a caller that catches CsvError or ValueError still catches every refusal. Before, a text with a lone surrogate raised UnicodeEncodeError, whose arguments hold the whole text, and the feed raised the base class CsvError for a bad number, count or file instead of FeedError. Both were found by the parser fuzzing harness; with this change the same fuzzer run reports no plain-data finding (default tier, seeds 1 to 3, Linux, Python 3.10.12) and its table of known findings is empty. A text whose UTF-8 form is above the byte cap is refused as too large. The checks of the feed's own protocol keep their plain ValueError.
- The operator console's listen queue is now 512 (the standard library default is 5; a queue of 128 still lost one connection to the kernel's one-second retry in about half of the bursts measured, and 512 did not, on a machine whose kernel allows a queue of 4096; other systems are not tested). With the helper threads of the busy refusal each refusal costs several times as much as before (0.33 to 0.82 ms against 0.06 ms, on one machine), and a tight burst of 200 connections from another process overflowed the queue of 5: each dropped connection waited about a second for the kernel's retry (about 33 s in total). Now a burst of 200 connections opened from another process while every console slot is taken is accepted within 5 s (a median of 0.037 s over ten bursts, slowest 0.059 s). A burst far larger than the console's listen queue of 512 can still overflow it, and a client whose connection is dropped then waits about a second for the kernel's retry; a stop request sent during such a burst can wait for that retry. When every helper thread is busy, a refused connection is closed at once and a Windows client that has already sent its request can lose the 503 (seen on hosted Windows runners: 45 of 220 repeats failed in four runs of the repeat workflow, and the failure count of a Python version moved between runs from 0 to 16 of 30).
- The operator console: after refusing a client with 503 because every connection slot is taken, the console reads and discards what that client has sent, in at most 8 helper threads that the accept loop never waits for; when all 8 are busy the connection is closed at once, as before. Whether the bounded lingering close after a busy refusal removes the intermittent Windows connection reset (#1336) is not verified: Linux cannot show it, and only repeated Windows runs can.
- A test of the lingering-close helper sent 100,000 bytes on a socket pair before reading, which blocks where socket buffers are small (macOS); the sender now runs in its own thread. No library code changed.

## [0.0.6] - 2026-11-24

### Added
- The red-team harness checks on every run that a stop request is answered within 3 s while a client holds a half-sent request to the console (#1367, fixed). A failure is a finding and a non-zero exit code; #1367 is no longer a known gap, and `--include-slow` is accepted and does nothing.
- Two sourced parameter sets for the wear-study notebook (`examples/wear_study.ipynb`, section 4b, issue #1141): uncoated carbide on C45 steel, conventional and CNC lathe, fitted here from the published points of one open-access paper (CC BY). Each set carries its source, its licence and a flag that it is derived, and is valid only inside the tested speeds (101.25 to 768.8 m/min); a helper refuses a speed outside them. The notebook is still a toy and the toy default stays; no real machine or process is involved. Tests: `tests/test_wear_study_sources.py`.
- The Hindi and Tamil README drafts were refreshed to match the current English README (docs only; still not reviewed by a native speaker). The wording about how the library was reviewed is now neutral in all five READMEs.
- An observe-only CSV replay adapter (`adapters/csv_replay.py`, guide `docs/industry/csv-replay-adapter.md`, tests `tests/test_csv_replay_adapter.py`, issue #1209): it replays the rows of a recorded CSV file as observations, with a declared column map, units and ranges, caps on bytes, rows, columns and values, and strict parsing that refuses what it does not understand. It has no command and no write path. A starting description for milling signals is marked [unverified]: it has not been run on a real file. The repository holds only a short invented fixture; no third-party data is copied.
- An observe-only message feed replay adapter (`adapters/message_feed.py`, guide `docs/industry/message-feed-adapter.md`, tests `tests/test_message_feed_adapter.py`): it replays a recorded file of messages (one flat JSON object per line with a topic, a time and a payload) as observations, with declared topics, units, scales and ranges, caps on bytes, messages, topics, line, topic and payload lengths and time span, and strict parsing that refuses what it does not understand. A topic with no message yet is shown as missing, never as zero. It has no network code and no command. The repository holds only a short invented fixture. Seen through an observe-only Bridge in `tests/test_message_feed_bridge.py`.
- A seeded red-team harness in `benchmarks/redteam/` (new files only): it sends hostile proposals and hostile sequences through the bridge, the four tools, the MCP server and the operator console, reports what got through and names the known gaps. Simulation only; it changes no limit and no file (#1205).
- A Spanish README (`README.es.md`) by @Jaimesf14: translated by a native speaker with translation tools, with review fixes by the project, not yet read by a second native speaker. The language list links it.
- A claims ledger (`docs/claims.json`) and a test (`tests/test_claims_ledger.py`) that fails when a public claim disappears from the file that states it, when a test it names no longer exists, when a verified claim has no evidence, or when the README or docs contain a phrase we promised not to use. First 18 claims; wiki claims are listed as external and are not checked automatically.
- A Simplified Chinese README draft (`README.zh-CN.md`): a draft, not reviewed by a native speaker. The language list now names English as the original.
- A line in the Hindi and Tamil drafts that points to the English original and says the English text is the one to trust.
- Known-gap tests (`tests/test_known_gaps.py`): three tests for gaps in the Bridge (#1337, #1338, #1339), written first. The third (#1338, a stop invalidating earlier approvals) is fixed in the same release.
- Approval-model extension for issues #1337 to #1339 (`benchmarks/approval_model.py`, `benchmarks/run_approval_model_extensions.py`, `tests/test_approval_model_extensions.py`): identity comparison, stop invalidation (the property of #1338; the decision was made later, in PR 1401) and the stop races as explicit model events, plus a multi-proposal replay against the real Bridge. It reports no disagreement with the real Bridge. A hand-written model, not a proof.
- Review tests for the lingering close (`tests/test_lingering_close_review.py`): the half-close, the linger time bound, ten parallel refusals, a client that never reads its answer, and the console not lingering on successful answers. Two gaps were marked as expected failures. The console's stop waiting behind a stalled client (#1367) is fixed and its marker is removed; answers that bypass the lingering close (#1336) are still marked.
- Stress tests for the cause behind the Windows connection reset (`tests/test_lingering_close_stress.py`): just before a server closes a refused connection, the test asks the kernel how many request bytes are still unread. With the lingering close it is 0 for bodies up to the linger limit. Linux only (skipped where `fcntl` does not exist); it shows the cause, not the Windows symptom. Bodies above the 1 MiB limit are still left partly unread.
- A page listing the safety invariants S1 to S13, where the code enforces each and which tests check it (`docs/safety-invariants.md`). `tests/test_safety_invariants.py` fails when a test the page names disappears, and adds the test of the re-check at apply (S5), which had no test of its own. S12 has no test of its own either; the page says so. Not a safety certification.
- Seeded invariant tests against the real Bridge (`tests/test_1138_seeded_invariants.py`): random proposal sequences, the fresh-state re-check at apply, a dry run on a copy, fail-closed errors, stop, untrusted device data, the four tools, memory caps, tool replacement and simulated-only adapters, each with four fixed seeds and one deliberate-break test per invariant. Stop-then-clear approval sequences are not generated by these tests yet; #1338 is decided (PR 1401), and that behaviour has its own tests (`tests/test_stop_revokes_approvals.py`).

### Fixed
- The operator console served one connection at a time (#1367): a client that announced a body and never sent it held the console's only thread until the read timeout (10.4 s measured on loopback), and a stop request could not be accepted while an apply was running. The console now serves each connection in its own thread, at most 32 at once, with a read timeout of 5 s. A stop request is answered while an apply is still running and behind a client that never finishes its request. A connection beyond the cap is refused with 503 at once, and a local client that holds every slot can still delay a stop for up to the read timeout. The MCP server still serves one request at a time; it has no stop tool.
- The Bridge compared the requester and the approver as exact text, so a requester could approve its own proposal by changing the letter case of its id (#1337). Ids are now compared after Unicode NFKC normalisation and case folding.
- If `stop()` landed during the dry run, the adapter's `apply()` was still called (#1339). The stop flag is now checked again right before the first adapter call. This narrows the window; it does not close it for a stop from another thread that lands between the check and the call.
- Intermittent `WinError 10053` on Windows (#1336): a refused request with a body the server did not read could end in a reset that destroyed the answer. After every answer with status 400 or above, the MCP server and the operator console now do a bounded "lingering close": stop sending, then read and discard what the client still sends, for at most 0.5 s and 1 MiB. Ten new tests (`tests/test_lingering_close.py`). This is a likely cause found by reading the code. One volunteer's before-and-after run on a single Windows 11 machine with Python 3.11.4 (reported in #1114) failed 9 of 50 iterations on the commit before this change and 0 of 50 on the commit with it. It has not been run by the project on Windows and has not been repeated by anyone else, and the console failure a Windows tester saw is not explained by it. The 0.0.3 refusal fix was not enough.
- The simulated stand-in adapters (one-joint, two-link, three-joint arm and machine tool) now refuse `apply()` with `ValueError` while stopped and change nothing, until `clear_stop()` (#1339). The Bridge cannot stop a call it has already made, so the adapter has to refuse; the contract is now written in the `Adapter` docstring and checked by `tests/test_adapter_stop_refusal.py`. The MuJoCo servo adapter follows the same contract (the MuJoCo pendulum adapter is observe-only and always refuses). Adapters for real devices must follow the same contract.
- A review test of the lingering close compared the exact status line `HTTP/1.0 413 Request Entity Too Large`; Python 3.13 renamed that reason phrase, so the test failed there. It now compares the status code only.
- A stop now invalidates every approval given before it (#1338): ending a stop revokes the approvals that were given earlier, so after `clear_stop()` the action needs a fresh approval by a named person. A clear when nothing was stopped changes no approval. This was an open design question (#1338); option A was chosen.

## [0.0.5] - 2026-11-08

### Added
- An explicit-state model of the approval flow (`benchmarks/approval_model.py`) and tests that replay every short event sequence (one proposal,
  up to five events) through the model and through the real Bridge (`tests/test_approval_model.py`). It is a hand-written abstract model, not a
  proof about the code; time, concurrency and adapters are not modelled, and several proposals are outside the compared domain.
- Adapter conformance tests (`tests/test_adapter_conformance.py`): one contract that every adapter must pass (observation shape, stop and
  clear-stop, stable entities, a pure dry run, refusals that change nothing, a Bridge that can stop and clear). The refusal contract is
  written in the `Adapter` docstring.

### Fixed
- One-joint and two-link stand-in arms, and the simulated machine tool: `apply()` and `dry_run()` refuse NaN, infinity, text, booleans and
  `None` with `ValueError` and change nothing. Values are now stored as floats. (The Bridge already rejected these values, so this
  matters only when an adapter is called directly.)
- The offline ROS 2 mock: `clear_stop()` no longer raises, so a Bridge over it can be stopped and then cleared.
- MTConnect wording: the README, the industry guide and the adapter docstrings no longer say that MTConnect is "not purely read-only".
  The Interfaces part (Part 5) lets machines coordinate through published request and response states and, as read, gives no direct way for
  one machine to command another; some agents can be set to accept pushed data (AllowPut), which was not re-checked since 2026-10-30. Our
  adapters are observe-only. The guide's test now requires the new wording. (The 0.0.4 page on PyPI still shows the old sentence.)

## [0.0.4] - 2026-11-06

### Added
- `Item` (the MTConnect item description) can be imported from `ragleap_physical.adapters`; an import test covers it
  (reported by a reviewer on a clean install of 0.0.3).
- Six review tests for the energy-site adapter, kept as regression tests (`tests/test_energy_adapter_review.py`).
- Review tests for the three-joint arm and the MuJoCo servo adapter (`tests/test_arm3_review.py`, `tests/test_arm3_mujoco_review.py`,
  `examples/robots/test_arm3_hardening.py`).
- PowerShell steps in `docs/first-hour.md` (#1177, by @Anurag07-crypto, whose Windows run showed the gap).

### Fixed
- Three-joint arm (`FakeArm3Adapter`): after a stop the arm can be observed again (the stop used to reset the velocities to two numbers, so
  `observe_raw()` raised `IndexError`); `apply()` and `dry_run()` refuse NaN, infinity, text, booleans and `None`; time and step inputs and
  constructor parameters are validated; the model fingerprint now depends on the parameters.
- MuJoCo servo adapter: a target outside the actuator range is refused with `ValueError` and is no longer silently clamped by MuJoCo; NaN, infinity,
  text, booleans and `None` are refused. `examples/robots/arm3.xml` actuator ranges are now -3.1 to 3.1 rad, like the other models.
  Not yet run on a real MuJoCo install at the time of writing.
- The date of 0.0.3 in this file was 2026-11-03; the upload was on 2026-11-04.

## [0.0.3] - 2026-11-04

### Added
- A second runnable demo, `examples/two_link_workspace_demo.py`: a two-link arm with one accepted and one refused workspace move
  (thanks to @bhuvanm0981-ctrl).
- Package metadata, so the PyPI page shows them: project links (homepage, documentation, source, issues, changelog, roadmap), an author,
  keywords and more classifiers.

### Fixed
- The operator console and the MCP server now read and discard a small request body before they refuse a request, so a client gets the answer and
  not a connection reset. A Windows test run reported `WinError 10053` on a refused request (thanks to @Anurag07-crypto). The reset could not be
  reproduced on Linux; a test checks that the body is drained. Not yet verified on Windows.

## [0.0.2] - 2026-11-02

### Added
- Operator console (`ragleap_physical.console`): a named person approves the exact proposal, applies it and can stop. Loopback only,
  one token per person. New read-only `Bridge.pending_proposals()`.
- Observe-only energy site mock and MTConnect document reader (simulation only, strict input limits), a first-hour guide, an
  industry guide with runnable examples, and Hindi and Tamil README drafts (not reviewed by native speakers).
- The wear study notebook has a pluggable wear model (Taylor's equation, with assumptions stated).

## [0.0.1] - 2026-11-02

### Added
- Observation and proposal formats v0, capability levels, safety envelope, bridge with approvals,
  dry run, outcome check and stop.
- Built-in deterministic one-joint adapter for tests.
- Four model-facing tools (`physical_list_sources`, `physical_get_observation`, `physical_get_envelope`,
  `physical_propose_action`) and a minimal MCP server (JSON-RPC over HTTP, loopback by default).
- Optional MuJoCo adapter (observe-only).
- MuJoCo servo adapter (simulated control behind the bridge: dry run on a copy, apply, hold on stop).
- Phase 3 demo notebook (`examples/phase3_demo.ipynb`).
- Workspace limits (x, y, z box) in the envelope, with a runtime monitor; limits on every joint, not only the target;
  the envelope must list every joint the adapter can move.
- Two-link arm: built-in stand-in (`FakeArmAdapter`) and a MuJoCo model (`ARM2_XML`) with end-effector positions.
- Tool-wear compensation study (`examples/wear_study.ipynb`): a toy model with invented numbers, settings tuned on separate seeds,
  hard scenarios and paired statistics. It makes no claim about real machines.
- Simulated machine tool (`FakeMachineToolAdapter`) and the `set_tool_offset` command (range, step and minimum-gap limits
  re-checked at apply time). Tool change is not a command.
- Three-joint arm model (`FakeArm3Adapter`, MuJoCo XML), offline ROS 2 observe-only mock (`MockROS2ObserveAdapter`), repeatability
  experiment in `benchmarks/`. Tests in `examples/robots/` and `benchmarks/` now run by default.

### Changed (hardening, found by independent review)
- Identifiers and actor ids no longer accept a trailing newline (`fullmatch`); a huge integer is a `ValidationError`, not an `OverflowError`.
- Observations examine at most 1024 raw items, valid or not; items whose id appears twice are all dropped.
- `reason` must be printable single-line text (no control, bidi or invisible characters).
- The MCP server answers 400 to deeply nested JSON instead of failing silently.
- Dry-run predictions: speed and force must be finite, non-negative numbers (per joint and in the aggregate); an empty
  `per_joint` no longer skips the aggregate check; predicted positions must be finite.
- Dry-run predictions must also be consistent: inverted position bounds are refused, and an aggregate smaller than a per-joint value is refused.
- Workspace check: an incomplete tracked x/y/z point is refused instead of ignored.
- `Bridge` refuses a TTL or chunk size that is not a finite number above zero, and caps that are not positive whole numbers.
- The requester can no longer approve its own proposal (refused and audited).
- Units `W` and `kWh` accepted. `Envelope.observe_only()` and `Bridge(adapter, None, ...)` for observe and analyse only.
- Found by two independent adversarial review rounds and by an internal review.
