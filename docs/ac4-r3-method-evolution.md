# AC4.R3 — Method Evolution mini-spec

**Current disposition:** [PR #83](https://github.com/Edulynch/OpenCode-EvoSpec/pull/83) is merged at
`0507a17dfe803c65dc6f3e8518fe45c1f8978494`; [postmerge CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/46367624531)
passed. The scoped method-evolution evidence below is historical; the complete
native workflow remains unqualified.

**Historical candidate scope:** approved scope, local candidate evidence only. See [context #72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72),
[design #70](https://github.com/Edulynch/OpenCode-EvoSpec/issues/70#issuecomment-7269864298)
and [owner GO](https://github.com/Edulynch/OpenCode-EvoSpec/issues/70#issuecomment-7269907676).
These references authorize this source increment, not execution in a consumer
project, issue closure, merge, tag, or release.

## Design and boundaries

The [methodology contract](methodology.md#from-a-direct-correction-to-staged-increments)
owns the routing decision. The [packaged implementation guide](../evospec/resources/opencode/skills/evospec/IMPLEMENTATION.md#evolving-a-direct-correction)
applies it through the existing Composed operations. The representative case
starts with one verified, unsliced Task to restore the Add button. A later
explicit agreement based on attributable observations calls for two new
Increments of that same open `CORRECTION` Feature: consistent create/edit,
then responsive validation. Each gets an outcome, a criterion and a linked
Task. The dependency chain is **Add → create/edit → responsive validation**.
The first Task remains direct; unrelated work is not added to this Feature.

Baseline behavior already represents this without a runtime change:
`clarify` records caller-supplied question/decision text, not authenticated
approval. `status` detects author edits; explicit `reconcile` at the exact
revision and Feature ID adopts the definitions and resolves typed aliases.
Neither action grants an execution mandate or accepts or closes work. The
fixture ends at adoption and a read-only status: create/edit is eligible in
the unmandated planning projection, not proven ready under a new mandate.
A pending checkpoint or a closed Feature uses existing recovery/reopening
rules rather than this open cycle example.

**Later execution boundary (Core inspection, not an executed transition).**
The direct Add Task ran without a mandate. If a first `ALL` mandate were
started, the old attempt and receipt would remain in history, not current
under it: cross-mandate reuse requires a source mandate ID for the
[attempt](../evospec/lifecycle.py#L417) and [receipt](../evospec/lifecycle.py#L650).
Core would project Add as [`READY`](../evospec/lifecycle.py#L738) rather than
complete, leaving create/edit [ineligible](../evospec/lifecycle.py#L789).
Separate execution authority and host permission would still be needed, and
neither can make that receipt current. If the later projection would require
redoing Add, stop and report the blocker; do not replay Add, reinterpret the
receipt, or skip the dependency. No later execution path is approved or
qualified by this planning increment.

**Candidate surface:** two repository docs (policy and this mini-spec), one
packaged Markdown guide, and one new unittest in the existing
`tests/test_continuity.py` module. Zero new Python modules; zero production
code, command-template, plugin, dependency, CI, or schema changes. Composed
remains the sole authority, with schema 1, the same supported commands and
protocol, and unchanged CAS, journal, and recovery code. This is not a
migration or a change to the interpretation of historical records.

## Observed operation counts

Baseline `64f8b339a8924af9063625e607454c09120b33ed`: model-free fixture probe
observed during preflight. Candidate: the persistent `ContinuityTests` fixture
below. Counts are top-level successful Core calls and manually authored
Feature documents, not internal reads/scans, generated publication effects,
host interactions, or performance measures.

| Phase | Baseline | Candidate | Sequence / observed boundary |
| --- | --- | --- | --- |
| Seed (excluded from the two phases) | 1 mutation | 1 mutation | `specify(0) → r1` initializes a separate Feature. |
| Direct correction | 4 mutations / 2 reads / 0 authored files | 4 / 2 / 0 | `change(1) → r2`; `implement/begin(2) → r3`; `implement/report(3) → r4`; two `input_snapshot(4)` reads; `verify(4) → r5`. Zero Increments, one completed direct Task, one `REPORTED` attempt and a fresh linked receipt. |
| Agreed expansion | 2 mutations / 2 reads / 2 authored files | 2 / 2 / 2 | `clarify(5) → r6` leaves zero Increments; author only `spec.md` and `tasks.md`; `status → r6` reports `DOCUMENT_RECONCILIATION_REQUIRED` without adopting changes; `reconcile(6) → r7`; `status → r7` shows a clean projection. The two new Tasks have no attempts or checks; only create/edit is eligible in the unmandated projection. |
| Total including seed | 7 mutations / 4 reads / 2 authored files | 7 / 4 / 2 | No `plan`/`tasks` mutation, no new mandate, no execution of either new Task. |

Separately, the candidate deliberately calls stale `reconcile(5)` during the
drift check and reads `status` in an isolated wrong-root copy of the ledger.
These are two rejected calls (one write attempt, one read attempt), zero
admitted mutations, and one copied ledger file used only to arrange the
negative fixture; neither call changes fixture bytes or advances a revision.

## Evidence matrix

`C` = `tests.test_continuity.ContinuityTests`; `P` =
`tests.test_agent_protocol.AgentProtocolTests`; `G` =
`tests.test_opencode_integration.OpenCodeIntegrationTests`. Baseline results
are the reported pre-candidate observations at the SHA above, not candidate
reruns. Fixtures exercise Core/adapter contracts, not human decisions.

| Criterion | Evidence and limits |
| --- | --- |
| Same Feature/directory, `CORRECTION` origin, cycle and outcome; original Task, criterion, full attempt and receipt survive; decision text/ID and file bytes survive; unrelated Feature index unchanged; no new mandate | Candidate `C.test_direct_add_correction_evolves_into_two_linked_increments`. The original fixture receipt remains fresh; the two new linked Tasks are unstarted and dependency-ordered. Baseline `C.test_plain_pause_resume_keeps_direct_correction_without_a_false_detour` and `C.test_manual_filtering_edit_is_read_only_then_reconciles_and_reverifies` cover adjacent direct/read/reverify cases. |
| Stale revision, wrong worktree, and wrong reporting session | Candidate `C.test_direct_add_correction_evolves_into_two_linked_increments`: `STALE_REVISION` on adoption, `CORRUPT_CONTINUITY` for a copied ledger read in a different temp root, unchanged trees. Candidate `C.test_checkpoint_report_and_resume_are_state_only_under_document_drift`: `OUTCOME_UNKNOWN` for another session's report during drift; the original checkpoint remains recoverable. This is not a prohibition on a fresh session reading or recovering exact work, or a native host-root test. |
| ALL/PARTIAL do not silently expand | Baseline `C.test_reconciled_scope_change_stales_mandate_until_exact_replacement`: changed criterion stales `ALL`; missing mandate or stale scope rejects effects; exact replacement works. Candidate `C.test_partial_bounds_stay_exact`: implicit start retains `PARTIAL`; explicit `ALL` without replacement and out-of-scope effects fail. Exact Add expansion with an active mandate is not run; these are independent scope guards, not extra steps in the representative path. |
| First `ALL` after unmandated Add | Static Core inspection only: the old receipt is not current, Add would project `READY`, and create/edit would be ineligible. The fixture does not start a mandate or attempt either new Task. |
| Missing evidence, checkpoints, and closure history | Candidate `C.test_criterion_checks_gate_close_and_reopening_preserves_historical_closure` denies accept/close without a linked check, then exercises explicit reopening and retained closure history. Candidate `C.test_checkpoint_report_and_resume_are_state_only_under_document_drift` denies adoption over an unresolved checkpoint (`EXECUTION_BUSY`), tests recovery without rewriting drifted Markdown, and distinguishes an effect report from a check. Baseline `C.test_uncovered_agreed_increment_blocks_acceptance_and_close_until_resolved` denies premature acceptance/closure. The representative path does not manufacture a checkpoint or closure history to preserve. |
| No attributable agreement, inadequate evidence to justify scope, or unrelated request | Policy-only routing: do not adopt the expansion and do not infer consent; handle unrelated work separately. No test claims that Core authenticates agreement, classifies relatedness, judges the underlying observations, or rejects otherwise valid Markdown solely because human approval is missing. |
| Existing protocol, schema, CAS and journal | Baseline `P.test_composed_protocol_routes_read_then_revision_bound_markdown_reconcile`, `C.test_schema_one_legacy_fixture_upgrade_preserves_history_and_checkpoint`, `C.test_reconcile_read_set_race_stops_before_replacing_any_document`, `C.test_recovery_journal_resumes_partial_document_publication_without_overwriting_manual_edits`, `C.test_publication_uncertain_third_version_uses_revision_bound_resolution_token`, `C.test_same_revision_competing_writers_serialize_and_only_one_commits`; not repeated for the doc/test-only candidate. |
| Packaged guide | Candidate `G.test_packaged_resources_are_composed_only_plugin_commands_and_skill` and `G.test_natural_recovery_uses_composed_status_and_commands_only`: static packaged-resource/command contracts, not an install/refresh/removal or native permission exercise. |

## Reproduce and qualify

### Baseline reproduction recipe (not run for this candidate)

The original baseline counts came from an ephemeral Nox probe, not the named
candidate test. Reproduce the same successful operation path by running only
that test against the exact baseline Core. The selector does not exist in the
baseline checkout by itself.

Once the AC4.R3 PR is published, use its PR number and reviewed full head SHA
(not a merge SHA). From the source worktree with an existing Windows Python
3.11.16 venv, the following PowerShell recipe clones into a fresh scratch
directory under the temp root, checks out the baseline, and overlays only the
candidate `tests/test_continuity.py`. It refuses a PR head that has moved.
Run it only in that disposable checkout, never in a consumer worktree.

```powershell
$pr = Read-Host 'AC4.R3 PR number'
$expectedHead = Read-Host 'Reviewed full AC4.R3 PR head SHA'
$baseline = '64f8b339a8924af9063625e607454c09120b33ed'
$python = (Resolve-Path '.\.venv\Scripts\python.exe' -ErrorAction Stop).Path
$env:EVOSPEC_AC0_TEST_TMPDIR = "$env:LOCALAPPDATA\Temp\opencode"
if (!(Test-Path $env:EVOSPEC_AC0_TEST_TMPDIR -PathType Container)) {
    throw 'The isolated fixture temp directory must already exist'
}
$scratch = Join-Path $env:EVOSPEC_AC0_TEST_TMPDIR "evospec-r3-$([guid]::NewGuid().ToString('N'))"

git clone --no-checkout https://github.com/Edulynch/OpenCode-EvoSpec.git $scratch
if ($LASTEXITCODE -ne 0) { throw 'Could not clone disposable checkout' }
git -C $scratch fetch origin "refs/pull/$pr/head"
if ($LASTEXITCODE -ne 0) { throw 'Could not fetch published PR head' }
$actualHead = git -C $scratch rev-parse --verify FETCH_HEAD
if ($LASTEXITCODE -ne 0 -or $actualHead -cne $expectedHead) { throw 'PR head mismatch' }
git -C $scratch checkout --detach $baseline
if ($LASTEXITCODE -ne 0) { throw 'Could not check out exact baseline' }
git -C $scratch restore "--source=$actualHead" --worktree -- tests/test_continuity.py
if ($LASTEXITCODE -ne 0) { throw 'Could not overlay candidate test file' }
$changed = git -C $scratch diff --name-only
if ($LASTEXITCODE -ne 0 -or ($changed -join "`n") -cne 'tests/test_continuity.py') {
    throw 'Unexpected baseline overlay'
}

Push-Location $scratch
try {
    & $python -B -m unittest -v tests.test_continuity.ContinuityTests.test_direct_add_correction_evolves_into_two_linked_increments
    if ($LASTEXITCODE -ne 0) { throw "Baseline fixture failed (exit $LASTEXITCODE)" }
} finally {
    Pop-Location
}
```

Expect one test, `OK`, exit 0. Count calls as in the table: 7 successful
mutations (including the seed), 4 successful reads (including the two
`input_snapshot` calls in `record_check`), and 2 manually authored Feature
documents. The selector also runs two negative calls and copies one ledger to
arrange the wrong-root case. Those extras do not count toward the successful
path and were not part of the reported baseline counts. The runner reports
assertions, not an operation counter or a byte-for-byte replay. This recipe is
not an observed baseline rerun.

### Observed candidate checks

From the source worktree with its existing Windows Python 3.11.16 venv, run
the named tests below. The continuity harness uses isolated temporary roots;
it does not read or write a real consumer project's state.

```powershell
$env:EVOSPEC_AC0_TEST_TMPDIR = "$env:LOCALAPPDATA\Temp\opencode"
$c = 'tests.test_continuity.ContinuityTests'
$g = 'tests.test_opencode_integration.OpenCodeIntegrationTests'
& .\.venv\Scripts\python.exe -B -m unittest -v `
  "$c.test_direct_add_correction_evolves_into_two_linked_increments" `
  "$c.test_partial_bounds_stay_exact" `
  "$c.test_checkpoint_report_and_resume_are_state_only_under_document_drift" `
  "$c.test_criterion_checks_gate_close_and_reopening_preserves_historical_closure" `
  "$g.test_packaged_resources_are_composed_only_plugin_commands_and_skill" `
  "$g.test_natural_recovery_uses_composed_status_and_commands_only"
```

Baseline preflight reported 10 focused existing passes (four selectors were
corrected after class lookup errors). Candidate: six focused tests passed,
exit 0. After tightening assertions and guide wording, the representative
regression and both guide checks passed again, exit 0. The planning-boundary
correction reran only `G.test_packaged_resources_are_composed_only_plugin_commands_and_skill`
(one pass, exit 0); the baseline recipe was syntax-checked but not executed.
The reported attempt, decision, descriptor exit result and output digest are fixture inputs;
snapshots and admission are real Core behavior. No app was exercised; new
create/edit behavior, rendered responsive validation, a human approval, and
native host permission behavior have not been demonstrated.
OpenCode V2 2.4.3 was identified at preflight (published stable and installed);
no native workflow was run: `NATIVE_E2E=NOT_QUALIFIED`. No local full suite,
R2 replay/dogfood, or latency/token comparison was run.

Independent review and exact-head
[Phase 4C hosted gates](../.github/workflows/phase4c-validation.yml) are
pending: `validate` on Linux/Windows (source, dashboard, typecheck and installed
wheel/sdist smoke), `native` on Linux/Windows (bundle and installer/archive
smoke), and same-repository PR `release-candidate` artifact assembly. The
hosted job name `native` does not imply native OpenCode E2E qualification;
artifact assembly does not authorize release.
