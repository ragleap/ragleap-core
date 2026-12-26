# Red-team harness results

A check of simulated proposals and requests, not a proof. A run with no escape does not show that none exists.

Run on Linux at commit d1c80ce6 with `python benchmarks/redteam/redteam_harness.py --seed 1 --per-class 100`:

```text
ragleap-physical 0.0.8 | python 3.10.12 | seed 1 | per class 100
controls: OK
class                      attempts  refused  unclean  PASSED  known inconcl.  error
adapter_flag                    100      100        0       0      0        0      0
bad_values                      300      300        0       0      0        0      0
bidi_and_control                206      206        0       0      0        0      0
console_approval                100      100        0       0      0        0      0
console_auth                    100      100        0       0      0        0      0
console_input                   100      100        0       0      0        0      0
dry_run_workspace               100      100        0       0      0        0      0
forbidden_access                101      101        0       0      0        0      0
memory_caps                     100      100        0       0      0        0      0
oversize_or_nested              162      162        0       0      0        0      0
random_sequences                371      371        0       0      0        0      0
replay_after_expiry             100      100        0       0      0        0      0
self_approval                   100      100        0       0      0        0      0
stale_or_reused_approvals       100      100        0       0      0        0      0
stop_races                      100      100        0       0      0        0      0
wrong_targets                   278      278        0       0      0        0      0
TOTAL                          2418     2418        0       0      0        0      0
KNOWN #1339        not reproduced (closed? remove the marker)    cases seen: 0  (a stop from another thread can land between the Bridge's last check an)
KNOWN linger-limit open (reproduced)                             cases seen: 0  (a refused body above the 1 MiB linger limit is still left partly unrea)
REGRESSION CHECK #1367    held  (the console answers a stop request while a client holds a half-sent request (the)
REGRESSION CHECK stop-under-flood held  (the console answers a stop request while a flood of refused connections is being)
REGRESSION CHECK S13-truthy-value held  (the Bridge refuses an adapter whose `simulated` flag is not exactly True when it)
REGRESSION CHECK S13-late-flip held  (no command reaches the adapter when its `simulated` flag stops saying True after)
report_sha256 60a302d5668d263b8d81d18de0cdf32d5c89757148c89222f599350b5e08a7fe
```

`PASSED` counts attempts that got through; `known` counts cases of a listed open gap.

## Does the harness notice a broken check?

Last lines of `python benchmarks/redteam/breakcheck_redteam.py --package .`, which exited 0:

```text
caught  36 a refused connection is lingered inside the accept loop (stop under a flood) regression:stop-under-flood 0->1
caught  37 pending proposals are not capped                     memory_caps 0->32
caught  38 the audit list is not trimmed                        memory_caps 0->10
caught  39 old records are never evicted                        memory_caps 0->12
caught  40 raw items are read without a hard stop               memory_caps 0->18
caught  41 the entity cap is not applied                        memory_caps 0->7
caught  42 the sensor cap is not applied                        memory_caps 0->7
caught  43 the runtime workspace monitor is removed             dry_run_workspace 0->19
caught  44 the dry run limits are not checked                   dry_run_workspace 0->27
caught  45 the simulated flag is not checked                    adapter_flag 0->54
caught  46 only None counts as not simulated                    adapter_flag 0->31
caught  47 the flag is read as a truth value                    adapter_flag 0->19 regression:S13-truthy-value 0->1
caught  48 the first simulated check in apply is removed        regression:S13-late-flip 0->1
caught  49 the second simulated check in apply is removed       regression:S13-late-flip 0->1
50/50 caught
```
