# AC4.R1 — Composed-only retirement mini-spec

**Status:** Owner-approved AC4.R1 disposition; source retirement was merged
through [PR #81](https://github.com/Edulynch/OpenCode-EvoSpec/pull/81) at merge
SHA `b5c352083ea474de0a2e57e301fa70b633e1af60`. The owner-selected post-merge
`phase4c-validation.yml` push run on `master`
[46330816787](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/46330816787)
completed successfully for that merge SHA, not former PR head
`3a7f5ba773d9fd6885dc5d0c17e4581ea60bc46d`. The historical review and
correction-SHA statements below retain their original scope. This does not
establish native-host qualification or a release.

## Decision and authority boundary

Retire the legacy `.evospec/state.json` authority model with its `State`
workflow, rather than migrating it into Continuity. Also retire both
`request_scoped_objective` variants: the static-heading lane and the
personal-task browser lane, including its dedicated Windows browser gate and
optional browser extra. The owner-selected direction is recorded in the AC4.R1
decision at [#70](https://github.com/Edulynch/OpenCode-EvoSpec/issues/70#issuecomment-7261022609)
and [#70](https://github.com/Edulynch/OpenCode-EvoSpec/issues/70#issuecomment-7260923480),
read with current context in [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72).
It supersedes the earlier migration policy in [#64](https://github.com/Edulynch/OpenCode-EvoSpec/issues/64);
retain the applicable safety guarantees established in [#66–#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/66).

| Before AC4.R1 | Selected after AC4.R1 |
| --- | --- |
| The package contains the separate `State` lifecycle and schema-5–24 authority alongside Composed continuity. | Composed continuity is the sole supported workflow authority: schema-1 `.evospec/continuity.json` plus managed Markdown, through Core. No State reader/writer, fallback, or migration path. |
| OpenCode offers a dual-mode dispatcher, seven State-era slash commands, and the dedicated request-scoped objective tool. | OpenCode offers only `evospec_continuity` and the twelve Composed commands listed below. Retire legacy tool IDs/routes, legacy-only commands/guides, and both static and browser objective variants. |
| The personal-task objective has a dedicated Windows Playwright verifier, optional `semantic-browser` install instructions, and a Windows CI browser gate. | Retire that verifier, optional extra/setup path, and its dedicated browser gate. There is no objective-specific browser proof or fallback. Ordinary Composed criterion checks remain governed by their existing allow-list and evidence contract. |
| Lifecycle and schema-upgrade writers are available through the standalone CLI. | Keep CLI `status`, `doctor`, `ui`, and integration management (`integrate`, refresh, remove); do not add standalone Composed mutation parity. Use the installed Composed workflow for authority changes. |

Before retirement, legacy `State` and its schema-5–24 codecs/recovery own
workflow state, immutable authority records, Living Specs publication, and
State-owned Semantic Locks, autonomy, parking, receipts, and verification.
The static and browser objective lanes are also separate State-era exceptions,
not Composed capabilities. After retirement, the Continuity/Composed path is
the sole supported workflow authority. Core-managed schema-1
`.evospec/continuity.json` carries workflow identity and lifecycle state;
Core-validated managed Markdown under `specs/<feature-directory>/` carries human-readable
Feature, criterion, Increment, Task, plan and decision definitions.
`specs/README.md` is the Core-maintained navigation index, not a second
authority. Continuity also owns task/mandate identity and events, input
freshness/evidence, decisions/review, acceptance/closure, root and permission
checks, CAS, journaling, atomicity, and recovery. **Do not convert legacy state,
fall back to it, or create a second runtime.** The presence of `.evospec/state.json`,
including an unreadable or symlink marker, blocks initialization without
modifying that legacy tree. Only `specify` creates fresh Composed workflow
state; reads do not initialize or recovery-write it. This is the selected
contract; source retirement is present in the draft, but final correction-SHA
CI and the other remaining qualification gates are not complete.

## Capability and dependency matrix

| Category | Concrete legacy surface / dependency | Disposition and supported boundary |
| --- | --- | --- |
| **Legacy-obsolete** | `.evospec/state.json` readers, schema codecs 5–24 and recovery; `_recover_state_with_schema`, `__publish_state_locked`; `State` and its legacy state, immutable-record, and Living Specs writers; old workflow/tools/envelopes; State-owned Semantic Locks, autonomy, parking, receipts, and verification. | Retire with `State`. No migration, compatibility fallback, or legacy write path. Preserve existing consumer bytes/tree; do not clean up consumer workflow data. For historical access, make a preserved copy manually and use a compatible old version only against that copy. No migrator is provided. |
| **Legacy-obsolete** | `request_scoped_objective`, its static-heading and `PERSONAL_TASKS_WEB` variants, dedicated `evospec_request_scoped_objective` host tool, objective receipts/status, Playwright browser verifier, `semantic-browser` extra and dedicated Windows browser CI gate. | Retire both variants and the dedicated browser gate. Do not adapt them into Composed, retain a weaker fallback, or treat ordinary criterion verification as equivalent to these removed shortcuts. Historical records remain untouched. |
| **Legacy-obsolete** | Legacy-only native templates/routes: `init`, `start`, `continue`, `review`, `converge`, `context`, and native `doctor`; OpenCode `continuation.mjs` and `LEGACY.md`. | Remove these State-only surfaces. CLI `doctor` is retained as a read-only diagnostic. Packaged sources are under `evospec/resources/`; do not hand-edit generated copies. The native installer workflow and distribution remain. |
| **Equivalent** | Continuity protocol → `WorkflowService` → `CoreService` → `continuity.execute` → `ContinuityPersistence`; schema-1 Continuity record and managed Markdown. | Retain as the supported workflow and authority path, including task/mandate identity, events, freshness/evidence, decisions/review, acceptance/closure, root/permission checks, CAS and journal/atomic recovery guarantees. Retain `evospec_continuity` and the twelve Composed commands: `specify`, `clarify`, `plan`, `tasks`, `implement`, `use`, `change`, `status`, `verify`, `pause`, `resume`, and `close`. |
| **Adapt / retain** | CLI `status`/`doctor`, query paths, loopback dashboard `/api/context` and revision events; Composed `status`/`clarify`. | Keep status, doctor and dashboard queries read-only: no initialization or recovery write. Route `status` and `clarify` only through Composed Core state. Do not add standalone CLI mutation parity. Keep `ui` and integration install/refresh/remove. |
| **Shared** | Persistence seams in `persistence.py`, `domain.py`, `lifecycle.py`, `services.py`, `workflow.py`, `agent_protocol.py`, `agent_protocol_schema.py`, and `ports.py`; shared file operations, locking, atomic replace, integration registry. | Retain only dependencies still used by Continuity/Composed and other surviving integrations. Remove obsolete State-only branches/assertions without deleting shared primitives. Preserve integration registry independence and ownership checks. |
| **Shared** | Composed JSON-in-Markdown decoder and targeted explicit `upgrade_markdown`; existing installer and distribution workflow. | Preserve. `upgrade_markdown` is an explicit upgrade for older Composed JSON-in-Markdown documents, **not** a converter for legacy State. Preserve existing integration manifest ownership, conflict handling, install/refresh/remove transaction, and distribution behavior. |

## Incompatibility, preservation, and stop conditions

- Legacy schema versions 5–24 and schema-1 Continuity have different authority,
  identity, record, and recovery models. No compatibility mapping or automatic
  migration is specified. Retaining the old tree is preservation, not support
  for opening it with the new runtime. Use an old EvoSpec version only on a
  manually preserved copy when historical access is necessary; no migrator is
  provided.
- Treat the presence of `.evospec/state.json` as a legacy marker even when it
  is a symlink or corrupt. A legacy-only or mixed directory must fail closed
  before any Composed read, initialization, decode, write, journal, or recovery.
  Do not mutate, remove, or partially recover that tree. For historical
  access, preserve a copy and use an old version only against that preserved
  copy; preservation is manual, not a migration.
- Corrupt Composed state also fails closed. Read-only status/query/doctor and
  dashboard paths do not create or recovery-write state. Only `specify` creates
  fresh workflow state.
- Composed `upgrade_markdown` is limited to clean legacy JSON-in-Markdown
  Composed documents. It does not read, convert, or rewrite `.evospec/state.json`.
- Integration-registry cleanup may remove a formerly owned retired resource
  only when it is a regular file whose digest matches the recorded digest.
  Preserve foreign, modified, symlinked, or unreadable resources; report the
  conflict and do not follow it or delete an arbitrary path.

## Review and evidence status

The [PR #81 audit comment](https://github.com/Edulynch/OpenCode-EvoSpec/pull/81#issuecomment-7264210686)
reviewed historical head `97ae320c27ef0d4ab9986617b81b722b827a6cb5` and
recorded `PASS_SCOPED_RETIREMENT`, `CORRECTIONS_REQUIRED`, and `MERGE_GO=NO`.
That disposition is scoped to its reviewed head; it is not a final review of
these documentation corrections.

The audit attributes archived Push run
[46320321173](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/46320321173)
and PR run
[46320325509](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/46320325509)
to the earlier draft evidence. It notes skipped runner-smoke jobs and no
reviewer-run tests. These historical runs do not establish CI for this
correction; final correction-SHA CI has not run. No native-host qualification,
merge, or release is claimed.

## Focused validation plan and baseline

The exact-SHA baseline is CI run
[46296028470](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/46296028470),
completed successfully at `3adff3bd39e5ed9560d3ee31ca7a3d9c8c3acbcc`.
Windows and Linux source/adapter/typecheck/installed-artifact validation,
platform bundle/installer jobs, and the release-candidate job passed. Runner
smoke jobs were skipped; Linux real-browser behavior was not established.
This is baseline evidence only, not retirement validation.

The source retirement is present in the draft. Preserve stable Composed tests
and relationship checks; final correction-SHA CI remains pending. Replace only
assertions specific to obsolete State/objective contracts, with justified
negative or surviving-path coverage. Focused evidence should cover fresh
Composed creation and routes/writers; legacy-only, mixed, stale-marker, and
corrupt-state fail-closed non-mutation; read purity; digest-guarded
integration-manifest tombstones; removal of both objective variants and the
dedicated browser extra/gate; and installed route/writer absence. Relevant
surviving coverage includes `test_continuity.py`,
`test_persistence_atomic.py`, `test_opencode_integration.py`, `test_cli.py`,
`test_dashboard.py`, `installed_runtime_smoke.py`, and platform
installer/bundle tests. The audit-attributed archived runs above are prior CI
evidence; no final correction-SHA CI result is available.

Native OpenCode host behavior remains **NOT_QUALIFIED** unless verified on a
legitimate stable host version and commit using the user's already selected
model. Model-free CI bundle/adapter evidence does not establish live native
host execution.
