# AC0 - Composed continuity MVP contract

> Historical MVP contract. For the v0.8.0 candidate command surface and decision
> procedures, see [current OpenCode integration](opencode.md#current-composed-integration).

This document describes the source-implemented, opt-in composed workflow for
tracking Features, optional Increments, Tasks, checks, pauses, and recovery in
an OpenCode V2 worktree. It is a product contract, not a runtime project
record. It records the source implementation and acceptance areas from the
[original #72 contract](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72);
it does not own consumer Feature or Task state. See
[OpenCode V2 integration](opencode.md) for the host boundary.

> **AC4.R1 status:** The owner-selected Composed-only target was merged in
> [PR #81](https://github.com/Edulynch/OpenCode-EvoSpec/pull/81) at merge SHA
> `b5c352083ea474de0a2e57e301fa70b633e1af60`. Its post-merge
> `phase4c-validation.yml` push run on `master`
> [46330816787](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/46330816787)
> completed successfully for that merge SHA, not former PR head
> `3a7f5ba773d9fd6885dc5d0c17e4581ea60bc46d`.
>
> **AC4.R2–R3 status:** [PR #82](https://github.com/Edulynch/OpenCode-EvoSpec/pull/82) and [PR #83](https://github.com/Edulynch/OpenCode-EvoSpec/pull/83) are merged. Their mini-specs record the scoped evidence, not a new implementation authorization. AC5 follow-ups are tracked in [#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68). See [release readiness](release-readiness.md) for the current qualification boundary; no release is claimed.

## ADR — Composed as the sole supported workflow authority

**Status:** Composed is the sole supported workflow; AC4.R1 retirement and
AC4.R2–R3 follow-ups are merged. Native-host qualification remains separate.
See the [AC4.R2 mini-spec](ac4-r2-core-modularization.md) for scoped replay
and integration evidence.

**Context.** The existing lifecycle path routes requests through the
provider-neutral protocol and the public `WorkflowService` facade into
`continuity.execute` and persistence. AC0 also needs readable Markdown
artifacts, revision-bound updates, safe interrupted-publication recovery, and
exclusion between concurrent processes. A writer in a command, plugin, or a
second service would create another authority and could bypass Core's checks
and persistence coordination.

| Before this decision | Decision and resulting contract |
| --- | --- |
| Earlier releases also contained legacy `.evospec/state.json` authority and separate static/browser request-scoped objective lanes. | The supported workflow target is Composed continuity in `.evospec/continuity.json`; no State reader/writer, objective shortcut, fallback, mode switch, or migration. Existing legacy bytes are preserved, not rewritten. |
| Adapter-owned state changes would duplicate lifecycle and revision rules. | All supported composed operations follow `protocol → WorkflowService → continuity.execute → ContinuityPersistence`. The adapter supplies the executing host session and enforces its ordinary permission boundary; Core owns validation, revision checks and durable changes. |
| A multi-document update can be interrupted between file replacements. | Core records a bounded pending journal before publishing Markdown. Recovery preflights the journal read set and every destination before replacing documents, resumes only missing writes, and stops on any third version. A second read-set check runs before state publication. |
| Thread-only synchronization would not coordinate separate host processes, and an editor does not honor Core's lock. | Continuity operations hold the root-keyed shared persistence lock across load, validation and commit, with an expected-revision check under that lock. Core compares observed document digests before journaling and during recovery; a noncooperating editor can still race the final check/replace boundary, so any detected conflict remains journaled for inspection rather than being overwritten. |

**Why not add another writer or compatibility lane:** the OpenCode adapter and
commands are request surfaces, not state owners. The single Composed entry
point reuses Core's revision and publication boundary; a State writer,
objective-specific shortcut, or fallback would create a second authority or
weaken fail-closed behavior. For old State-era history, preserve a copy
manually and use a compatible old version only on that copy; no migrator is
provided. The explicit `upgrade_markdown` operation remains only for clean
older Composed JSON-in-Markdown documents and never converts `.evospec/state.json`.

## Product mini-spec: M1–M7

These names and order preserve the seven acceptance areas in [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72).
They are not seven executed increments, and the deterministic evidence below
does not establish that every user journey has passed in a live OpenCode host.

### M1 — Command and natural-language entry; read purity

- The packaged integration provides fourteen Composed `/evospec.*` commands and
  one skill with an on-demand Composed implementation companion. There is no
  State-mode dispatcher, legacy companion guide, or objective-specific tool.
  The intended user experience does not require a fixed command sequence.
- `status`, `tasks`, and `use` without an argument are reads. The Core fixture
  [`test_specify_writes_stable_composed_markdown_and_reads_without_writing`](../tests/test_continuity.py)
  confirms that these reads leave fixture files byte-identical.
- That unit test does not establish live natural-language interpretation or
  host behavior. Selecting a Feature with `use <id>` is a mutation, not a
  read-only status request.

### M2 — Three successive Increments under default implementation

- The intended ordinary `/evospec.implement` request, without a narrowing
  target, advances through all currently agreed eligible work, including three
  successive Increments, asks Core for the next eligible Task after each
  checkpoint/result, and does not duplicate attempts. `--all` is retained only
  as a compatibility spelling; it does not imply closure. There is no fixed
  three-Task/list cap.
- The packaged command and skill describe that loop. The deterministic Core
  fixture [`test_more_than_three_dynamic_tasks_and_worktree_session_selection`](../tests/test_continuity.py)
  creates three Increments and grows the Task list to seven; it does **not**
  execute three successive Increments through the default packaged loop.
  Seven Tasks are not evidence of three completed Increments, and live default
  or compatibility `--all` behavior is not demonstrated.

### M3 — In-work related visual request, bounded external detour, and affected evidence

- During one active mandate, the acceptance fixture injects the actual related
  request “Antes cambia el botón de agregar a azul y luego sigue” at the exact
  pending Task. It durably pauses before changing the app source, checks the
  exact CSS property, records the result, resumes that same Task, and refreshes
  affected evidence. This visual request is not an accepted Increment.
- A separate external correction remains a distinct detour, with its own
  observed file effect, exact return Task, and affected-evidence refresh.
- Core records a durable pause and detour with a required return Task/result;
  an explicit pause remains paused until explicit resume, and a pending
  detour cannot be nested. This is bookkeeping, not cancellation or a sandbox
  that constrains arbitrary effects during the detour.
- The deterministic
  [`external-return fixture`](../tests/test_continuity.py) checks preservation
  of an unrelated fixture file and explicit return. It is not a live visual
  edit or host interruption test. The verifier now captures Core-owned input
  snapshots around the allow-listed check and Core admits a receipt only when
  those snapshots still match the current input scope. This is implemented
  freshness evidence, not a live visual edit or host interruption result.

### M4 — Fresh-session recovery of an unknown outcome before replay

- After a possible effect with no recorded result, a new session must inspect
  the unresolved attempt and reconcile the exact Task as `COMPLETE` or
  `INCOMPLETE` with an evidence reference before any replay.
- The supported protocol persists `implement/begin` before effects, leaves one
  unresolved worktree execution, blocks another begin, and requires explicit
  `resume` reconciliation. The deterministic
  [`checkpoint/unknown-outcome fixture`](../tests/test_continuity.py) verifies
  that a new session can read the attempt and cannot begin it again.
- The fixture is synthetic and begins with the checkpoint already persisted.
  It does not qualify a real host crash after an effect but before that
  checkpoint became durable; effects outside the supported begin-before-effect
  boundary are not detected automatically.

### M5 — Respect host denial/revocation; never fabricate closure

- A host denial, cancellation, or revoked permission is a stop, not a reason
  to retry through another path. A permission request or Core result is not
  proof that a human approved it.
- Core `close` is explicit and is blocked by a paused Feature, unresolved
  attempt, incomplete Task, or criterion without a current passing check.
  Deterministic Core tests exercise those guards; they do not prove live host
  denial/revocation behavior or create permission evidence.

### M6 — Verify, close, and reopen with preserved history

- Verification is criterion-scoped; closure requires all current criteria to
  pass and all Tasks to be complete. Reopening advances the cycle and retains
  the prior closure and check history. A check, closure, and release remain
  distinct authorities.
- [`test_criterion_checks_gate_close_and_reopening_preserves_historical_closure`](../tests/test_continuity.py)
  covers the Core fixture path. Core input-snapshot fixtures also verify that
  changed implementation or test bytes, mismatched before/after snapshots,
  and a Task no longer linked to the criterion cannot produce a fresh check.
  The packaged adapter obtains both snapshots from Core, binds the check to
  the linked Task, and submits neither caller-provided snapshots nor a
  model-reported result.

### M7 — Direct correction without an artificial Slice

- A bounded correction can be recorded directly as a `CORRECTION` Feature
  with no Increments, instead of creating a Slice only to satisfy a workflow
  ritual.
- [`test_plain_pause_resume_keeps_direct_correction_without_a_false_detour`](../tests/test_continuity.py)
  checks that direct Core path. It is deterministic fixture evidence, not a
  claim about every natural-language route in a live host.

## AC1 — Mandate-bound composed continuity

AC1 extends the existing schema-1 continuity writer; it does not add a second
workflow engine, writer, scheduler, permission store, or per-increment schema.
The accepted user-facing default is that an ordinary `/evospec.implement`
request without a narrowing target handles all currently agreed eligible work.
A conforming Core route starts one revision-bound mandate for the exact
Feature, with a stable ID, mode `ALL`, the normative Feature Outcome digest,
each criterion ID and definition digest, each Increment ID and normative
Outcome digest, source/recorded revisions, originating session, and an explicit
`close_feature` flag (default `false`). `--all` is retained only as a
compatibility spelling. Native qualification of the no-selector entry is
pending the owner checklist in [`opencode.md`](opencode.md). Schema 1 stores one current
mandate per Feature and retains replaced mandates in history; it uses the
existing transaction/journal and adds no second writer or scheduler. Session-
local Feature selection chooses which mandate appears as the selected
projection, while the feature list retains each Feature's own mandate. This
does not permit parallel Task execution: there is still only one unresolved
Task checkpoint for the worktree. Queue, begin, report, verification, scoped
Task additions, detours, and recovery must carry the exact Feature and its
current mandate ID. A Task attempt and its check record that mandate ID.
Unmandated schema-1 projects remain readable and keep their established
behavior. A legacy mandate without a normative Feature Outcome digest is
readable but `STALE_SCOPE`: only an exact report or recovery for an already
checkpointed Feature/mandate/Task, with the appropriate originating session or
reconciliation evidence, can preserve that attempt; explicitly replace the
legacy mandate before any new effects.

The read-only mandate projection reports each bound criterion/check, Increment
coverage and its Tasks, Task status/eligibility, missing Task IDs for an agreed
Increment, the next eligible Task, active checkpoint and attempt history. It
reports `FINISHED` only when every bound criterion has a current passing check,
all scoped Tasks are complete, and every bound Increment has Task coverage and
is finished; empty work is not completion. Display-title changes, notes,
formatting, and technical `plan.md` refinements do not change mandate scope.
A plan refinement can name the exact stable Increment ID it develops, but it
does not authorize a new normative outcome. A changed Feature Outcome,
criterion definition, or Increment Outcome makes the old mandate
`STALE_SCOPE` even when stable IDs are unchanged; only after explicit Markdown
reconciliation may a new mandate replace it by naming the exact old ID.
Replacement retains prior attempt/check attribution and mandate history. A
missing Task in an already-bound fourth (or later) Increment can be added using
the same mandate ID. `close_feature` defaults false; default implementation
never closes automatically, and `/evospec.close` remains a separate explicit Core operation
subject to current checks.

Task refinements/additions continue through the existing Core task operation
or explicit Markdown reconciliation, preserving stable IDs and dependency
validation. Core may record reasoned `BLOCKED`, `CANCELED`, and `REOPENED`
events against the same Task ID with a reason and evidence reference. A
canceled Task is not successful. Reopening preserves prior attempts/checks but
requires a new checkpointed attempt and fresh linked check. An unresolved
checkpoint must be explicitly reconciled before a Task lifecycle transition;
a new session cannot retarget or report the original attempt.

The packaged `/evospec.implement`, `/evospec.tasks`, `/evospec.resume`, and
on-demand composed guide describe the same loop and mandate ID propagation. Related
and external detours continue to use existing pause/resume records: one
outstanding detour at a time, exact return Task, an observed result, and no
automatic host-cancellation inference. Criterion receipts remain bound to
current Core snapshots, and repository-input changes require refreshing
affected evidence.

Deterministic Core regressions cover per-Feature mandates and session selection
with one global unresolved checkpoint, the fourth Increment Task added later
under the same ID, stale Feature/criterion/Increment Outcomes and exact
replacement, non-normative title/notes/format/plan edits, legacy-mandate exact
recovery, task block/cancel/reopen and fresh-check requirements, and
fresh-session unknown-outcome recovery without replay. The related-mandate regression
[`test_related_mandate_detour_pauses_before_effect_and_returns_exact_task`](../tests/test_continuity.py)
checks the durable pre-effect pause, blocked begin, result recording, affected
check refresh, unchanged accepted scope, and exact return Task. The packaged
integration fixture simulates one compatibility `--all` entry through the real packaged
adapter, provider-neutral protocol, and Core against temporary application
files; simulated host permission/session APIs and Node VM tests exercise
create/list, persistence, completion, filtering, an exact-ID technical
refinement of an admitted Increment consumed by Task work, a functional
delete-completed fourth Increment, the separate related blue-button request,
an isolated external detour, and fresh-session interruption recovery. The
fixture checks app store functions and button source, not browser rendering.
This is composed application and adapter evidence only. It does not prove a
live OpenCode session, native permission dialog, human approval, browser
rendering, or authenticated identity.

The separate packaged partial fixture
[`test_composed_partial_plugin_binds_exact_task_increment_and_recovery_scope`](../tests/test_opencode_integration.py)
starts with exact Task-plus-Increment `PARTIAL` bounds, makes real persistence
and completion implementation effects, and records linked `node-test` checks
through the adapter/Core. It explicitly replaces the finished partial mandate
with `ALL` using its exact mandate ID. At the unchanged repository-input
snapshot, the fixture asserts that Core carries the original Task attempts and
current check references into the new mandate. Its remaining Task runs a real
cross-module functional check; a fresh session reconciles that Task's unknown
outcome without replay. It then records separate explicit acceptance and
closure and checks retained mandate, attempt, check, and closure history. This fixture installs the packaged
resources in its temporary root and reads the manifest-hashed installed
`IMPLEMENTATION.md` only for scripted `implement` routes in canonical `PARTIAL`
and `ALL` modes; its scripted `status` route reads no companion guide. The
reported guide bytes are bytes actually read in this fixture, not a host or
agent-runtime read. These deterministic simulated-host results do not qualify
live OpenCode behavior or permission display/approval.

## AC2 — Evidence-backed Feature decisions and explicit closure

AC2 keeps evidence, review decisions, Feature acceptance, closure, and reopening
as separate Core transitions. `status` is read-only: report the current
criterion evidence state (`VERIFIED`/passing, `FAILED`/failing, `REPORTED`,
`STALE`, or pending as projected), any pending review decision, the exact close
blocker/readiness, any Core-provided failure/staleness reason, and the next
eligible Task or supported next step implied by the projection. Do not turn an
opaque ID or digest into a question for the user.

- `python-unittest` and `node-test` run only the criterion's supported target;
  the adapter records the actual exit code and output digest. A check is current
  only while its criterion, linked Task, Feature cycle, mandate (when present),
  and repository inputs still match. The existing
  [verification freshness contract](#verification-input-freshness) defines the
  input boundary.
- `artifact-present` records only whether the exact target is a regular file
  when Core observes it. It does not inspect the file's contents or prove
  behavior. Descriptive `build`, `integration`, and `functional` descriptors
  are not executable evidence routes.
- A `review` criterion records a nonblank report as `REPORTED`. It is not a
  functional pass. A separate `review_decision` must name that exact current
  report's `evidence_ref`, an `ACCEPTED` or `REJECTED` decision, and a reason;
  only an accepted current review can satisfy a review criterion.
- `accept` records an explicit reasoned decision for the exact Feature and
  active mandate, if any. Core requires the current close gates to be clear.
  Acceptance does not close the Feature. `close` is a separate operation and
  must name the exact latest `acceptance_id` for that Feature cycle and mandate.
  If checks, Tasks, mandate, or repository inputs change after acceptance, the
  acceptance is stale; refresh status, address the reported blocker, and make a
  new explicit acceptance before closing.
- `close_feature: false` (the default for ordinary implementation) means there is no
  close intent in the mandate. If the user later explicitly requests closure,
  the path is still `accept`, then `close`, once current evidence is grounded.
  `close_feature: true` records that intent from the start; it does not accept
  or close automatically. In both cases, do not ask again when the user's
  explicit intent is still clear, but do not infer intent from completed work.
- `reopen` is permitted only for a closed Feature and requires its exact
  `feature_id` and a reason. It starts a new cycle and retains prior closure,
  acceptance, and check history. A semantic change to a closed Feature first
  requires this explicit reopening; changed criteria or inputs need current
  evidence before another acceptance and closure.

### AC2 coverage, revalidation, and close journal

- Acceptance covers every current criterion, every completed Task's attributable
  implementation attempt and current linked check references, and every agreed
  Increment with at least one linked Task. A Feature having other Tasks does not
  cover an empty Increment. `close_readiness: BLOCKED` means an objective gate
  remains (for example, missing Increment coverage, incomplete work, stale
  mandate, pause, unresolved attempt, or missing current evidence); do not accept
  or close. `ACCEPTANCE_REQUIRED` and `ACCEPTANCE_STALE` mean objective gates
  are clear but a current explicit acceptance is absent or no longer matches.
  With clear close intent, accept at the current revision, reread status, and
  close only against the exact current acceptance when readiness is `READY`.
  `CLOSED` records lifecycle history; it does not promise that evidence remains
  current after later input drift.
- A criterion-only definition change makes its prior check historical and the
  old mandate stale. After exact Markdown reconciliation and explicit
  replacement of that mandate, Core may retain an attributable prior successful
  implementation report for the same unchanged Task when its observed input
  scope is still available and current. This does not invent another attempt:
  the Task becomes complete only with a fresh current check under the
  replacement mandate, and acceptance binds the original attempt plus that new
  check. Legacy attempts without the required observed input scope, or attempts
  whose inputs changed, cannot be carried forward this way; reimplement as
  needed. Historical checks lacking the current Task-definition binding are
  likewise not fresh.
- A `CORRECTION` Feature may have no Increments, so a bounded direct correction
  does not need an artificial Slice or Increment to satisfy coverage.
- Closure uses the existing publication journal. Once a closure candidate is
  admitted to that journal, recovery completes that historical `CLOSED`
  transition even if unmanaged application inputs drift afterward; the
  recovered Feature can therefore be `CLOSED` while its check is stale and its
  acceptance is consumed. The journal makes an admitted Core transaction
  recoverable; it is not a universal compare-and-swap or global writer for
  arbitrary editors. The Core lock coordinates cooperating continuity
  transactions, while an editor can still race the final check/replace boundary.

The focused composed packaged fixture
[`test_composed_all_plugin_executes_one_mandate_through_protocol_and_core`](../tests/test_opencode_integration.py)
exercises blocked acceptance for an uncovered agreed Increment and takes a
criterion-only replacement through current revalidation, explicit acceptance,
and closure without replaying its original attempt. These deterministic Core
and adapter fixtures use temporary files and simulated host permission/session
behavior; they do not establish a live OpenCode permission-dialog,
browser-rendering, or LLM-judgment result, and no such native evidence is
claimed here.

## Cross-cutting mode, document, and persistence contract

- `specify` is the only initializer for a fresh root. The presence of legacy
  `.evospec/state.json`, including a corrupt or symlink marker, blocks
  initialization without reading, rewriting, recovering, or deleting the
  legacy tree. There is no State fallback, migration, mode switch, or mixed
  authority. Composed state that is corrupt or mixed also fails closed.
  Managed paths are repository-bound and reject symlink/escaping targets.
- `.evospec/continuity.json` (schema 1) owns operational state: revision,
  Feature directory/status/cycle, selection, Task-attempt state/history,
  active checkpoint, checks, close/reopen history, pauses, stable IDs,
  per-Feature current implementation mandates and replacement history, Task
  lifecycle-event history, semantic and byte digests, typed identity metadata,
  and any pending
  publication journal. It does not duplicate current Feature/plan/Task
  definitions.
- Ordinary Markdown is the direct human authority under
  `specs/README.md` and `specs/NNN-<slug>/{spec,tasks}.md`, with `plan.md` and
  `decisions.md` only when useful. New documents use headings, prose, list
  fields and small stable-ID markers, not a fenced full-JSON authority block.
  Existing JSON-in-Markdown documents are legacy input accepted only by the
  explicit, permissioned `upgrade_markdown` transition.
- A Feature requires at least one criterion and Task and may have up to 100
  ordered optional Increments. Tasks link to current criteria and may link to
  an Increment and earlier Tasks as dependencies. Selection is session-local
  with a worktree default; it does not create an independent execution slot.
- `status` and `tasks` parse without writing. The projection reports semantic
  edits, formatting/notes drift, generated-checklist drift, and
  identity/reference conflicts separately. A semantic edit or identity
  conflict is never projected as accepted Feature state or evidence. A changed
  checkbox is only generated-region drift; it never records Task progress.
- Adopting human definitions requires explicit `reconcile` at the current
  revision and exact Feature ID. Existing IDs are immutable. New
  criterion/increment/Task/decision declarations use typed aliases such as
  `C-new-filter` or `T-filter-task`; linked references must be complete and
  unambiguous. Removals require the exact `retire_ids` set and IDs are never
  reused. Semantic edits to a closed Feature require
  `reopen_feature_id` equal to that Feature ID and append normal reopen
  history. Read-only status never triggers reconciliation.
- A clean older Composed JSON-in-Markdown fixture can transition only on
  explicit `upgrade_markdown`. It refuses dirty or mixed document formats and
  never migrates legacy `.evospec/state.json`. It preserves attempts, checkpoints,
  checks, decisions and closure history. Historical checks lacking a
  task-definition digest remain historical and not fresh; reverify before
  relying on them.
- The README Feature index and the Tasks checklist are generated projections;
  index replacement preserves bytes outside its marker block. Core uses the
  same root lock and journal for Markdown and the operational index. When a
  detected editor race conflicts with a journal read set, no state revision
  is published and manual reconciliation is required. Filesystem editors do
  not participate in the lock: an edit racing after the final recheck may be
  observed only on the next read, where digest validation fails closed.
- Each read/modify/publish continuity transaction holds the root-keyed shared
  persistence lock across load, validation, and commit. The process lock uses
  `msvcrt.locking` on Windows and `fcntl.flock` on POSIX alongside an
  in-process reentrant lock. Its lock file is in the platform temporary
  `evospec-state-locks` directory. It coordinates protocol writers, not
  arbitrary filesystem effects, a scheduler, or a distributed lock. The
  [`separate-process regression`](../tests/test_continuity.py) checks that two
  same-revision writers produce one commit and one `STALE_REVISION`.
- A commit journals candidate state and intended document bytes/digests before
  publication. The exact serialized state and pending journal each fit the
  4 MiB recovery bound; writes preflight their serialized size. Recovery
  checks the serialized journal and final state, then validates every
  destination against its prior or intended digest before replacing any
  document. It resumes only missing writes and stops with
  `DOCUMENT_DIVERGED` on a third version. For a conflict, read-only `status`
  returns `publication_recovery` with an opaque `pubres-v1-<sha256>` token,
  the complete exact `conflict_paths`, and previews for at most eight paths
  (each capped at 4096 characters, with truncation and omission counts). Plain
  `resume` never discards a third version. Only an explicit user choice to
  preserve current bytes may use permissioned `resume` at that exact status
  revision with both `publication_resolution` and the full exact unique
  `preserve_current_paths` list (1–4001 paths). Core rechecks the token and
  refuses a preserved document if queued IDs, links, or immutable decisions
  would be lost; merge queued canonical Markdown first and refresh status.
  Successful preservation drops only those paths from the pending write set
  and retries remaining old/intended writes. It is not semantic acceptance,
  verification, Task completion, or Feature closure; refresh status and
  separately reconcile an explicitly requested human definition change with
  the exact Feature ID. Never edit the operational JSON or infer/guess a token.
  Each managed Markdown write is limited to 512 KiB. These Core recovery
  behaviors and the adapter's ordinary permission route have deterministic
  tests; they do not establish live OpenCode permission or native-host
  qualification.

## OpenCode commands and protocol

The packaged OpenCode V2 integration exposes the dedicated
`evospec_continuity` tool and fourteen composed commands:

| Command | Core operation | Use |
| --- | --- | --- |
| `/evospec.constitution` | `constitution` | Consult current terms without writing; show history only on request. For explicit creation or amendment, check affected work with `status` and propose the change. Record only after the host observes a separate, exact confirmation and independently permits the write. |
| `/evospec.adopt` | `adopt` | Start with read-only discovery. Propose exact historical adoption; record only after the host observes a separate, exact confirmation and independently permits the write. Retrieve adopted history on demand. Preserve originals and the prior framework; no implicit cutover or cleanup. |
| `/evospec.specify` | `specify` | Opt in on a fresh root or add a Feature in composed mode. |
| `/evospec.clarify` | `clarify` | Record a question and its decision. |
| `/evospec.plan` | `plan` | Record the selected Feature's plan. |
| `/evospec.tasks` | `tasks` | Read the queue (empty request) or add a Task linked to current IDs. |
| `/evospec.implement` | `implement` | Default to all agreed eligible work; a natural target narrows scope. Checkpoint before effects, report afterward, and re-query scoped Tasks dynamically. |
| `/evospec.use` | `use` | Read selection (empty request) or explicitly change session/worktree Feature selection. |
| `/evospec.change` | `change` | Amend a Feature or create a correction. |
| `/evospec.status` | `status` | Read the Composed projection; there is no legacy fallback. |
| `/evospec.verify` | `verify` | Run and record one criterion's supported check. |
| `/evospec.pause` | `pause` | Persist a pause, optionally with a detour/return Task. |
| `/evospec.resume` | `resume`, `reconcile`, `upgrade_markdown` | Resume or recover; explicitly adopt human Markdown edits or explicitly upgrade clean older Composed JSON-in-Markdown. |
| `/evospec.close` | `close` | Request closure when Core's current guards pass. |

All operations use the same provider-neutral request envelope:

```json
{
  "action": "continuity",
  "operation": "status",
  "expected_revision": null,
  "session_id": "<host-supplied session>",
  "data": {}
}
```

For a mutation, supply the revision just read; stale revisions fail rather than
being silently replayed. OpenCode supplies the session identity. Empty
`status`, `tasks`, and `use` calls are read-only; selection with a Feature ID
is a mutation. Mutating operations and checks pass through the dedicated
adapter's ordinary OpenCode permission boundary. Permission is independent of
Feature acceptance and does not establish that a permission dialog appeared or
that a human approved it.

### Verification input freshness

- `/evospec.verify` requires the current Feature, criterion, and a Task linked
  to that criterion. After the allow-listed descriptor and ordinary host
  permission gates, the adapter asks Core for `input_snapshot` at the current
  revision immediately before and after the test. It submits those Core
  snapshots with the actual process exit code and output digest; callers do
  not supply snapshots or results. Core checks both snapshots against each
  other and a fresh scan when admitting the receipt. A missing/invalid
  snapshot, input mismatch, unlinked Task, or revision drift cannot create a
  fresh passing check. The receipt records the observed input scope, Task ID,
  criterion digest, descriptor, exit code, and output digest.
- The effective `continuity-root-input-v1` scope includes regular files and
  directory entries throughout the canonical repository root, whether Git
  tracks or ignores them. It excludes root `.git` and `.evospec`,
  `specs/README.md`, exact managed-document paths in the current continuity
  state, and the directory entries for those managed Feature folders. Other
  repository inputs remain in scope. The digest binds sorted normalized
  relative file paths and content SHA-256 values, plus sorted normalized
  directory paths and presence. Core applies the base scanner's limits of
  50,000 files, 100,000 entries, 1 GiB total file bytes, and depth 128; it
  rejects unsafe entries and fails if the two scans are unstable or differ.
- This is trusted-local operational freshness evidence, not an OS sandbox or
  proof that arbitrary test code has no hidden dependency or read.

## Bounds and operational limits

- State schema is exactly `1`; the serialized state and pending journal are
  each limited to 4 MiB on write and recovery. The reader reads at most the
  bound plus one byte to reject oversize input. Each managed Markdown write is
  limited to 512 KiB.
- The model allows up to 1,000 Features, 1,000 Tasks per Feature, 200 criteria
  per Feature, and 100 Increments per Feature. `clarify` rejects an append when
  the existing decision list already has 1,000 entries; `pause`/`resume` detour
  entries also use that list but have no separate count cap. Each Feature needs
  at least one criterion and one Task.
- Text limits are UTF-8 byte limits: Feature title 2,048; outcome 8,192;
  criterion description 2,048; plan 16,384; Task title 2,048 and description
  4,096; clarification question/decision 2,048; Task checkpoint 2,048 and
  report 4,096. Newline, carriage return, and tab are accepted only for
  explicitly multiline fields; NUL and unsupported controls are rejected.
- History is retained; the implementation defines no pruning, archive, or
  schema migration operation for this MVP. The 4 MiB bound is not a guarantee
  of indefinite growth: over-bound writes are rejected and recovery fails
  closed rather than silently truncating history.
- The OpenCode verifier accepts only the two declared check kinds and their
  constrained target forms. A check is tied to current Core context, linked
  Task, Core input snapshots, and ordinary host permission; it is not a
  sandbox against arbitrary same-user code.

## Implementation map

- Provider-neutral dispatch: [`agent_protocol.py`](../evospec/agent_protocol.py)
  and [`agent_protocol_schema.py`](../evospec/agent_protocol_schema.py).
- Public application facade:
  [`workflow.py`](../evospec/workflow.py).
- Composed synchronization, dispatch, mutations, reconciliation, and
  orchestrated publication:
  [`continuity.py`](../evospec/continuity.py).
- Read-side status and diagnostic projections:
  [`continuity_status.py`](../evospec/continuity_status.py).
- Pure lifecycle rules and domain digests:
  [`lifecycle.py`](../evospec/lifecycle.py); state validation:
  [`domain.py`](../evospec/domain.py).
- Markdown codecs:
  [`continuity_documents.py`](../evospec/continuity_documents.py).
- Persisted effects and coordination (revision/CAS checks, atomicity, pending
  journals, and recovery):
  [`persistence.py`](../evospec/persistence.py).
- Packaged OpenCode route and user guidance:
  [`plugin`](../evospec/resources/opencode/plugins/evospec/index.ts),
  [`skill`](../evospec/resources/opencode/skills/evospec/SKILL.md),
  and [`continuity tests`](../tests/test_continuity.py).

The audited source commit
[`b4c6090`](https://github.com/Edulynch/OpenCode-EvoSpec/commit/b4c609039863fd3a5a018a886ccfa9409e0b3c7c)
had a successful hosted push CI run
([45733307123](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/45733307123));
a separate PR-event result was not observed. That run applies to that exact
commit, not later working-tree changes. The reported OpenCode v2.4.1 E2E was
blocked because the local service `/api/info` returned
`Authentication required`; the Ubuntu real-browser gate was blocked for lack
of a verified process boundary, and Linux/Windows runner smokes were omitted.
These deterministic and hosted results do not establish live M1–M7 success,
native permission qualification, or a published release. The integration
boundary and outstanding qualification are tracked in [`opencode.md`](opencode.md);
the evidence summary is in [#72 comment 7179636311](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72#issuecomment-7179636311).
