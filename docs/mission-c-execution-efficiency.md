# Mission C — execution efficiency mini-spec and evidence

This is one incremental **framework-development** mini-spec for the approved
Mission C slice in [#67](https://github.com/Edulynch/OpenCode-EvoSpec/issues/67)
and [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72), not a new
numbered product Feature or consumer/runtime initialization. Owner-native
dogfooding in [#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68)
remains a separate gate.

## Objective and boundaries

Reduce only redundant composed-work guidance and one repeated in-process
projection. Preserve Core authority, exact revision checks, current evidence,
explicit human intent, separate accept/close writes, and the adapter's existing
permission, status, and input-snapshot boundaries.

No adapter/plugin implementation, receipt semantics, A/B or legacy workflow,
schema, dependency, persistent cache, or telemetry changes are part of this
slice. The packaged resource sources remain under `evospec/resources/`; no
installed `.opencode/` files or consumer `.evospec/` state are edited.

## C1 — pre-change synthetic baseline

Baseline was captured before tracked edits at `9db2f862714310919ab8028c070f4016c4456cd0`
on `feat/c-execution-efficiency`. The existing untracked `uv.lock` was
preserved. Environment: Python 3.12.10, Bun 1.4.2, Node v26.13.0, Windows.
These are actual observations from deterministic synthetic fixtures at that
baseline SHA, not measurements of a live OpenCode session or production use.

| Probe boundary | RPCs / checks | Other observations | Instrumented wall time |
| --- | --- | --- | --- |
| Existing mocked verification route, `test_composed_plugin_binds_verification_to_task_and_core_input_snapshots` | 6 mocked RPCs; 2 snapshots; 1 simulated permission assertion; 1 mock check | `status,status,input_snapshot,status,input_snapshot,verify` | 7.78 ms |
| Historical H7 stale-recovery sequence appended after the existing A/B/C fixture history | 30 RPCs; 2 verifies; 4 `input_snapshot`; 3 accepts; 3 closes (including stale F1 close); 2 Node processes | 53 repository snapshots / 106 scans; 25 `_project`; 834 `continuity_current_checks`; 847 Task-status; 275 eligibility; 123 objective-coverage calls; 7,617 request / 2,850,949 response bytes | 22.072 s |
| Whole existing instrumented A/B/C fixture including H7 | 244 RPCs; 48 `input_snapshot`; 27 Node processes; 94 simulated permission assertions | 400 repository snapshots / 800 scans; 190 `_project`; 3,789 current-check; 4,212 Task-status; 1,246 eligibility; 365 objective-coverage calls; 63,856 request / 14,913,477 response bytes | 157.555 s |

These are single instrumented runs, not uninstrumented runtime claims. The
profiler wrapped only spawned `evospec.agent_protocol` processes, counted raw
stdin/stdout bytes and selected Python calls, and added overhead. Permission
counts are simulated fixture assertions, not observed OpenCode dialogs. The
fixture used no model prompt or inference; no token count or native-host result
was emitted. In the historical H7 sequence, F1 was accepted, F2 accepted and
closed, the old F1 close was rejected as stale, status recovery led to an
explicit F1 reacceptance and close. F2 close returned successfully, but its
printed status was captured before close and is not evidence of post-close
status. This baseline stimulus is distinct from the later matched candidate
strategy control below; do not subtract the aggregate fixture totals.

The mocked verification route is unchanged by this slice: adapter sources were
not edited, and the same mocked regression still exercises the two distinct
Core snapshots and the permission boundary.

## C2 — accept then close from the returned current projection

For an explicit user close request, first inspect current status and ensure
objective blockers and current evidence permit acceptance. Record the reasoned
`accept` as a distinct explicit Core write. If it succeeds with a complete
current projection for the same session, root, Feature/mandate scope and
revision, use that response's exact Feature ID, `CURRENT` acceptance ID and
revision for the immediately following `close`. Do not insert a redundant
status call or mutation. Core still enforces compare-and-swap, evidence/input
freshness and acceptance adjacency; close remains a separate permissioned
write. Acceptance alone never closes a Feature or another Feature.

On `ACCEPTANCE_STALE`, error, incomplete/unknown projection, changed session,
root, scope or authority, stop and refresh status or use supported recovery.
Renew acceptance only as a new explicit write if the user's close intent still
applies and refreshed current evidence permits it. Do not rerun verification
unless Core reports evidence missing or stale, and never auto-renew or replay
the failed close.

## C3 — bounded use of successful composed projections

Only in composed mode, a complete successful returned Core projection may
guide the immediately following operation while session, root, exact
Feature/mandate scope and revision remain current, with no interposed mutation
or known document/input/authority drift. Use its exact IDs and revision;
Core's compare-and-swap remains authoritative. Errors, incomplete projections,
unknown outcomes, stale revisions and changed identity/scope fail closed to
fresh `status` or supported recovery. An explicit status request always reads
status. The legacy workflow retains its existing context reload rules.

## C4 — one-view current-check reuse

`_project` already computes the global `current_checks` for a Feature and uses
them to render the criterion projection. It now passes that exact result to
`continuity_close_blockers` as private optional `_current_checks`. The default
path still computes checks normally; accept/close mutation paths are unchanged.
There is no cache across projections. Task status and objective coverage retain
their Task-filtered check calculations: filtering by Task before resolving the
latest receipt is not interchangeable with the global projection. Equal
recorded-revision ambiguity remains rejected by existing persistence
validation.

The focused matched control calls `status` twice on the same two-Task,
shared-criterion state, once with reuse and once with reuse disabled in memory.
The entire projections and blocker lists are equal; the control performs
exactly one additional current-check derivation for the one Feature view.
Task 1 remains `COMPLETED` from its own passing receipt while the newer failed
Task 2 receipt makes the global criterion blocker and Task 2 `REPORTED`.
This demonstrates the narrow benefit without changing Task-scoped semantics.
The reported 7/8 counts are calls intercepted at the patched
`evospec.lifecycle.continuity_current_checks` symbol only; calls through
imported aliases are not counted. They are not totals of every invocation of
that function. The report labels this instrumentation boundary.

## C5 — regression coverage and executed checks

Focused regressions cover:

- Sequential F1/F2 acceptance and close; immediate accept-to-close operation
  adjacency; F1's old acceptance fails with `ACCEPTANCE_STALE` after F2 work;
  fresh status recovery permits a distinct F1 acceptance and close without
  another verification; exactly two checks/attempts and two explicit closures.
- Acceptance does not implicitly close its Feature; existing uncovered-Increment
  regression continues to show blocked work cannot be accepted or closed.
- Global blocker equivalence and shared-criterion Task-filter behavior, while
  existing duplicate-check-revision validation retains ambiguity rejection.
- Packaged guidance changes, explicit-status behavior, unchanged legacy reload
  guidance, and the real Core/plugin accept/close route without an intervening
  adapter RPC.

Executed on the environment above with test temp isolated under
`C:\Users\eduma\AppData\Local\Temp\opencode`:

```text
python -m unittest -v tests.test_continuity.ContinuityTests.test_project_reuses_global_checks_without_changing_task_scoped_checks tests.test_continuity.ContinuityTests.test_sequential_feature_acceptance_close_and_stale_recovery tests.test_continuity.ContinuityTests.test_explicit_acceptance_closes_with_either_mandate_close_intent tests.test_continuity.ContinuityTests.test_uncovered_agreed_increment_blocks_acceptance_and_close_until_resolved
PASS — 4 tests

python -m unittest -v tests.test_continuity.ContinuityTests.test_latest_check_revision_wins_when_history_is_reordered tests.test_continuity.ContinuityTests.test_duplicate_check_recorded_revisions_are_rejected tests.test_continuity.ContinuityTests.test_acceptance_is_explicit_for_no_mandate_and_stales_after_new_evidence
PASS — 3 tests

python -m unittest -v tests.test_opencode_integration.OpenCodeIntegrationTests.test_natural_recovery_uses_read_only_context_without_extra_user_commands tests.test_opencode_integration.OpenCodeIntegrationTests.test_context_hook_is_generic_and_packaged_guides_route_after_canonical_context
PASS — 2 tests

python -m unittest -v tests.test_opencode_integration.OpenCodeIntegrationTests.test_composed_plugin_binds_verification_to_task_and_core_input_snapshots
PASS — 1 test; the baseline's 6-RPC / 2-snapshot / 1 simulated-permission / 1-check route remains asserted

python -m unittest -v tests.test_opencode_integration.OpenCodeIntegrationTests.test_composed_all_plugin_executes_one_mandate_through_protocol_and_core
PASS — 1 test; earlier uninstrumented run 83.604 s; 78 simulated permission.assert calls
```

The last test is deterministic Core/plugin fixture evidence, not a native
OpenCode session or user-approval observation. The full suite was not run.
Nox independently ran the focused regressions and reproducible measurement on
the candidate; all assigned command exits were 0 and tracked source was
unchanged. #68 real dogfooding remains future work outside this local validation.
Vera reviewed the candidate and reported no implementation defect.

## C6 — reproducible measurements and current evidence

The test-only driver runs one explicitly requested sequential H7 fixture, the
matched C4 control and the composed Python/Bun fixture from the repository
root. On Windows, the full reproduction command is:

```powershell
$env:EVOSPEC_AC0_TEST_TMPDIR='C:\Users\eduma\AppData\Local\Temp\opencode'; $env:PYTHONDONTWRITEBYTECODE='1'; python -m tests.measure_execution_efficiency; exit $LASTEXITCODE
```

`python tests/measure_execution_efficiency.py` is also supported. The method is
`tests.measure_execution_efficiency.main`; it emits schema
`evospec.execution-efficiency.v1` with a single H7 section named from the
observed `H7_PAIRED_FLOW.flow` marker (`h7_<flow>_fixture`), C4 and
composed-fixture sections. The driver explicitly sets
`EVOSPEC_EXECUTION_EFFICIENCY_FLOW=sequential` for its H7 invocation, so an
inherited `interleaved` value cannot silently change the measured scenario.
It fails rather than publishing a fallback label if the H7 marker is missing,
duplicated/conflicting, malformed, has an unknown flow, or disagrees with the
requested flow. An earlier pre-correction driver run did label an interleaved
stale-recovery flow as sequential; that is historical output, not the current
reporting behavior.

The previously recorded full-driver and Nox measurement runs were completed
before this reporting correction. They remain observations of those fixture
runs, but do not validate the corrected marker parsing; this follow-up does not
rerun the composed fixture.

The separately executed matched H7 candidate control uses the same fixture and
safety oracles in both modes; both focused flow runs passed. The interleaved
mode preserves stale-close rejection, status
recovery, explicit reacceptance and close; sequential mode accepts and closes
F1 before accepting and closing F2. Both passed with both Features closed,
two completed Task attempts/check receipts, acceptance evidence links and
adjacent acceptance/closure revisions asserted. The F1 stale-close negative
case is retained in the interleaved mode.

| Candidate H7 flow | Direct Core calls and counts | Profiled Core derivations | Receipts / outcomes | Instrumented wall |
| --- | --- | --- | --- | --- |
| Interleaved stale recovery | 21: 2 `specify`, 6 `implement`, 4 `input_snapshot`, 2 `verify`, 3 `accept`, 3 `close` attempts, 1 `status` | 44 repository snapshots / 88 scans; 16 `_project`; 188 current-check; 108 Task-status; 37 eligibility; 35 objective-coverage calls | 3 acceptances; 2 closures; stale F1 close rejected; both Features closed | 1.997 s |
| Sequential accept→close per Feature | 18: 2 `specify`, 6 `implement`, 4 `input_snapshot`, 2 `verify`, 2 `accept`, 2 `close`; no status reread | 40 repository snapshots / 80 scans; 14 `_project`; 144 current-check; 87 Task-status; 29 eligibility; 27 objective-coverage calls | 2 acceptances; 2 closures; both Features closed | 1.775 s |

Both flows used 4 `input_snapshot` operations and 2 verification checks.
These paired fixture observations differ in the stale-recovery/reacceptance
path, so the count difference is not an isolated status-call saving. Each is a
single instrumented run, not a latency claim or percentage. Nox's independent
focused paired runs also exited 0 and matched the counts. This is an in-process
direct-Core fixture: no adapter invocation, child verification process,
simulated permission assertion, or protocol bytes are measured.

The matched C4 control reported `projection_equal=true`,
`persistent_state_unchanged=true`, and equal blockers. Its patched-symbol
counter observed 7 calls with reuse versus 8 without; calls through imported
aliases are outside that count. Global status remained `FAILED` and Task-filtered
statuses remained `COMPLETED` / `REPORTED`. This control changes the reuse
calculation in memory only; no production snapshots or authority state were
altered.

The composed candidate fixture was measured separately and **not compared as a
paired C1 before/after**. It reported 214 Core protocol operations, 88 scripted
tool invocations, 25 Node verification processes, 78 simulated permission
assertions and 44 `input_snapshot` operations. Its Core profile counted 347
`repository_input_snapshot` calls and 694 `_scan_once` calls, plus 165
`_project`, 2,723 current-check, 3,365 Task-status, 971 eligibility and 242
objective-coverage calls. The raw Core protocol boundary was 56,239 stdin
bytes and 12,062,528 stdout bytes. Instrumented fixture wall time was 112.210 s
(Python test wall: 112.330 s). These timings include profiling/tee
instrumentation and are not a latency comparison. This composed stimulus is
different from the historical C1 aggregate; do not combine their counts or
infer savings from the totals.

The fixture instruments only its generated Bun runner. For Core requests, the
runner invokes the file-based `--core-worker`, which reads stdin bytes,
executes the unchanged `evospec.agent_protocol` via `runpy`, captures stdout
bytes, and appends one JSONL profile record per Core subprocess. The temporary
profile is outside the repository fixture root so repository-input freshness
checks remain meaningful; unittest cleanup removes it. `sys.setprofile` counts
only the selected snapshot/projection functions. The C4 control disables
`_current_checks` reuse in memory only; it does not overlay or mutate a
baseline checkout.

Run the short paired H7 control separately on Windows. Each command has the
same isolated test temp and asks the fixture to emit per-flow JSON metrics:

```powershell
$env:EVOSPEC_AC0_TEST_TMPDIR='C:\Users\eduma\AppData\Local\Temp\opencode'; $env:PYTHONDONTWRITEBYTECODE='1'; $env:EVOSPEC_EXECUTION_EFFICIENCY_METRICS='1'; $env:EVOSPEC_EXECUTION_EFFICIENCY_FLOW='interleaved'; python -m unittest -v tests.test_continuity.ContinuityTests.test_sequential_feature_acceptance_close_and_stale_recovery; exit $LASTEXITCODE
```

```powershell
$env:EVOSPEC_AC0_TEST_TMPDIR='C:\Users\eduma\AppData\Local\Temp\opencode'; $env:PYTHONDONTWRITEBYTECODE='1'; $env:EVOSPEC_EXECUTION_EFFICIENCY_METRICS='1'; $env:EVOSPEC_EXECUTION_EFFICIENCY_FLOW='sequential'; python -m unittest -v tests.test_continuity.ContinuityTests.test_sequential_feature_acceptance_close_and_stale_recovery; exit $LASTEXITCODE
```

The C4 control is
`python -m unittest -v tests.test_continuity.ContinuityTests.test_project_reuses_global_checks_without_changing_task_scoped_checks`;
the composed route regression is
`python -m unittest -v tests.test_opencode_integration.OpenCodeIntegrationTests.test_composed_plugin_binds_verification_to_task_and_core_input_snapshots`.
Nox's focused regression and both paired-H7 runs passed with exit 0. No local
full suite was run. The earlier overlong inline Windows probe failed to spawn
with OS error 206; it was not executed, and the short file-based commands above
are the supported reproductions.

The plugin's extra internal `status` and snapshot requests were deliberately
not optimized: they bracket distinct permission, execution and revalidation
boundaries, and the measured mock route preserves that wire sequence. A
cross-operation cache was also rejected because session/root/revision,
authority, evidence, repository-input and Task-filter/ambiguity boundaries
invalidate reuse. The only retained reuse is the exact global check projection
within one `_project` view. Broader late refactors, batching, schema changes,
sharing evidence by hash, and persistent or cross-boundary caching were also
discarded: they are unnecessary to this measured scope and could weaken
identity, provenance, freshness, compare-and-swap or failure-recovery
guarantees.

## Publication and CI boundary

The Draft PR links this evidence to [#66](https://github.com/Edulynch/OpenCode-EvoSpec/issues/66),
[#67](https://github.com/Edulynch/OpenCode-EvoSpec/issues/67),
[#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68), and
[#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72); those issues are
not closed by publication. The exact-SHA pull-request trigger for
`.github/workflows/phase4c-validation.yml` runs workflow **Phase 4C validation**:

- `validate` on Ubuntu 22.04 / Python 3.11 and Windows 2022 / Python 3.11.
  The Windows leg installs Chromium and runs the required Windows real-browser
  request-objective tests. The Linux browser step is explicitly a blocked /
  unimplemented warning; Linux browser verification is not a passing gate.
- `native` for `linux-x86_64` and `windows-x86_64` bundle and installer checks.
- `release-candidate` for same-repository pull requests, after `native`.

The Linux and Windows runner-smoke jobs run only for a manual
`workflow_dispatch` with `smoke_only=true`; they are not PR gates and will not
be manually dispatched here. No CI result is available at publication time;
hosted checks remain pending for the published SHA. Local fixture evidence
does not qualify native OpenCode, observe a live permission prompt, or measure
model behavior. Real owner dogfooding remains for #68; no issue is
auto-closed, and this increment does not authorize merge, tags or release.
