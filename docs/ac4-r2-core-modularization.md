# AC4.R2 — Core modularization mini-spec and replay contract

**Current disposition:** [PR #82](https://github.com/Edulynch/OpenCode-EvoSpec/pull/82) is merged at
`64f8b339a8924af9063625e607454c09120b33ed`; [postmerge CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/46359273006)
passed. See [#70](https://github.com/Edulynch/OpenCode-EvoSpec/issues/70) and [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72) for the accepted
scope and operational closure. The following candidate-specific evidence
remains historical, not current merge authorization or native qualification.

**Historical draft status:** The owner review recorded
`AC4_R2_PRODUCT_REVIEW=PASS_SCOPED`,
`AC4_R2_REVIEW=DOCUMENTATION_CORRECTIONS_REQUIRED`, and `MERGE_GO=NO`
([review comment](https://github.com/Edulynch/OpenCode-EvoSpec/pull/82#issuecomment-7268653499)).
Hosted CI passed for the prior head
`58f4e869b5ddd7d593909642eb97d8767bf4b8a9` (run
[46348194932](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/46348194932));
CI for this documentation-follow-up SHA is pending. `NATIVE_E2E=NOT_QUALIFIED`;
no merge or release is claimed. The fixed comparison target and historical
observations below remain scoped to their recorded SHAs.

## Decision context and boundary

This increment follows the owner direction in [#70](https://github.com/Edulynch/OpenCode-EvoSpec/issues/70),
the current context in [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72),
and [GO 7266068892](https://github.com/Edulynch/OpenCode-EvoSpec/issues/70#issuecomment-7266068892).
It retains the composed-only architecture and the AC4.R1 retirement boundary
recorded in [AC4.R1](ac4-r1-legacy-retirement.md). The target is internal Core
ownership and maintainability, not a change to workflow policy, state schema,
wire/API contract, evidence authority, or persistence guarantees.

The three assigned cuts are:

1. **Workflow entry point.** `WorkflowService.open` keeps the existing
   `root.resolve()` behavior, `FileOperations` injection, and per-call
   `None`-to-empty-data behavior. Remove `CoreService` without a compatibility
   shim only if the sole remaining consumer outside a topology assertion is
   `WorkflowService`.
2. **Mandate agreement/digests.** Share the comparison/digest rule for the
   mandated Feature Outcome, criteria, and Increment outcomes while preserving
   guards and historical Task/PARTIAL behavior. Reuse `semantic_digest` only
   where the byte/semantic contract is identical. Do not merge file-byte hashes
   or distinct typed views merely to reduce duplication.
3. **Status/diagnostic projection.** Add `continuity_status.py` for pure
   status, diagnostic, and mandate projections. `continuity.execute` retains
   `read_consistent`, obtains one fresh input snapshot (or its existing error),
   and passes that result to the projection; the checklist consumes the
   supplied snapshot. Pending publication, resume/CAS, journal, and writer
   paths remain in their existing owners.

No second workflow authority, alternate writer, schema migration, public API,
policy change, or generated runtime surface is in scope.

## Acceptance criteria

| ID | Criterion |
| --- | --- |
| R2-1 | The three cuts above have one clear owner each. Internal consumers and topology assertions are updated without a `CoreService` shim or new generic abstraction. |
| R2-2 | Calls preserve root resolution, injected file operations, default data, operation order, protocol result/error shape, and existing state/document semantics. |
| R2-3 | Mandate Outcome/criterion/Increment guards remain exact; Task/PARTIAL scope, stale detection, review linkage, and historical receipts remain attributable and ordered. Hashes with different purposes remain separate. |
| R2-4 | Status remains a consistent read and a pure projection. Fresh input is captured at most once per read path and reused by status/checklist projections; read does not initialize, repair, or revise state. |
| R2-5 | Existing CAS, pending-journal recovery, resume, atomic publication, and writer ownership are unchanged. Schema stays 1. |
| R2-6 | The replay below is run unchanged against baseline and candidate in independent processes, with the same empty fixture-root path. Compare its complete JSON structurally (object keys only are unordered; arrays and transcript order are significant) and compare every emitted base64 file image byte-for-byte. Do not normalize, filter, ignore fields, or regenerate expected data after observing the candidate. |
| R2-7 | Existing focused regressions cover replay gaps listed below. Report missing evidence as a gap; do not infer native qualification or a reduction target from passing fixtures. |
| R2-8 | The two maintainability cases are visible in module ownership, consumer/topology checks, and focused regression ownership: mandate agreement/digest rules; status/diagnostic projection and one-snapshot reuse. No policy change is smuggled into the extraction. |

## Fixed baseline evidence

Nox observed this baseline at the authorized pre-candidate head. These are
replay/efficiency observations, not reduction targets or qualification claims:

| Profile | Baseline observation |
| --- | --- |
| C4 lifecycle | 7/8 lifecycle checks |
| C4 profile | 28 snapshots / 56 scans |
| H7 sequential | 18 Core operations / 40 snapshots / 80 scans |
| H7 interleaved | 21 Core operations / 44 snapshots / 88 scans |
| Composed plugin fixture | 217 Core protocol operations / 349 snapshots / 698 scans; mocked host with real Core |

The runners emitted `OK`/`PASS`; the shell did not expose numeric exit codes.
That limitation remains part of the evidence. These fixtures do not establish
native OpenCode behavior, and no C4/H7 rerun or efficiency reduction is part of
this preparatory cut.

## Replay and focused-regression matrix

The replay is a single, fixed protocol sequence in
[`tests/ac4_r2_replay.py`](../tests/ac4_r2_replay.py). It uses the product
`agent_protocol.execute` path and the existing request builder from
`tests.test_agent_protocol`; it does not recreate the protocol encoder or
launch the plugin/host. Its captured request/response strings are the protocol
evidence. The replay snapshots exact bytes for `.evospec/continuity.json`,
`specs/README.md`, and the Feature Markdown files, and checks read-only
non-mutation around the named operations.

| Path | Replay observation | Remaining focused regression / explicit gap |
| --- | --- | --- |
| Fresh read and Feature/criterion/Increment/Task creation | Direct replay: fresh `status` error and empty-tree invariant, then `specify` and exact managed-file snapshot. | `test_agent_protocol.py::test_fresh_status_returns_exact_read_only_initialization_result`; domain validation remains in `test_continuity.py`. |
| Direct Markdown correction and `reconcile` | Direct replay: human title edit, pure `status`, revision-bound reconcile, exact before/after bytes. | `test_agent_protocol.py::test_composed_protocol_routes_read_then_revision_bound_markdown_reconcile`; broader conflict cases remain in `test_continuity.py`. |
| ALL and PARTIAL mandates | Direct replay: exact PARTIAL Task bound, incomplete checkpoint reconciliation, explicit replacement by ALL, ordered mandate history. | `test_continuity.py::test_partial_bounds_stay_exact`, `::test_all_mandate_binds_four_increment_scope_and_accepts_a_later_task`, and `::test_sequential_partial_mandates_preserve_proven_work_through_closure` retain the broader scope/reuse cases. |
| Attempts, check receipts, review report/decision, acceptance/close | Direct replay: one report, verified check, caller-reported review, exact review decision, explicit acceptance and closure; state bytes preserve receipt order. | Prior-mandate receipt reuse and stale historical review behavior remain focused regressions, including `test_continuity.py::test_mandate_binds_normative_outcomes_but_allows_titles_notes_and_plan_refinement` and `::test_sequential_partial_mandates_preserve_proven_work_through_closure`. |
| Pause, detour, and return | Direct replay: external detour, fresh-session pure read, explicit result on resume. | Other detour/mandate interleavings remain in `test_continuity.py::test_related_mandate_detour_pauses_before_effect_and_returns_exact_task`. |
| Unknown Task effect and resume | Direct replay: checkpoint, fresh-session read, wrong-mandate rejection, exact `INCOMPLETE` reconciliation, then a new ALL mandate. | `test_continuity.py::test_mandated_unknown_attempt_is_visible_and_reconciled_in_a_fresh_session` retains wider history cases. |
| Pending document journal/recovery | Not injected through this replay; no custom FileOperations layer is added to the protocol harness. | `test_persistence_atomic.py::test_recovery_journal_resumes_partial_document_publication_without_overwriting_manual_edits` and `::test_pending_third_version_resolution_preserves_note_and_recovers_remaining_writes`. |
| Pure status, input drift, and no revision | Direct replay: byte snapshots around status; change one fixture input after close, observe status without changing managed bytes/revision. | Concurrency races remain covered by focused status/read-consistency tests in `test_continuity.py`. |
| Schema-1 JSON-in-Markdown upgrade | Not replayed; upgrade mutates fixture documents and is a separate compatibility contract. | `test_continuity.py::test_schema_one_legacy_fixture_upgrade_preserves_history_and_checkpoint` and `::test_legacy_upgrade_refuses_dirty_or_mixed_markdown_sources`. |
| Singular legacy mandate and old receipts | Not replayed; no hand-built alternate authority is introduced. | `test_continuity.py::test_legacy_unbound_mandate_keeps_exact_unknown_recovery_and_history`, `::test_legacy_attempt_without_observed_inputs_does_not_carry_forward`, and `::test_historical_receipt_shape_remains_readable_but_never_counts_as_fresh`. |
| Stale CAS, wrong reference/criterion, session identity | Direct replay: stale revision, invalid Task ID, mismatched mandate, stale check target, and fresh-session status; errors and unchanged bytes are retained. | Root-identity rejection beyond the replay's fixture-root containment guard is not claimed by this replay and must remain a separate Core regression gate. |
| Corrupt, legacy-only, and mixed authority | Not replayed; these are fail-closed preservation cases, not part of the successful lifecycle transcript. | Legacy/mixed non-mutation is checked by `test_continuity.py::test_legacy_and_mixed_authority_reads_fail_without_artifacts` and `test_persistence_atomic.py::test_legacy_marker_blocks_composed_initialization_and_first_commit_without_mutation`, `::test_legacy_marker_blocks_pending_recovery_without_mutation`, and `::test_legacy_symlink_marker_blocks_composed_load_without_mutation`. Parser rejection is covered by `test_continuity.py::test_duplicate_check_recorded_revisions_are_rejected`, `::test_malformed_artifact_receipt_is_rejected_on_read`, and `test_persistence_atomic.py::test_continuity_state_reader_accepts_exact_bound_and_rejects_one_byte_over`. Byte-for-byte non-mutation of corrupt state is not claimed by this replay and remains a distinct evidence check. |

### Replay controls and interpretation

The baseline snapshot `b5c352083ea474de0a2e57e301fa70b633e1af60` predates
`tests/ac4_r2_replay.py`. Freeze exactly one unchanged copy of that script from
the candidate at an operator-owned absolute path outside both import roots and
any Git working tree; use it for both runs. Do not copy the harness into the
baseline. `--import-root` selects the source and `tests.test_agent_protocol`
imported by each process. Use an archive or isolated checkout of the exact
baseline SHA that includes `evospec/` and `tests/`, and the candidate root with
those same trees.

Use absolute paths throughout. The one `$FixtureRoot` must exist, be empty at
the start of each run, remain the same path for both runs, and be outside both
import roots and every Git working tree. The existing `$TempRoot` must also be
absolute, disjoint from both import roots and the fixture, and outside Git. Use
the same `$RunCwd`, environment, and system clock/time-zone for both independent
Python processes; the frozen harness fixes its request data and UUID sequence.
Set the temporary-directory controls identically:

```powershell
$Harness = 'C:\evidence\ac4_r2_replay.py'
$BaselineRoot = 'C:\source\baseline-b5c'
$CandidateRoot = 'C:\source\candidate'
$FixtureRoot = 'C:\evidence\shared-empty-fixture'
$TempRoot = 'C:\evidence\replay-temp'
$RunCwd = 'C:\evidence'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:TEMP = $TempRoot
$env:TMP = $TempRoot
$env:EVOSPEC_AC0_TEST_TMPDIR = $TempRoot

# Reuse this capture code, but launch it once per source root and use distinct
# stdout/stderr paths for each run. The child process writes raw bytes.
$CaptureCode = @'
import os, subprocess, sys
from pathlib import Path
harness, root, fixture, cwd, stdout_path, stderr_path = sys.argv[1:]
p = subprocess.run(
    [sys.executable, harness, "--import-root", root, "--fixture-root", fixture],
    cwd=cwd, env=os.environ.copy(), stdout=subprocess.PIPE,
    stderr=subprocess.PIPE, check=False)
Path(stdout_path).write_bytes(p.stdout)
Path(stderr_path).write_bytes(p.stderr)
print(f"REPLAY_EXIT_CODE={p.returncode}")
raise SystemExit(p.returncode)
'@

$ImportRoot = $BaselineRoot
& python -c $CaptureCode $Harness $ImportRoot $FixtureRoot $RunCwd `
  'C:\evidence\baseline.stdout.bin' 'C:\evidence\baseline.stderr.bin'
$BaselineExitCode = $LASTEXITCODE
```

After the baseline process ends, clear only `$FixtureRoot\composed` if you can
positively identify it as the fixture created by that run; do not clean the
fixture root, source roots, or any other path. The fixture root must again be
empty. Then launch a second independent process using the same capture code,
`$FixtureRoot`, `$RunCwd`, and environment, but set `$ImportRoot =
$CandidateRoot` and use distinct `candidate.stdout.bin` / `candidate.stderr.bin`
paths. These command examples describe the procedure; they are not part of this
documentation change's executed checks.

The harness never resets a populated fixture and does not compare runs. Capture
stdout and stderr to separate files without text redirection or recoding, record
each child exit code, and require `0/0`, byte-identical complete stdout and
stderr streams, and byte-identical decoded checkpoint images for
`.evospec/continuity.json`, `specs/README.md`, and the emitted Feature Markdown.
Do not normalize, filter, ignore fields, or regenerate expected output. Keep all
captures distinct and outside Git. The harness verifies that the product
modules and reused request builder came from the explicit import root; its
fixture-root containment guard is not a product wrong-root test. Never point it
at a real consumer or source repository.

The replay patches `uuid.uuid4` **before importing Core** with a named,
monotonic 32-hex counter generator. Session IDs, protocol input, fixture root,
and the one input file are fixed by the script. The exercised product path does
not emit wall-clock values; filesystem timestamps are not evidence and are not
compared. If the candidate changes ID/time/root sources so evidence is no
longer deterministic, fix the control at its source before the paired run,
not by filtering output or tuning against candidate results.

The outer JSON is compact and key-sorted; lists keep operation and evidence
order. Each protocol request and exact response string is included, along with
full base64/SHA-256 images of managed bytes at checkpoints and byte/tree
equality checks (including symlink targets) around read-only/negative
operations. There is no built-in comparator, fixture reset, baseline write,
secret/log capture, host simulation, or result normalization. Request/receipt
values with fixed exit codes and digests and the fixture review report/decision
are synthetic inputs; they do not execute the referenced unittest, constitute
a human review, or establish native OpenCode behavior.

The focused replay is Core/protocol evidence only. `NATIVE_E2E=NOT_QUALIFIED`;
no dogfood, release, merge, tag, or migration is authorized by this mini-spec.

## Candidate evidence and publication boundary

This section records the observed local evidence for the AC4.R2 candidate. It
does not qualify native-host behavior or establish hosted CI results. The
earlier independent implementation patch review returned SUCCESS with no
material findings. The local evidence below is limited to the named fixtures,
probes, and focused tests.

### Three cuts and maintainability

1. **Workflow entry point:** `WorkflowService` is the internal workflow entry
   point; the internal `CoreService` module was retired without a compatibility
   shim. This does not change the CLI, dashboard, or protocol entry points.
2. **Mandate agreement/digests:** the shared mandate comparison rule now has
   one owner in `lifecycle.py`, consumed by both former callers. Their
   non-equivalent guards remain separate; file-byte hashes and distinct typed
   views were not collapsed.
3. **Status/diagnostic projection:** status and diagnostic projection moved
   from `continuity.py`, where it was mixed with dispatch and mutation, to
   `continuity_status.py`. The orchestrator provides a fresh input snapshot;
   status/checklist projections reuse the supplied snapshot. Read, writer,
   resume/CAS, and journal ownership remain separate.

These ownership changes are visible in the candidate diff and its focused
regressions; no hypothetical policy change or reduction target is claimed.
The historical AC4.R1 evidence record below is retained without retrospective
edits; current status notices are updated separately.

### Local observations

- The fixed baseline/candidate replay used the same fixture and produced
  byte-identical stdout: 696,214 bytes, SHA-256
  `6166a079002c0e7d9492cbadeb7daf8527e0ed09ec5c5b286f7699a7520d7f45`.
  Both stderr streams were empty and both exit codes were 0. Import origins
  were attested. The replay recorded 28 events, 12 UUIDs, 13 checkpoints, 76
  byte images, and 11 non-mutation checks. Exact wire requests/responses,
  errors, projections, state, index, and managed-document images matched for
  this fixture. The five observed errors were
  `CONTINUITY_NOT_INITIALIZED`, `STALE_REVISION`, `INVALID_REQUEST`,
  `MANDATE_MISMATCH`, and `STALE_CRITERION`. Additional historical scenarios
  below are separate regression evidence, not part of this replay comparison.
- In the C4 observations, both baseline and candidate recorded 7/8 lifecycle
  calls in the patched control, 28 snapshots, 56 scans, and 10 `_project`
  calls. H7 sequential recorded 18 operations / 40 snapshots / 80 scans;
  H7 interleaved recorded 21 / 44 / 88. H7 closure and the stale negative
  case behaved as expected. These are fixture operation counts, not latency
  or token benchmarks.
- A separate deterministic adapter/protocol fixture recorded 217 Core RPCs,
  349 snapshots, 698 scans, and 78 assertions against a mocked host. It is
  not native-host evidence and is not a byte-parity claim for the replay above.
- The transparent C4 call/routing and `FileOperations.replace` probe observed
  the same units in both versions: `close_blockers` 10/10, `commit` 8/8,
  `_atomic_replace` 25/25, and 25/25 replace attempts and returns (including
  fixture preparation). Corrupt-state loading rejected with
  `CORRUPT_CONTINUITY` while preserving all 4,999 state bytes in both.
- Focused local tests reported passing: 4 facade/authority, 7 historical
  continuity/negative, 4 protocol, and 8 persistence/CAS/journal tests.
- The local `tests.test_input_fingerprint` suite exited 1. Its test09
  wrong-root/mixed-scan cases passed; test10 could not reach the WindowsApps
  `python.exe` and raised WinError 1920. Two tests were skipped. This
  environment failure was not fixed or retested; it is neither evidence of a
  product defect nor a green suite.

`NATIVE_E2E=NOT_QUALIFIED`: no dogfood, native OpenCode qualification, or
latency/token benchmark was performed. Local evidence and a prior-head CI result
do not establish native qualification or audit closure. CI for this
documentation-follow-up SHA remains pending.

### Typed replay follow-up and hosted results by head

The initial candidate at `c3ca4206b69415d735204c516578ac388a7bcb3a` had hosted
run `46345075332`. Its results are historical and apply only to that SHA:
source tests and dashboard passed on Linux and Windows; Typecheck failed on
both; wheel/sdist smoke was skipped; ZIP artifact creation passed on Linux and
Windows; and `release-candidate` passed. The ZIP and release-candidate results
do not imply that all native or packaging checks passed.

The follow-up changes only the replay test's Python typing: 27 local
BasedPyright 1.39.10 errors were reduced to 0 using casts/narrowing; the
`diff --check` exit code was 0. No product code or observable product behavior
changed. Vera accepted the focused correction without findings.

Nox ran the baseline archive (`b5c...`) and candidate imported from the
repository root with the same fixture path. Both replay exit codes were 0.
Each captured 28 events, 76 file-byte images, and 11 non-mutation checks. The
696,226-byte stdout streams were identical with SHA-256
`e58d1e7a0288bbac249fad0da94a4261b4af2b8c69305e24b4a8f5552de686a6`; both
stderr streams were identically empty. No normalization was applied. This pair
is not byte-compared with the earlier 696,214-byte capture
(`6166a079002c0e7d9492cbadeb7daf8527e0ed09ec5c5b286f7699a7520d7f45`), which
used a different fixture path.

An auxiliary comparator exited 1 because it counted four directories as
images; diagnosis of those same captures confirmed 76 image files plus four
directories. The replay executions and stream comparison passed, and the
replay was not rerun. At the time of that observation, no hosted result for the
typed-replay follow-up SHA had been observed; the later exact-head CI result is
recorded below.

### Hosted results by head and remaining gates

The typed-replay follow-up head
`58f4e869b5ddd7d593909642eb97d8767bf4b8a9` has a successful pull-request run
[46348194932](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/46348194932).
Linux and Windows source tests, dashboard checks, Typecheck, wheel/sdist
installed-artifact smoke, bundles, and internal `release-candidate` checks
passed for that exact SHA. This is not `NATIVE_E2E` qualification. CI for the
new documentation-follow-up commit SHA is still pending and must be observed
separately.

The documentation-follow-up SHA still requires the repository's Phase 4C
pull-request gates:

- **`validate`** on Ubuntu 22.04 and Windows 2022 with Python 3.11, including
  source tests, composed dashboard contract, Typecheck, wheel/sdist build, and
  installed-artifact smoke.
- **`native`** on Linux x86_64 and Windows x86_64, including native bundle
  smoke, platform installer/archive validation, and ZIP artifact creation.
- **`release-candidate`** for the same-repository pull request, to assemble
  and upload candidate artifacts only. This is not authorization to publish a
  release.

The evidence links to owner direction [#70](https://github.com/Edulynch/OpenCode-EvoSpec/issues/70)
and context [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72) are
references only; this change does not close or update either issue.
