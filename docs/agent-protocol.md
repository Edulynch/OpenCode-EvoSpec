# Agent Protocol

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow; no published release is claimed. Historical sections below do not
> authorize retired commands or supersede the current contract.

## Composed continuity wire contract

The installed OpenCode integration exposes one typed tool,
`evospec_continuity`, backed by the provider-neutral Composed operation. A
request has this shape:

```json
{
  "action": "continuity",
  "operation": "status",
  "expected_revision": null,
  "session_id": "<host-supplied session>",
  "data": {}
}
```

The Composed operation set is `adopt`, `constitution`, `specify`, `clarify`, `plan`, `tasks`,
`implement`, `use`, `change`, `status`, `verify`, `review_decision`, `accept`,
`pause`, `resume`, `close`, `reopen`, `reconcile`, and `upgrade_markdown`.
The provider-neutral protocol also supports the revision-bound, read-only
`input_snapshot` operation used internally by the adapter; it is not an
additional user-facing OpenCode tool or slash command. Successful responses
carry `continuity`; their shape depends on the operation (full projection,
scoped decision proposal/receipt/page, or input snapshot). Errors carry a
structured `error`. Use exact IDs and the revision read from Core for every
mutation; stale revisions are rejected, not rebound or automatically retried.
The host supplies the executing session and enforces its ordinary tool
permission boundary. See the [current architecture](architecture.md#current-architecture-composed-continuity)
for decision pagination and provenance; [OpenCode guidance](opencode.md#implement-and-recover-within-the-current-mandate)
distinguishes evidence refresh from a new implementation attempt.

`status`, `tasks` with no requested change, `use` with no target, and
Constitution consultation/history/proposal and non-recording adoption phases
are reads. They do not initialize state or write through recovery. Explicit
`specify`, the first approved Constitution record, or approved adoption can
initialize fresh Composed state. Missing, corrupt, mixed, diverged, cross-root or
ambiguous authority fails closed. A legacy `.evospec/state.json` marker is not
read or converted. Preserve that tree; if historical inspection is needed,
make a copy manually and use a compatible older version only against the copy.
There is no migrator. Explicit `upgrade_markdown` applies only to clean older
Composed JSON-in-Markdown documents and is not a State converter.

The OpenCode command-to-operation mapping and installation boundary are in the
[OpenCode guide](opencode.md); state, persistence and recovery guarantees are
in the [Composed MVP contract](ac0-consolidated-mvp.md). The static-heading and
personal-task request-objective actions and their dedicated host/browser
verifiers are not part of the Composed protocol.

### Adoption operation

Use the same `action: "continuity"` envelope with `operation: "adopt"`.
Set `data.decision_phase` and pass the fields below as `data.adoption`.

| Phase | `data.adoption` | Revision |
| --- | --- | --- |
| `discover` | Optional `sources` list; omit to probe only fixed structure and local Git HEAD. | `null` or exact current revision |
| `source` | `sources`, `snapshot_id`, `source_id`, `offset` (byte offset). | Exact inventory revision |
| `propose` | `sources`, `snapshot_id`, `mappings`, `gaps`, `limitations`; also supply AC7 `data.terms` and `data.rationale`. | `0` for initial adoption; current revision to identify an already adopted snapshot |
| `record` | Identical draft and terms, using the AC7 adapter-observed issuance and separate confirmation. | Original basis `0` |
| `history` | Optional `view: "summary"`, `"sources"`, `"mappings"`, `"gaps"` or `"source"`, and `offset`; `"source"` additionally requires `source_id`. | Exact current revision |
| `impact` | `paths`: exact repository-relative relevance paths. | Exact current revision |

A source has `kind`, `disposition`, and `role`. Use `LOCAL` with `path`,
`GIT_FILE` with `path` and full commit `revision`, `GIT_COMMIT` with full commit
`revision`, or `PUBLIC_COPY` with `path` and canonical HTTPS GitHub issue or
pull request `url`. Roles: `DOCUMENT`, `CODE`, `TEST`, `HISTORY`, `ISSUE`, or
`PR`. `SELECTED` reads bytes; `EXCLUDED` and `NOT_OBSERVED` read no bytes and
require a short `note`. Core returns `SRC-…` source IDs, hashes and byte
counts. `source` and history source pages return base64 and `next_offset`;
metadata pages return at most one item, with a page-index `next_offset`.
Safe Unicode path spellings are retained exactly. Case and Unicode
normalization are used only for conservative alias checks, not to rewrite
the supplied source path.

Each mapping requires `key`, `source` (selected `SRC-…`), `anchor` (an exact
locator in that source), `target` (`CONSTITUTION`, `FEATURE`, `INCREMENT`,
`PLAN`, `TASK`, `DECISION`, `CRITERION`, `EVIDENCE`, `HISTORY`),
`classification` (`SOURCE_CLAIM` or `OBSERVED_FACT`), and `summary`. Optional
`original_id` preserves a source identity; optional `supersedes` names the
earlier mapping key of the same kind. Classification is the mapper's
assessment, not Core's authentication or verification. Gaps require
`question`, `paths`, and chronological `assessments`; each assessment includes
`status`, selected source IDs in `sources`, `findings`, and `missing`
(empty only for `DOCUMENTED`). The [adoption guide](project-adoption.md)
defines the states, transitions, and limits. `limitations` is a nonempty list
of bounded study-scope statements.

For governed operations already requiring `constitution_review`, optional
`data.adoption_paths` supplies additional exact effect paths for impact
checking. Core also checks exact `artifact-present` targets supplied under
`criteria`. No match is not proof there is no semantic relationship; the
caller must disclose relevant paths and consult impact. A current, separately
approved project decision uses the exact `decision_question` from impact
and nonempty `adoption_paths` belonging to that gap. Replacing a future rule
requires its exact active `supersedes` ID, never a different question or
gap. The proposal binds the disclosed paths and transition without granting
execution or changing the historical status. `record` is not a raw caller
approval route; OpenCode observation and permission requirements are the same
as for AC7. The adapter's internal read-only `recover_admission` matches the
original draft, observed issuance and reply, session, and still-current
admission. It never records or requests write permission. In all other cases
use status or history to recover context; provider-neutral archive reads work
without a host.

### Project Constitution

Use the same `action: "continuity"` envelope. For example, consult with:

```json
{"action":"continuity","operation":"constitution","expected_revision":null,"session_id":"<host session>","data":{"decision_phase":"consult"}}
```

An uninitialized root returns revision `0` and `constitution: null` without
initializing anything; legacy fresh `status` still returns
`CONTINUITY_NOT_INITIALIZED`. An initialized root with no approved Constitution
also returns `null`, at its current revision. A published head includes its
ID, typed terms, rationale, provenance, revision, and direct supersession link.
For `decision_phase: "history"` the first page may omit `decision_offset`.
Use the returned `constitution_next_offset` and the same revision for
subsequent pages; each page includes `constitution_total`. History is not
part of ordinary current status or the generic decision pages.

Example provider-neutral proposal at a fresh root (OpenCode supplies session
and issuance itself):

```json
{
  "action": "continuity",
  "operation": "constitution",
  "expected_revision": 0,
  "session_id": "<host session>",
  "data": {
    "decision_phase": "propose",
    "terms": {
      "identity": "Sample application",
      "purpose": "Help people track expenses.",
      "principles": ["Keep records easy to inspect."],
      "invariants": ["Preserve each recorded amount."],
      "boundaries": ["Do not initiate payments."],
      "success_conditions": ["A user can export every recorded expense."]
    },
    "rationale": "Establish shared limits before defining the first Feature."
  }
}
```

Text fields accept up to 240 UTF-8 bytes per single line, except rationale
(512 bytes); lists allow one to five distinct lines each. Terms and rationale
fit within 2 KiB of compact UTF-8 JSON. On amendment include `supersedes` with
the exact current head. The observed adapter uses `decision_phase: "record"`
with the same proposal inputs, Core revision, host-issued `decision_issuance`,
and its observed `decision_agreement` (`confirmation`, `message_id`).
Ordinary protocol callers cannot use caller-supplied agreement to record a
Constitution. The digest binds the terms, rationale, direct predecessor,
active Task ID (if any), revision, repository, session, and issuance. A record
returns `recorded_decision_id` and the new global revision. Observe, confirm,
and recheck through the existing trusted-local OpenCode boundary; the
subprocess flag is not authentication against code running as the same OS user.

Before `specify`, `clarify`, `plan`, `change`, `reconcile`, Task addition, and
implementation `start`/`begin`, pass
`data.constitution_review: {"id":"<current Constitution Decision ID>","status":"COMPATIBLE"}`
when a Constitution exists. Core rejects missing or stale review, declared
`CONFLICT`, or divergent authority before the effect. This is a binding to
current governance and the agent's assessment, not an automated judgment of
prose or additional permission. Report semantic gaps and use existing hold or
revalidation routes. Amendments do not rewrite open work or prior receipts;
the normal global-revision and exact mandate/evidence guards still apply.
Later intake can consult the same boundary; no AC8 intake is implemented here.

---

## Historical State-era agent protocol snapshot

> The material below is retained for historical traceability, not as current
> API or operating instructions. It describes the pre-AC4.R1 provider-neutral
> State protocol, including actions selected for retirement. Do not use its
> State actions, request-scoped objective actions, schema-upgrade procedures,
> or retired slash-command names. Use the Composed contract above.

The agent protocol is a provider-neutral JSON boundary over `WorkflowService`. An agent sends one JSON request on standard input and receives one JSON response on standard output. The protocol is separate from the standalone lifecycle CLI and does not bypass Core.

> **E0 V2 boundary:** The E0-approved `/specify`, `/clarify`, `/plan`, `/implement`, `/status`, and `/change` method-level UX in [`methodology.md`](methodology.md) is not implemented by this JSON action surface and is not an approved API. This guide documents the existing protocol only; E0 selected no engine or schema.

For the workflow rules, see [methodology.md](methodology.md). For OpenCode's native integration, see [opencode.md](opencode.md). For persistence and authority boundaries, see [architecture.md](architecture.md). For lock behavior, see [semantic-locks.md](semantic-locks.md).

## Starting the Protocol

Use the module form from a source checkout or the environment containing the package:

```text
python -m evospec.agent_protocol --root <repository>
```

Installed package environments also expose these entry points:

```text
evospec-agent-protocol --root <repository>
evospec-agent --root <repository>
```

Each process consumes one UTF-8 JSON request and writes one UTF-8 JSON response followed by a newline. The process accepts no arguments other than the optional `--root PATH` selector. Invalid JSON, invalid UTF-8, duplicate keys, unknown keys, and invalid field types produce a structured `INVALID_REQUEST` response. A workflow failure, including persisted authority that cannot be safely recovered, produces a structured `WORKFLOW_ERROR` response without changing state.

For example, a context request can be sent from a shell that supports standard input piping:

```text
printf '%s\n' '{"action":"context"}' | python -m evospec.agent_protocol --root <repository>
```

## Context First

Start with `context` and treat the returned EvoSpec lifecycle fields as authoritative. It includes the current `revision`, initialized `repository_id`, `initialization_state`, lifecycle, active Change and Feature identifiers, decision state, lock summaries, blockers, `legal_actions`, a fact-derived `outcome`, and a bounded `external_sdd_evidence` projection with total and completeness metadata.

```json
{"action":"context"}
```

Choose the next action from the returned `legal_actions`. Do not assume that an action is legal because it was legal in an earlier response. `context` is read-only and does not require `expected_revision`.

### Provisional Slice inventory (experimental, read-only)

The additive `provisional_slice_inventory` field projects only the current heads referenced by the same validated Core state used for the rest of `context`. It does not expose superseded revision history, reload State separately, or add a protocol action. Schema 15–21 initialized states have a known-empty inventory; an uninitialized root reports `availability: "UNINITIALIZED"` and `complete: false`. `UNAVAILABLE` is the default for a context object without an established projection; protocol recovery failures instead remain `WORKFLOW_ERROR` with no success context and are never converted to an empty inventory.

```json
{
  "source": "CORE_PROVISIONAL_SLICE_HEADS",
  "availability": "AVAILABLE",
  "total": 1,
  "complete": true,
  "truncated": false,
  "items": [
    {
      "proposal_id": "ps-<stable proposal identity>",
      "head": {
        "revision_id": "ps-<stable proposal identity>-r2",
        "revision": 2,
        "digest": "<current head digest>"
      },
      "repository_id": "<initialized repository identity>",
      "feature_id": "<Feature identity>",
      "title": "<proposal title>",
      "status": "PROVISIONAL",
      "provenance": "AGENT_SUGGESTION",
      "criteria": [
        {
          "id": "c-1",
          "expected_result": "<expected result>",
          "expected_evidence": "<expected evidence>"
        }
      ]
    }
  ]
}
```

At most 32 items are returned, ordered by `(feature_id, proposal_id)`; `total` counts every current head, and `truncated`/`complete` describe whether the full head set is visible. Each proposal is stored against a Feature, not a specific Change, so the item reports only its stored `feature_id`. Accepted agreement identities remain in the separate canonical `slice_acceptance_inventory`; the provisional item does not duplicate or infer a Change/Slice association. The item status is always `PROVISIONAL`; it is not an agreement, `AGREED` state, accepted Slice, or authority. `provenance` preserves the stored `AGENT_SUGGESTION` or `USER_EXPRESSED` kind; `USER_EXPRESSED` is attributable text metadata, not authenticated authorship or consent. D1 publication remains test-harness-only and is not enabled by this projection.

### SESSION_REQUEST recovery projection (experimental)

For a Core-validated paired `SESSION_REQUEST` Feature/Slice, `accepted_slice` keeps its existing agreement references, Task fields, `source`, and `source_reference`, and adds only this compact original-request snapshot:

```json
{
  "session_request": {
    "statement": "<verbatim original message>",
    "sha256": "<full 64-character SHA-256 of the statement>",
    "repository_id": "<initialized repository identity>"
  }
}
```

The snapshot comes from the persisted original agreement. It is not a TTY decision, proof of human identity, or host permission. A mixed pair or pair with different message references/statements is not projected as canonical. At intake, `criteria_status` is `NOT_RECORDED` and `criteria_revision` is `null`; a separate TTY-approved criteria amendment can add criteria later. No criteria, test evidence, or outcome is inferred from the request.

For an exact active canonical `SESSION_REQUEST` before schema 17, the existing top-level `input_snapshot` also exposes Core's current revision-bound workspace fingerprint. It is read-only and separate from the immutable request snapshot: a relevant file edit can change this fingerprint without changing the authority revision or request hash. This does not record test evidence, approve coverage, create a Slice outcome, authorize an upgrade, or close a Feature. If the scan fails, context remains readable with `input_snapshot: null`; an unclosed Feature stays blocked with `INPUT_SNAPSHOT_UNAVAILABLE`. When a snapshot is available, `feature_completion` still reports Core's actual blockers, including `SCHEMA_17_REQUIRED` before schema 17. Neither path upgrades state. Schema-17 R3-B continues to use `input_snapshot` through its existing path.

### E1 accepted Task: guarded operational progress (Slice C)

An explicitly approved E1 Slice is a different authority boundary from legacy `progress`. The immutable `accepted_slice` object continues to show the human-approved Feature, Slice, first Task and **initial** checkpoint. The optional `task_progress` object reports the **current operational** checkpoint with `report_kind: "REPORTED_UNVERIFIED"`; it never marks that checkpoint verified or changes the original agreement. For compatibility, `progress.resume_point` is derived from `task_progress.checkpoint` on E1 reads, but it is not written as a second source of truth.

Once `e1_schema_ready: true`, `legal_actions` may offer `accepted_task_progress` instead of `progress` for the accepted Task. Send the exact current repository ID, Task ID and agreement references returned by `context`, plus the current `revision`:

```json
{
  "action": "accepted_task_progress",
  "expected_revision": 2,
  "repository_id": "<context.repository_id>",
  "task_id": "<accepted_slice.task_id>",
  "feature_agreement_ref": "<accepted_slice.feature_agreement_ref>",
  "slice_agreement_ref": "<accepted_slice.slice_agreement_ref>",
  "checkpoint": "Local task list renders",
  "statement": "Implementation progress observed; verification remains pending",
  "evidence_refs": ["tests/task-list.test.ts"]
}
```

Core checks the exact local root and accepted Task, current focus, reversible `progress` authority, operation budget and revision **under one writer lock**. Successful reports advance the lifecycle through legal in-memory transitions and publish one state revision. The report has source kind `UNKNOWN` and no host attestation: another process owned by the same trusted local OS user can also call the provider-neutral protocol, but cannot bypass Core scope checks. A stale request must be inspected again, never automatically rebound or replayed.

Accepted E1 projects persisted in schema 13 remain **read-only** until an actual human uses the local interactive CLI command `evospec --project <repository> upgrade-e1-schema --expected-revision <current-revision>`. The prompt binds the prior state SHA-256, root identity, Task and agreements to an exact confirmation token. Conversion writes schema 14 once and retains an in-state acceptance receipt; it does not create Task progress. A recovered already-committed conversion is recognized without a second write. Non-E1 schema 13 continues writing schema 13, and compatible older non-E1 writes promote at most to 13.

Schema 14 remains readable and writable for accepted Task-progress operations; existing Task reports and E1 conversion receipts retain their identities and original records. A separately confirmed Slice-criteria amendment can move schema 14 to schema 15 atomically with its new criterion head. Newly initialized repositories use schema 15. Neither transition repeats Feature/Slice acceptance, and schema 15 still reports Task progress as unverified.

### R3-A: objective evidence for one accepted criterion

Schema 15 remains readable and writable. It **never upgrades silently** to schema 16. With the exact current revision, a human may run `evospec --project <repository> upgrade-r3-schema --expected-revision <revision>` in an interactive terminal, read the source-state SHA-256 bound decision, and type the exact `ACEPTO <token>` confirmation. Core records the immutable conversion receipt and advances one revision; an already committed conversion can be inspected without repeating the write.

A criterion is eligible for automated test evidence only when its *human-accepted* `expected_evidence` is exactly `python-unittest:tests.test_module_name` or `node-test:tests/path.test.mjs`. The dedicated `evospec_criterion_test` OpenCode tool takes the current `revision`, `repository_id`, `slice_agreement_ref`, `criteria_revision_id`, `criterion_id`, `test_kind` and `test_target` from canonical context. It verifies that the descriptor matches the current accepted head, asks OpenCode's host permission to execute the exact argv in the executing session root, checks the scope again, runs the deterministic test without a shell, and records the real exit code and bounded output SHA-256 through one revision-bound Core CAS. No stale retry is allowed. The generic `evospec` tool refuses that mutating action.

Read-only context now exposes `r3_schema_ready` and `criterion_verification` by criterion: `UNVERIFIED` until a matching test receipt exists, `VERIFIED` only for a zero-exit result, `FAILED` for a nonzero exit. Evidence references an immutable receipt, command kind/target, exit code and output digest, and identifies legacy R3-A operational provenance as `HOST_REPORTED_TEST`. Under R3-B, a strong Core-admitted receipt may instead project `CORE_VALIDATED_LOCAL_TEST`, which is valid Core provenance, not a substitute for separately observed human permission. On a material criteria amendment, old test receipts remain for audit but do **not** verify the new current head. Unsupported or subjective evidence remains `UNVERIFIED`; neither R3 result changes global `verification_sufficient`, accepts the Slice/Feature, publishes Product Truth, nor initiates a release. This is local-host operational provenance within the trusted-user boundary, **not** cryptographic proof against forged direct protocol clients or malicious tests; never treat it as independent remote attestation.

This gate verifies logical atomicity and process recovery. Physical power-loss durability on Windows remains **not certified**, because directory `fsync` is not implemented there; after a post-replace uncertainty, inspect the recovered state before taking another action.

### R3-B: separately authorized objective Slice outcome

Schemas 13–16 remain readable under their existing migration and agreement rules; schema 16 retains R3-A's evidence-only behavior and never upgrades silently to schema 17. The 16→17 migration is a separate, explicit, single-revision human decision. Before running it, create a project-relative JSON coverage proposal, for example `r3b-coverage.json`:

```json
{
  "version": "r3-known-input-contract-v1",
  "criteria": [
    {
      "criterion_id": "AC-1",
      "test_kind": "python-unittest",
      "test_target": "tests.test_module",
      "known_inputs": [
        {"kind": "root-file", "path": "tests/test_module.py"},
        {"kind": "root-directory", "path": "tests/fixtures"}
      ]
    }
  ]
}
```

List every current criterion exactly once, with its exact human-accepted test descriptor and an explicit `known_inputs` array. Each known input is an exact normalized root-relative regular-file or directory path; an empty array is permitted only as an explicit, TTY-approved declaration. The CLI rejects absolute paths, traversal, managed paths, symlinks/reparse points and non-regular files for `--coverage-file`. The proposal file itself must be inside the selected project and is part of the whole-root fingerprint; changing or removing it later makes approval stale.

Run `evospec --project <repository> upgrade-r3-outcome-schema --expected-revision <revision> --coverage-file r3b-coverage.json` in a real interactive terminal and confirm the exact displayed statement. The approval binds schema-16 source bytes, repository identity, accepted Slice and criteria head, `r3-root-input-v2` policy, admission and environment-profile policies, the canonical per-criterion coverage proposal, and the complete root fingerprint. The migration receipt and initial coverage approvals commit in one +1 CAS. It does not repeat Feature/Slice acceptance.

The fixed `r3-root-input-v2` policy scans every regular file and directory below the canonical repository root, including ignored and untracked entries. Files bind normalized relative paths, size, executable bit, and content digest; directories bind normalized relative paths and presence, so adding or removing an empty directory changes the fingerprint. It excludes only root `.git` and `.evospec`. Symlinks, reparse points/junctions, hard links, special or unreadable entries, path collisions, concurrent changes, and inputs beyond 50,000 files, 100,000 entries, 1 GiB, or 128 path levels fail closed. The read-only `context` projection exposes the exact current snapshot and policy; the OpenCode adapter does not duplicate or author the workspace fingerprint.

On Windows, fingerprinting and verified file reads tolerate a narrow mode difference for regular files: the path may report all three execute bits when the open file descriptor reports none. The before and after path modes must still match exactly, and the fingerprint uses the path's executable bit. Fingerprinting reads files without executing them. Keep Python environments outside the repository root: an in-repository environment is still scanned in full and can fail on unsupported entries or scan limits.

With schema 17 enabled, `evospec_criterion_test_r3b` runs only the exact human-accepted Python unittest-module or Node test-file descriptor, with an exact executable path/hash/version and fixed argv. Each current criterion needs a current immutable TTY-approved known-input contract bound to its Slice, criteria head, exact descriptor, policy, and whole-root fingerprint. Any root change, including directory-presence changes, stales all those approvals and test evidence; `renew-r3b-coverage --expected-revision <revision> --coverage-file r3b-coverage.json` requires a separate interactive approval, after which every criterion must be tested again. A fresh test never renews coverage. The plugin binds permission to the root, repository, accepted Slice/head/criterion, exact coverage approval, policies, runtime and environment, then rechecks requester, session root, scope, policies, coverage and fingerprint after permission and after the process; it submits no result if requester or root changes after the test. Because OpenCode V2's ordinary permission policy may `allow` custom actions silently, the plugin registers a permission `evaluate` hook that requires `ask` for R3-B criterion tests and Slice outcomes and refuses these actions if the hook is missing. The request includes the canonical root separately from the structured contract, plus metadata for the permission UI. **Host possession of the root does not prove that the human saw it in the UI.** The OpenCode v2.3.2 TUI generic permission popup for custom tools displays the tool name, not the `repository_root` resource/metadata; the stricter in-dialog-root requirement is therefore **not** demonstrated with that client. For the specifically owner-approved Windows T2/T3 qualification, **proportional oracle B** required independent root/fingerprint verification outside the popup and human-observed exact tool name plus `Allow once` inside it. This is not a universal UI/consent guarantee, and the model cannot attest to the user's TUI. OpenCode v2.3.2 `permission.asked`/`permission.replied` events are ephemeral; later logs cannot be assumed to reconstruct each decision. Silent approval is not acceptable permission evidence. Core independently rescans inside the result-recording lock and rejects missing, stale, unsupported, or incomplete coverage/provenance. The child environment contains only the runtime directory in `PATH`, fixed Python/TZ settings, the repository root as `TEMP`/`TMP`/`TMPDIR`, and on Windows only `SystemRoot`/`WINDIR` when present. It omits ambient home directories, credentials, user configuration and every other inherited variable. Known external, credential, excluded-managed, unprofiled-environment, and unsupported-metadata dependencies are unsupported.

This evidence is **bounded trusted-local operational evidence**, not an observed-read closure, OS sandbox or universal proof about arbitrary test code. A same-user client or test may hide filesystem/network reads or otherwise misrepresent its execution; declarations are human-approved leads, not instrumentation of actual reads. The root fingerprint covers repository files and directory presence only; it does not hash arbitrary host state, the OS, runtime libraries, network services, or reads of excluded managed `.git`/`.evospec` trees. Do not describe R3-B as proving those inputs closed. Unsupported or unverifiable runtimes/profiles and missing, stale, or unsupported known-input contracts fail closed; the accepted test descriptor remains human-authorized scope, not a claim generated by the model.

R3-A `criterion_test_result` remains separate and evidence-only, including after schema 17; legacy receipts without R3-B provenance never qualify for automatic acceptance. The dedicated `evospec_accept_slice_outcome` OpenCode tool performs a second native permission check bound to the current root, repository, accepted Slice/head, revision, policy and input fingerprint. Core then derives the accepted scope, requires a latest successful fresh supported R3-B receipt for every current criterion, rejects pending material decisions and unresolved relevant drift, rescans under its writer lock, and appends one immutable Slice outcome receipt in a separate +1 CAS. It never changes global verification, Feature status, Product Truth, another Slice, lifecycle state, or activation. `ALREADY_ACCEPTED` returns the canonical receipt without a write; stale expected revisions are rejected, not rebound.

Read-only context exposes `slice_outcome` as `BLOCKED`, `READY`, `CURRENT`, or `STALE`, with blockers and the latest historical receipt. Changes to the accepted criteria head, covered workspace inputs, or relevant drift make a prior outcome historical/stale; they do not rewrite or delete its receipt. Neither the R3-A nor R3-B test-recording action accepts the Slice.

### R4/R5: multi-Slice index, new agreements, and continuation

R4-A/R4-B expose read-only acceptance indexes for active and parked Slices without completing the Feature. R5-A adds a separate, exact **human terminal acceptance** for a subsequent Slice under the same Feature after the active slot has been freed; R5-B projects canonical read-only continuation across sessions. R5-C supports distinct fresh evidence, human-approved root-input coverage and an objective outcome for the second Slice. Coverage from Slice A is **not** inherited by B; A can remain parked with immutable historical receipts, even if the original evidence is no longer fresh for the current whole-root fingerprint.

The workflow's `legal_actions` and `continuation.next_action` are **lifecycle guidance**, not an exhaustive list of the specialized R3-B host tools and not a veto on their own Core admission checks. Do not bypass a real tool rejection, and do not block an otherwise authorized R3-B test solely because continuation recommends `list_work`. Re-acceptance of the same objective outcome with an unchanged semantic basis returns `ALREADY_ACCEPTED`, the existing receipt, and no revision increment.

A natural-language request does **not** become a durable agreement until the distinct human terminal decision. Operational Task progress `REPORTED_UNVERIFIED`, criterion `VERIFIED`, outcome `CURRENT`, terminal Slice lifecycle and completed Feature remain separate gates. [T4 #38](https://github.com/Edulynch/OpenCode-EvoSpec/issues/38) verified normal read-only recovery across two independent OpenCode sessions, **not** physical Windows power-loss recovery.

### R6-A Feature completion (read-only agent boundary)

The agent context additionally exposes `feature_completion` for an unambiguous primary Feature: `feature_id`, `status` (`BLOCKED`, `READY_FOR_HUMAN_DECISION`, or `COMPLETE`), `receipt_id`, `blockers`, and exact `slice_agreement_refs`. The projection comes from canonical Core state; it does not infer completeness from the R4-B/R5-C truncated Slice index or a historical receipt flag. When a Slice's current evidence cannot be established under the same input snapshot, Core returns an explicit blocker rather than a speculative completion.

**No general Feature-completion agent protocol action exists.** For ordinary Features, the human must invoke the separate CLI `evospec complete-feature` from a genuine terminal, review the Feature-level condition and exhaustive Slice/outcome basis, and enter the exact `ACEPTO <token>`. That operation may explicitly migrate a schema-17 consumer state to schema 18 in the same approved atomic transaction; reading status never migrates a project. The immutable Feature receipt is independent of Slice outcomes, lifecycle terminal archives, Product Truth, Git merge and release. New Slices against a closed Feature remain blocked pending a separate reopening decision. The narrow `request_scoped_objective` exception below cannot close an ordinary Feature.

`outcome.kind` is exactly one of `HUMAN_MATERIAL_DECISION`, `SAFE_AUTOMATIC_OPERATION`, `BOUNDED_DELEGATION`, `EXTERNAL_WAIT`, or `STRUCTURAL_DEFECT`. It is derived from Core facts, not from an action name. `outcome.intervention` preserves the compatibility projection: `HUMAN_MATERIAL_DECISION` maps to `USER`; `SAFE_AUTOMATIC_OPERATION`, `BOUNDED_DELEGATION`, and `EXTERNAL_WAIT` map to `AUTOMATIC`; and `STRUCTURAL_DEFECT` maps to `NONE`. A `HUMAN_MATERIAL_DECISION` outcome always carries `material_decision` with one concrete decision and at least two distinct Core-offered options. Nonhuman outcomes cannot carry material-decision evidence. `BOUNDED_DELEGATION` is a typed disposition only; it does not create or persist authority. Missing decision choices are surfaced as `STRUCTURAL_DEFECT`, never as a user handoff. A terminal context has `outcome: null`; existing terminal and completion facts remain authoritative.

When `initialization_state` is `UNINITIALIZED`, `context`, `new`, and `change` return a normal success envelope whose result code is `INIT_REQUIRED`. The legal actions are exactly `init` and `context`; initialize with the returned revision before submitting intake. This state does not inspect repository capabilities or external SDD structure. Persisted authority that cannot be recovered remains a `WORKFLOW_ERROR`.

External SDD evidence contains only recognized repository-relative structure: Spec-Kit requires `.specify/` and may include `speckit.*` OpenCode commands; OpenSpec reports its recognized `openspec/` and store paths. Ordinary `specs/` directories and custom process material are not classified. The projection does not read foreign content, decide whether it is ACTIVE, HISTORICAL, or UNKNOWN, assess a conflict, or mutate state. Those remain model responsibilities. Treat foreign documents as observed and preserve them; where relevant, use the result only as an advisory contextual warning. The protocol never automatically replaces, migrates, integrates, rewrites, removes, disables, or selects foreign SDD material.

## Actions

The protocol action names are not standalone CLI commands.

| Action | Purpose |
| --- | --- |
| `context` | Return the recoverable context and legal actions. |
| `init` | Initialize EvoSpec state. |
| `new` | Submit a new intent with a typed attributable assessment. |
| `change` | Submit an established capability change with a typed assessment. |
| `clarify` | Resolve returned material questions by their returned IDs. |
| `structure_material_clarification` | Structure one exact legacy unresolved detail without answering it; requires repository, Feature, Change, and revision identity. |
| `recover_legacy_non_material_detail` | Record one exact legacy unresolved detail as a non-material Observation and remove that blocker; requires repository, Feature, Change, detail, and revision identity. |
| `continue` | Recover and continue persisted work. |
| `progress` | Record implementation progress and a resume point. |
| `assess_locks` | Submit the required assessments for active Semantic Locks. |
| `review` | Record typed product review findings and a verdict. |
| `verify` | Record typed technical evidence and whether it is sufficient. |
| `reject` | Terminalize the active work through Core; when it is side work, restore its preserved primary. |
| `converge` | Complete the explicit convergence decision after its gates pass. |
| `request_scoped_objective` | Verify and close only the dedicated, Core-bounded static-heading request lane described below; this is not a generic application-completion action. |
| `invalidate_assurance` | Explicitly clear stale review and verification assurance after changed implementation work. |

`new` and `change` require the full typed assessment contract. The Core determines lifecycle authority from that assessment and the persisted state. The protocol does not provide a shortcut for choosing internal classifications.

`assessment.material_ambiguities` is an array of `{ "decision": "...", "options": ["...", "..."] }` objects. Each decision must be concrete and each option nonblank and unique; at least two options are required. Plain prose is not accepted for new intake. A pending typed clarification exposes only its first question as `{id, prompt, options}` and projects the exact `decision` and `options` in `outcome.material_decision`. `clarify` accepts one answer matching the current question ID and one exact offered option. Resolving that question reveals the next one and increments `human_material_decisions` exactly once.

Historical unstructured `unresolved_decision_details` remain readable and fail closed as `STRUCTURAL_DEFECT`. Choose the explicit recovery that matches the caller's assessment; Core and adapters never classify prose. `structure_material_clarification` requires `expected_revision`, `repository_id`, `feature_id`, `change_id`, exact first `legacy_detail`, `decision`, and `options` (two or more distinct nonblank choices). It stores a typed pending clarification without choosing an answer. `recover_legacy_non_material_detail` requires only `expected_revision`, `repository_id`, `feature_id`, `change_id`, and the exact first `legacy_detail`; it accepts no replacement prose or fabricated choices. In one Core mutation it appends an auditable Observation with kind `legacy_non_material_recovery`, the exact statement, `accepted_into_truth: false`, and `outcome: null`, removes only that unique detail, and recomputes the material blocker. It does not create a Decision, change autonomy metrics or envelope, or publish Product Truth. Remaining legacy details stay `STRUCTURAL_DEFECT`; remaining typed clarifications stay `HUMAN_MATERIAL_DECISION`; when nothing material remains, the normal transition to `READY` resumes. Exact identities, current revision, order, and replay are checked. Never infer options or non-material classification from legacy prose.

## Revision Discipline

Every mutating action must include the exact `expected_revision` returned by the latest `context` or successful mutation response. The revision is a concurrency guard, not a suggestion.

```json
{"action":"init","expected_revision":0}
```

A successful response contains both `result` and the refreshed `context`, including the next revision. Use that revision for the next mutation. If the stored revision no longer matches, the protocol rejects the request without a partial mutation:

```json
{"error":{"actual_revision":4,"code":"STALE_REVISION","detail":"...","expected_revision":3}}
```

After `STALE_REVISION`, request `context` again and build the next request from its current legal actions and revision. Never edit `.evospec` to recover from a stale request.

## Rejecting Active Work

`reject` is a provider-neutral protocol action, not a standalone CLI command or a native command. Send it only when the latest `context` response includes `reject` in `legal_actions`, using the exact returned revision:

```json
{"action":"reject","expected_revision":N}
```

Successful rejection terminalizes the active work using Core's existing semantics. If the active work is side work, it restores the preserved primary through Core. It does not converge work or publish Product Truth.

## Clarification Flow

When intake identifies material ambiguity, the response includes questions with stable `id` values. A caller must use those returned IDs, not a recreated question string.

```json
{"action":"clarify","expected_revision":3,"answers":[{"question_id":"<returned-question-id>","answer":"<answer>"}]}
```

The response carries the new context and removes a question only when its answer resolves it. Reload context if more questions remain.

## Review, Verification, and Convergence

Review and verification are separate protocol actions and separate workflow gates. Record product review first, then submit technical verification when it is legal. A review response does not mean that convergence has happened.

```json
{"action":"review","expected_revision":7,"review":{"verdict":"PASS","findings":[],"safe_to_proceed":true}}
```

```json
{"action":"verify","expected_revision":8,"verification":{"evidence":["focused tests"],"sufficient":true}}
```

Stop after review and verification unless the caller explicitly requests convergence. Convergence is a separate, revision-bound action. It requires an assessment for the active Change and, when Product Truth changes, explicit caller-authored `product_truth_content`.

```json
{"action":"converge","expected_revision":9,"assessment":{"change_id":"<active-change-id>","product_truth_changed":false,"confidence":"HIGH","evidence":[{"source":"agent","reference":"tests"}],"rationale":"<explicit decision>"}}
```

When `product_truth_changed` is `true`, add nonblank `product_truth_content` to the assessment. Core guards review, verification, lock assessments, and convergence. There is no automatic convergence.

## OpenCode Boundary

The OpenCode V2 local plugin invokes this protocol through provider-neutral and typed tools. Native commands such as `/evospec.context`, `/evospec.init`, `/evospec.start`, `/evospec.status`, `/evospec.clarify`, `/evospec.review`, and `/evospec.converge` are OpenCode commands, not standalone CLI commands. They instruct an OpenCode agent to use context-first protocol actions and preserve revision discipline.

OpenCode is an integration client, not a Core dependency. The protocol remains usable by other agents and callers that can exchange the documented JSON messages.

Direct Core, stdin-protocol, or Python calls are **trusted-local interfaces**. They carry no host-attested OpenCode session, permission, Auto-mode, or human identity; Core admission checks do not replace OpenCode's native permission boundary. An OpenCode agent must not use these interfaces as a fallback when a dedicated host tool is denied, canceled, or unavailable. For `request_scoped_objective`, the dedicated OpenCode tool is the only supported OpenCode mutation path. A permission or capability `allow` effect does not prove Auto-mode origin or authenticated human identity. This boundary does not protect against other code running as the same local OS user or provide atomic revocation, and Core-only or harness checks do not qualify native OpenCode behavior.

## R6-B Feature cycles and historical Slice evidence (schema 19)

The read-only `feature_completion` projection now includes `cycle_id`, `cycle_state` (`OPEN` or `CLOSED`), `reopen_receipt_id` and a chronological `history` of reopen/completion receipts. The CLI `status` and agent context use the same Core eligibility projection; neither may migrate state or select work.

**No agent writer reopens a Feature.** The human must use `evospec reopen-feature` in a real terminal with an exact prior closure receipt, reason, purpose and revision, then confirm `ACEPTO <token>`. The atomic schema 18→19 conversion appends an immutable `FeatureReopenReceipt` while preserving schema-18 closures. It does not create or activate a Slice; `accept-next-slice` has its own human gate.

When the new cycle is open, an **accepted terminal historical Slice** may receive fresh coverage via the TTY command `renew-r3b-coverage --slice-agreement-ref`. The existing OpenCode `evospec_criterion_test_r3b` tool can then execute its exact approved descriptor **only with real host permission** and Core's archived-scope/fingerprint validation. The separate `evospec_accept_slice_outcome` tool takes optional `slice_agreement_ref` for this case. Its provider-neutral action is `accept_historical_slice_outcome` with required fields `action`, `expected_revision`, `slice_agreement_ref` and `input_snapshot`; legacy `accept_slice_outcome` remains unchanged. The agent cannot synthesize a reopening or a human coverage decision. Stale evidence blocks closure, and all historical criteria remain applicable by default.

## Request-scoped objective: one exact static heading

`request_scoped_objective` is a deliberately narrow exception for a single static HTML page. It is not a general app builder or a writable shortcut for the normal Feature lifecycle. Core derives the heading and objective from the **original admitted request text**; it does not accept model-authored criteria, a caller-supplied result, closure prose, or an arbitrary implementation descriptor.

The only supported request forms are:

```text
Create a static HTML page with the heading "X".
Crea una página HTML estática con el encabezado «X».
```

The exact heading payload is the only requirement. Core's built-in `core-static-heading-v1` check reads the actual `index.html` bytes and accepts only its small inert HTML subset: the exact lowercase doctype/html/head/body structure with one visible matching `h1`, plus the explicitly supported optional UTF-8 meta, plain-text title, and language attribute. Scripts, styles, resources, extra content, another path, or additional request clauses are outside this lane. Unsupported or ambiguous requests must use the ordinary workflow and its existing decision/TTY gates; they are not generalized into an app objective.

Keep these categories distinct:

- **Requirements:** only the admitted exact request form and its extracted heading.
- **Objective check:** Core's real built-in check of the current `index.html`; permission success, a model assertion, a simulated test, or fabricated output is not a passing check.
- **Implementation choices:** choices that preserve this exact one-heading static result inside the accepted subset. They do not add paths, functionality, dependencies, external services, or new requirements.
- **Material decisions:** the supported forms define none. Do not invent a choice or infer one from the permission flow; stop and use the ordinary decision path if a new material question arises.

The dedicated host anchors recovery to Core's canonical `source_reference` (`session:<sessionID>:<messageID>:<sha16>`) and full `request_sha256`, then requires one matching original `type: "user"` record before the unique actual invoking assistant ID in the exact executing session's bounded `session.context` transcript. It does not select the nearest user message. On both the pre- and post-permission reads, the adapter scans the full returned transcript from its beginning through its end, requiring plain records, valid unique message IDs, and supported event types; later user messages must have no attachments and `text.trim()` exactly `continue` or `continúa`. Duplicate IDs, malformed or unknown events, a substantive later user message (including one appended during an ask), or a missing/compacted original source fail closed. After native permission, the adapter re-reads Core and resolves the same source again before mutation, retaining the existing session/root/repository/revision/stage/fingerprint and tool-identity checks.

Once the canonical user source and invoking assistant have been matched, every other top-level `type: "synthetic"` record anywhere in the returned bounded transcript—regardless of its position—is treated only as an opaque non-user event. Its valid unique top-level message ID is checked, but its text, description, metadata, nested claims, or purported role/source/permissions are never read or returned. This is not authenticated attribution, consent, permission, authority, evidence, or an upgrade to the original request. OpenCode v2.3.2's public synthetic API accepts caller-provided ID, text, description, and metadata, while its public notification/job surfaces expose no protected correlation between that synthetic record and its actual producer notification/job. Those synthetic fields therefore cannot authenticate the event's origin; this is separate from the deliberate Core source binding, which resolves the original user message by its canonical reference and full digest. Synthetic content may still influence what the model chooses to do, but it cannot change the Core-persisted request, objective/scope, native-permission gate, or Core's fresh proof and verdict. The initial `SESSION_REQUEST` intake path is unchanged and still rejects a synthetic event between its request and tool because that path has no persisted source yet. Do not infer provenance, fetch hidden history, or retry through the raw protocol or another local interface. A same-session restart can recover only while the original source remains visible in the bounded transcript. Each check covers only the observed snapshot; there is no atomic guarantee against an unseen prompt arriving after the final host read. Host permission remains an independent gate and proves neither human authorship nor native qualification.

The provider-neutral wire request has exactly these fields:

```json
{
  "action": "request_scoped_objective",
  "expected_revision": 12,
  "repository_id": "<context.repository_id>",
  "session_id": "<host session>",
  "message_id": "<original admitted user message>",
  "request_text": "Create a static HTML page with the heading \"Hello\".",
  "input_fingerprint": "<64 lowercase hexadecimal characters>"
}
```

Unknown or missing keys, a non-SHA-256 fingerprint, or incorrectly typed values are rejected. Core checks the exact original request and root-bound evidence again; stale revisions are not rebound. A successful evidence phase returns `REQUEST_OBJECTIVE_VERIFIED` after the actual objective evidence and Slice outcome are persisted. A separate call with the refreshed revision revalidates the same request and fresh workspace before normal terminal archival and Feature-receipt CAS, returning `REQUEST_OBJECTIVE_COMPLETE`. An exact completed replay returns `REQUEST_OBJECTIVE_ALREADY_COMPLETE` without another revision. If the actual page does not verify, context reports `status: "BLOCKED"` with blocker `REQUEST_OBJECTIVE_CONTENT_NOT_VERIFIED`; the failed check does not accept criteria or create an outcome or closure. Generic application requests are outside the two recognized forms and do not receive synthesized criteria. This lane does not publish Product Truth or authorize Git/release activity.

Read-only context always includes `request_scoped_objective`, either `null` or the five Core-derived static-heading fields `status`, `source_reference`, `request_sha256`, `blockers`, and `heading`. The personal-task variant adds `kind` and ordered `criteria`; see the next section. The status is `PENDING`, `VERIFIED`, `BLOCKED`, or `COMPLETE`; blockers are Core's literal reasons, not model conclusions. After closure with no active work, context may compute the current workspace snapshot so a caller can reconcile the exact replay hash; an optional scan failure leaves context readable and does not create a new verification pass. The projection uses canonical Core state, not arbitrary client claims. In the OpenCode integration this action is available only through its dedicated host tool; the generic raw `evospec` tool refuses it. Automated protocol tests do not qualify a native permission dialog or a live OpenCode session.

## Request-scoped objective: personal-task web app

The static-heading form above remains unchanged and continues to work with schema 20. A separate schema-21 Core path recognizes only its bounded English/Spanish personal-task web-app grammar, for example:

```text
Build a web app to manage my personal tasks
Quiero una aplicación web para administrar mis tareas personales
```

For a recognized original `SESSION_REQUEST`, read-only context adds these fields to `request_scoped_objective` (the legacy `heading` remains present and is `null`):

```json
{
  "kind": "PERSONAL_TASKS_WEB",
  "criteria": [
    {"operation": "create", "provenance": "DERIVED_OBJECTIVE"},
    {"operation": "consult", "provenance": "DERIVED_OBJECTIVE"}
  ]
}
```

`create` and `consult` are the bounded baseline. `complete` appears only when the original request explicitly asks for it, with `provenance: "EXPLICIT_REQUEST"`; never add an operation from model-authored arguments. When Core later projects the accepted `criteria_revision`, criterion `provenance` is serialized only when populated, so existing static and legacy criterion objects keep their original keys. No generic request fields or request-scoped writer fields are added.

The only target remains `index.html`. Creation is eligible only when Core's exact source, current root/revision, missing-artifact blockers, and existing path/action/operation budget support that file, with no material decision or out-of-scope request. UI, layout, and persistence implementation details are discretionary; do not ask for a design choice or add unrequested features. The browser verifier uses these stable visible affordances:

- A visible text input: `[data-evo-action="task-input"]`.
- A visible native add button: `[data-evo-action="add-task"]`.
- One visible `[data-evo-task]` row for each actual task, showing that task's exact title.
- Only for an explicitly requested `complete` criterion, a native checkbox `[data-evo-action="complete-task"]` in the corresponding task row.

Core runs the built-in Playwright 1.65.2 Chromium verifier against the actual page; it does not accept a mock, model claim, or externally supplied proof. The verifier uses an ephemeral browser context, not a user browser/profile. Missing dependencies or an unavailable safe isolated runtime/control produce a Core blocker; there is no fallback to weaker proof. To provision the optional Windows verifier in an isolated Python environment from the source checkout, install the `semantic-browser` extra and its Chromium binary explicitly:

```text
python -m pip install '.[semantic-browser]'
python -m playwright install chromium
```

Core does not download browser binaries automatically. The same dedicated `evospec_request_scoped_objective` call still takes only the current `expected_revision`; Core derives criteria from the persisted original request and runs the real proof. A successful proof returns `REQUEST_OBJECTIVE_VERIFIED`; a separate call at the fresh revision rechecks the same source and current inputs before `REQUEST_OBJECTIVE_COMPLETE`. A failed/unavailable proof, material decision, stale or unsupported request, or missing scope blocks without accepting criteria or closing the Feature. The path does not add a permission, TTY, release, or native-host qualification claim.

The qualifying browser verifier currently runs only on Windows. Its browser process uses a kill-on-close Windows Job Object, a 2 GiB aggregate memory bound, and a total deadline; these controls are not an OS sandbox or an atomic host guarantee. Linux and other native platforms do not launch the browser or issue semantic objective receipts: Core blocks with `REQUEST_OBJECTIVE_BROWSER_UNAVAILABLE` rather than falling back. The optional extra is not part of default installs; Windows CI installs it and requires the browser tests. This does not change the standard release runtime, and the static-heading objective remains available. See the [browser verifier implementation](../evospec/request_scoped_objective_browser.py) for canonical runtime details.

The current semantic proof closes each verifier-owned Page, creates a fresh harness-owned Page in the same offline browser context, and spends one exact-URL top-frame document GET to serve the scanned `index.html` bytes. After adding tasks, it requires exactly the same two visible rows after replacement; for explicit completion it changes one task, replaces the Page again, and requires both task identities and checkbox states to persist. App-owned same-URL reloads, other navigations, subframes, popups, downloads, and external resources fail closed. This checks same-origin, same-context full-document retention only; it does not establish durability across a browser/context/process restart or a remote store. Schema-21 v1 receipts and closures remain integrity-readable as history, but the v1 policy ID/digest pair is stale for current qualification; current proof uses the durability-aware v2 pair. An old closure stays stored and terminal while current status/replay fails closed as stale. No schema migration or historical-record rewrite occurs.
