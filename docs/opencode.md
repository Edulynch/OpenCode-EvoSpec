# OpenCode V2 integration

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow. For release availability, see [native distribution](standalone-cli.md#native-distribution).
> Historical sections below do not authorize retired commands or supersede the
> current contract.

## Current Composed integration

EvoSpec's supported OpenCode workflow uses the `evospec_continuity` tool and
fourteen Composed slash commands:

| Command | Operation | Use |
| --- | --- | --- |
| `/evospec.constitution` | `constitution` | Consult governance, show requested history, or explicitly create or amend it. |
| `/evospec.adopt` | `adopt` | Inventory an existing project, propose exact historical adoption, or retrieve adopted history on demand. |
| `/evospec.specify` | `specify` | Initialize Composed continuity on a fresh root or add a Feature. |
| `/evospec.clarify` | `clarify` | Record a material decision against current Core state. |
| `/evospec.plan` | `plan` | Record a selected Feature's plan. |
| `/evospec.tasks` | `tasks` | Read or update the current Task list. |
| `/evospec.implement` | `implement` | Checkpoint, perform, and report eligible Task work. |
| `/evospec.use` | `use` | Read or explicitly change Feature selection. |
| `/evospec.change` | `change` | Record a correction or Feature change. |
| `/evospec.status` | `status` | Read the Composed projection. |
| `/evospec.verify` | `verify` | Run a supported criterion check and record its observed result. |
| `/evospec.pause` | `pause` | Persist a pause and optional detour. |
| `/evospec.resume` | `resume`, `reconcile`, `upgrade_markdown` | Recover, explicitly reconcile Markdown, or explicitly upgrade clean older Composed JSON-in-Markdown. |
| `/evospec.close` | `close` | Request separately guarded closure. |

The plugin exposes no State-era dispatcher or fallback. It does not install
`/evospec.init`, `/evospec.start`, `/evospec.continue`, `/evospec.review`,
`/evospec.converge`, `/evospec.context`, or a slash-command `doctor`. Status and
clarification always use Composed authority. A fresh root can start with
`/evospec.specify` or the first approved Constitution; reads never initialize,
select, resume, or recovery-write.
Missing, corrupt, mixed, diverged, cross-root, or ambiguous state is a stop,
not a reason to use another authority model.

Composed workflow state is `.evospec/continuity.json` plus managed Markdown
under `specs/`; all authority changes pass through the Core facade at the
current revision. Feature definitions live in `specs/<feature-directory>/spec.md` and
related managed documents; `specs/README.md` is a delimited navigation index,
not a second authority. A `.evospec/state.json` tree is incompatible and is
never read, recovered, converted, or removed. Preserve it unchanged; for
historical access, make a copy manually and use an older compatible version
only on that copy. There is no migrator. The explicit `upgrade_markdown` action
concerns only clean older Composed JSON-in-Markdown documents.

There is no `request_scoped_objective` tool, static-heading shortcut,
personal-task browser objective, Playwright verifier, or dedicated Windows
browser gate in the selected workflow. Use ordinary Composed criteria and the
supported verification contract; do not claim a browser result unless that
layer was actually exercised by an appropriate check.

The transactional integration registry still supports `evospec integrate opencode`,
provider refresh, and manifest-owned removal while preserving conflicts.
EvoSpec still distributes the packaged
plugin, fourteen command templates, one skill, and its Composed implementation
companion; it does not overwrite unmanifested or foreign resources.
CI results apply only to their recorded SHAs;
the complete current native workflow remains `NATIVE_E2E=NOT_QUALIFIED`.
See [release readiness](release-readiness.md) for exact-snapshot evidence.

Install a published v0.6.0 portable archive or use a
[source install](standalone-cli.md#supported-cli-surface). The v0.7.0 remote
installers are unpublished. See [native distribution](standalone-cli.md#native-distribution)
for installation and command discovery. Then connect the target project with
the intended runtime:

```text
cd <target-project>
evospec integrate opencode
```

Runtime installation never edits project registration. When moving or
replacing a bundle, follow the [explicit refresh and binding guidance](standalone-cli.md#native-distribution).
To disconnect the project, run `evospec integrate opencode --remove`; it
removes only manifest-owned integration, not the runtime or workflow authority.
Reload in an idle or fresh host session rather than disrupting shared work.

### Refresh enrolled projects

Run `evospec integrate --refresh` in a project (or use `--project <path>`)
with the runtime the project should use. Successful explicit integration
or refresh enrolls that physical directory in the per-user locator; successful
removal unregisters it. A branch switch in the same directory keeps the
integration. Integrate each separate worktree explicitly; this does not copy
workflow authority or managed Feature documents.

```text
evospec integrate list
evospec integrate update --dry-run
evospec integrate update
```

The locator is version-independent and separate from the installed runtime:
`%USERPROFILE%\.evospec-integrations\projects.json` on Windows and
`~/.local/share/evospec-integrations/projects.json` on Linux. Listing and
dry runs do not write it or any project. Batch refresh only visits enrolled
directories, checking their identity, registration, manifest, and resources.
It reports and skips missing, redirected, replaced, incomplete, or conflicting
integrations and continues with the rest. Review skips individually; batch
refresh does not repair missing files or adopt a replacement directory.

`evospec doctor` checks the stable native command and its three entrypoints
offline, separately from the project's integration and workflow authority.
Refresh an **OUTDATED** integration explicitly; a **CONFLICT
DETECTED** or **UNABLE TO VERIFY** result calls for manual review.

### Adopt an existing project

Use `/evospec.adopt` or explicitly ask to adopt the project. Both route to
the same read-only discovery before any proposal. [Project adoption](project-adoption.md)
explains source selection, exact approval, recovery, and limits. The command
does not authorize initialization, legacy conversion, or cleanup.

### Project Constitution

Ask to see the Project Constitution or use `/evospec.constitution`. This reads
only the current terms; ask for history separately. A request to create or
amend it produces a proposal, not authority. Review the exact typed terms,
rationale, superseded ID (for an amendment), revision, and any checkpointed
Task. The same [confirmation procedure](#confirm-a-scoped-decision) applies.
Host write permission remains separate. Do not edit `specs/constitution.md`
or use `/evospec.clarify` to replace its admitted Decision.

Consult current terms before materially affected work. Report conflicts before
effects and use explicit amendment, replan/revalidation, or hold. The
[packaged guidance](../evospec/resources/opencode/skills/evospec/IMPLEMENTATION.md#project-constitution)
defines the approval and active-work procedure and links to the controlled
technical English profile. Deterministic adapter tests do not establish native
execution or that a permission prompt was displayed.

### Confirm a scoped decision

With `/evospec.clarify`, review the full proposal block in one normal scrollable
chat message: question and decision (up to 2,048 UTF-8 bytes each), project or
Feature scope, any decision it replaces, revision, and its `CONFIRM <code>`
command. Send only that command as a new plain reply in the same session.
Only surrounding spaces, tabs and line breaks are
ignored for the compact command; the full copy-and-paste confirmation remains
an exact-match alternative. Always use the latest proposal, even if a previous
one had identical wording. If any terms are missing, or the tool rejects the
reply as stale or ambiguous, ask to see a fresh full proposal. Do not confirm
from a collapsed tool summary, popup, or Native Form.

Host write permission is a separate check. A receipt records host-observed
session context, not proof of a human signature or permission to implement.
See [AC5 compact confirmation evidence](ac5-compact-confirmation.md) for the
scoped qualification: an operator-reported Windows OpenCode 2.4.4 positive
interaction and deterministic negative regressions were accepted for PR #86.
The native negatives were rejected by the agent before adapter execution;
full native adapter/permission qualification is not established.

### Implement and recover within the current mandate

Natural language and `/evospec.implement` use the currently agreed eligible
scope; an explicit Task or Increment target narrows it. `--all` is a
compatibility spelling, not a requirement or additional authority. Reads do
not initialize or resume work. Use the exact current Core revision and IDs;
reuse a complete returned projection only within the same session, root,
scope and revision with no known intervening drift. Explicit status requests
still perform a read.

For a previously completed Task projected `REPORTED` with an `input_changed`
stale receipt, under the same compatible mandate and no unresolved checkpoint,
refresh the exact linked criterion with `verify` if Core allows it. A `READY`
revalidation can require a new checkpointed attempt; explicit reopening is a
separate Task lifecycle event. Reconcile an unknown checkpoint with evidence
before any repeat. Never infer cancellation or broaden authority from a
report. The packaged [implementation guidance](../evospec/resources/opencode/skills/evospec/IMPLEMENTATION.md)
is the operational reference; acceptance and closure remain distinct.

For removal, `evospec integrate opencode --remove` removes only the owned
project integration, not the installed runtime or consumer authority. See
[standalone CLI](standalone-cli.md#supported-cli-surface).

---

## Historical dual-mode OpenCode integration snapshot

> The material below preserves the earlier integration guide for traceability.
> It is not current command, tool, migration, objective, or browser-gate
> guidance. Use the Composed-only section above and the linked AC4.R1 contract.

EvoSpec integrates with **OpenCode V2** through a dependency-free local plugin, nineteen native commands, and the `evospec` skill. The plugin registers typed tools that call EvoSpec's provider-neutral protocol or CLI for the current OpenCode session. It also adds a session-context hook that directs EvoSpec lifecycle work to the skill and canonical context.

> **E0 V2 boundary:** This page describes the source integration and its nineteen `/evospec.*` commands. The unprefixed `/specify`, `/clarify`, `/plan`, `/implement`, `/status`, and `/change` names in [`methodology.md`](methodology.md) remain method-level UX; they are not installed by this integration.

The composed continuity MVP described in the [consolidated MVP contract](ac0-consolidated-mvp.md) is implemented in this source branch, but is not a merged release or independently qualified native OpenCode workflow. Automated adapter tests are not evidence that a live permission dialog appeared or that a user approved it.

The integration writes only these EvoSpec-owned resources:

- `.opencode/plugins/evospec/index.ts`
- `.opencode/commands/evospec.*.md` (nineteen commands)
- `.opencode/skills/evospec/SKILL.md` and its `IMPLEMENTATION.md` and
  `LEGACY.md` companion guides
- `.evospec/opencode-resources.json` (ownership and SHA-256 manifest)
- `.evospec/integrations.json` (the shared provider registry)

It does not create or edit `opencode.json`, `package.json`, npm lockfiles, instruction files, or lifecycle state. Existing OpenCode configuration, user resources, and foreign Spec-Kit material are preserved. The manifest is separate tool-owned integration state; it does not alter EvoSpec lifecycle authority.

## Requirements

Use OpenCode V2. This repository currently offers a source-only installation; Git access and Python 3.11 or newer are required. No native release bundle or installer assets are published here.

## Install EvoSpec from source

```sh
git clone https://github.com/Edulynch/OpenCode-EvoSpec.git
cd OpenCode-EvoSpec
python -m pip install .
```

The source package provides the `evospec` command in the Python environment used for installation. See [Standalone CLI](standalone-cli.md) for its lifecycle and native-distribution source details.

## Install

Run the integration in the repository that should receive the resources:

```text
cd <path>
evospec integrate opencode
```

From another directory, pass `--project <path>`:

```text
evospec --project <path> integrate opencode
```

The integration preflights its destinations and rechecks expected bytes and ownership before writing. A second run reports `CURRENT` when the installed bytes and manifest match. Byte-identical packaged V2 resources can be claimed by the manifest without rewriting them; any other occupied unowned destination is reported as a conflict.

Do not edit managed files or run Git operations that touch them during integration, refresh, or removal. EvoSpec refuses detected conflicts, preserves detected later edits during rollback, and reports any incomplete rollback. These checks are not atomic compare-and-swap and do not isolate the operation from external writers.

Preview without writing:

```text
cd <path>
evospec integrate opencode --dry-run
```

## OpenCode V2 resources

The local plugin is auto-loaded from `.opencode/plugins/evospec/index.ts`. It uses OpenCode V2's `ctx.tool.transform` API and the executing session's location to invoke `evospec-agent` and `evospec`. It registers the raw provider-neutral protocol tool and typed helpers for composed continuity, legacy context/intake/progress/review/verification/continuation, discovery recovery, capability selection, work queue operations, convergence, and the narrowly bounded request-scoped objective lane below.

For a human-accepted E1 Task, use the dedicated `evospec_accepted_task_progress` tool only when Core's current context offers that action. It requires the exact revision, repository ID, Task ID, accepted Feature/Slice references, checkpoint, statement and bounded evidence leads. OpenCode enforces its native tool permission; Core revalidates persisted scope and authorization. The generic `evospec` tool refuses the new action, and the legacy `evospec_progress` path cannot mutate an active accepted E1 Task. The dedicated action has no automatic stale-revision retry. Progress remains explicitly **unverified**, and no new slash command or E0 method command is created.

For a human-authorized schema-17 Slice, `evospec_criterion_test_r3b` records one fresh supported test per accepted criterion without accepting the Slice. Every criterion needs a TTY-approved, exact root-input contract bound to the full `r3-root-input-v2` repository fingerprint; a file or directory change stales coverage and evidence, and `renew-r3b-coverage` requires separate interactive approval before retesting. The test tool revalidates the original requester and current session root after execution and immediately before recording; mismatches submit no test-result request. `evospec_accept_slice_outcome` is a separate native-permission action that returns Core's immutable outcome receipt only when every current criterion remains fresh and passing. Stale revisions are not replayed. The V2 adapter installs an `evaluate` permission hook that forces an explicit `ask` for these two R3-B actions even when the host's normal rule would `allow`; without the hook, both actions fail closed. The permission request supplies the canonical root as a separate resource and in metadata, but **host receipt of fields does not prove they were displayed**. In OpenCode **v2.3.2**, the TUI generic renderer for custom tools shows the tool name but not the `repository_root` resource/metadata. Consequently, this client does **not** satisfy a stricter requirement to show the root in the popup; a silent or invisible approval is still a native qualification blocker. For the specifically owner-approved Windows T2/T3 qualification, **proportional oracle B** instead required a separate, read-only root/fingerprint preflight and the human's confirmation of the exact tool name and `Allow once` at each popup. This is a narrower documented test boundary, **not** evidence that the popup displayed the root or a universal permission guarantee. Test evidence is a bounded trusted-local declaration and operational signal, not observed-read closure, an OS sandbox, or proof that arbitrary same-user test code cannot read hidden host state. See [Agent protocol](agent-protocol.md#r3-b-separately-authorized-objective-slice-outcome) for the JSON format, CLI usage and limitations.

The `permission.asked` and `permission.replied` events in OpenCode v2.3.2 are **ephemeral**, not durable session records. EvoSpec test receipts and later diagnostic logs alone do not reconstruct every human `Allow once` decision. Record consent during the native session and distinguish the human's account from the model's tool output.

The V2 plugin has no runtime import from `@opencode/plugin`; OpenCode loads the local TypeScript module without project dependencies. At startup it verifies that all typed tools were registered. The skill is auto-discovered from `.opencode/skills/evospec/SKILL.md`; its two sibling guides are packaged and installed by the same manifest-owned resource map, not registered as additional skills. Commands remain ordinary V2 Markdown commands under `.opencode/commands/`.

The source integration packages twelve composed continuity commands:

1. `/evospec.specify` — create a Feature in a fresh root and explicitly opt into composed mode.
2. `/evospec.clarify` — record a decision against the current Feature revision.
3. `/evospec.plan` — record the current implementation plan.
4. `/evospec.tasks` — read Tasks or add an incrementally discovered Task.
5. `/evospec.implement` — implement all agreed eligible work by default; a natural target narrows scope, and `--all` is compatibility-only.
6. `/evospec.use` — inspect or select a Feature for this session or the worktree default.
7. `/evospec.change` — record a correction or amend a Feature, preserving closure history.
8. `/evospec.status` — show composed status read-only, with a legacy read-only fallback.
9. `/evospec.verify` — run one criterion's declared supported check and record its result.
10. `/evospec.pause` — persist a pause and optional related/external detour.
11. `/evospec.resume` — resume/recover, or explicitly reconcile Markdown edits or upgrade clean legacy JSON-in-Markdown.
12. `/evospec.close` — request closure only when current checks and Tasks satisfy Core guards.

Seven legacy commands remain: `/evospec.init`, `/evospec.start`, `/evospec.continue`, `/evospec.review`, `/evospec.converge`, `/evospec.context`, and `/evospec.doctor`. Composed and legacy authority are disjoint. `/evospec.status` and `/evospec.clarify` route only from Core's reported mode; they never migrate, initialize, or combine the stores. See the [composed MVP contract](ac0-consolidated-mvp.md) for schema, persistence, task/evidence distinctions, and limitations.

### Progressive skill guidance

The shared `SKILL.md` contains the short common interaction contract. It first
uses canonical status/context to identify the actual mode, then points to
`IMPLEMENTATION.md` only for composed operations or `LEGACY.md` only for legacy
operations. These are on-demand Markdown companions under the existing
`evospec` skill directory; they are installed through the explicit resource
map and manifest, not exposed as new skills or commands. The packaging glob in
`pyproject.toml` already includes them.

Empty `/evospec.status`, `/evospec.tasks`, and `/evospec.use` calls remain
read-only. Explicit use selection is a mutation. Targets are resolved against
the current Core projection to exact IDs; displayed names or one-based choices
may identify a unique item, otherwise ask which one. Never select the newest
item or resume work from a status query. Natural-language implementation
defaults to all currently agreed eligible work; a precise current Task or
Increment target narrows scope. `--all` is a compatibility spelling only.
`continúa` preserves current authority and does not authorize a detour,
permission, closure, or scope expansion. No new selector flags or lifecycle
semantics are introduced by this packaging change.

Composed status/tasks are read-only projections. Status distinguishes semantic
Markdown edits, formatting/notes drift, generated checklist drift, and
identity/reference conflicts; proposed definitions are not reported as
accepted state or evidence. To adopt a human edit, the caller must first read
status, then make an explicit revision-bound `reconcile` call for the exact
Feature. New IDs use typed aliases, removed IDs require exact `retire_ids`,
and semantic edits to a closed Feature require its exact
`reopen_feature_id`. The plugin routes both `reconcile` and the explicit
clean-legacy `upgrade_markdown` transition through the same host write
permission and provider-neutral Core protocol. Neither a tool call nor a
permission result proves that a native prompt appeared or was approved.

### Default implementation and continuous mandates

The ordinary `/evospec.implement` experience defaults to all currently agreed
eligible work in the selected Feature; a specific natural-language Task or
Increment target narrows that request to the exact current item. The existing
`--all` spelling is compatibility-only, not the required path or a new source
of authority. The default path is intended to start one revision-bound
Core mandate for the exact Feature in `ALL` mode. Core persists one current
mandate per Feature, binding its normative Feature Outcome, criterion
definitions, and Increment IDs and Outcomes; replaced mandates remain in
history. Session-local Feature selection chooses the selected mandate, while
status retains each Feature's mandate. This does not allow parallel execution:
one unresolved Task checkpoint remains global to the worktree and blocks
another start or semantic document reconciliation. A mandate on Feature A
alone does not redirect or replace Feature B's mandate. `close_feature`
defaults to false. Queue, checkpoint, report, verification, scoped Task
addition, detour, and recovery calls carry the exact Feature and that Feature's
mandate ID. Re-read status after each result and follow Core's next-Task
projection; an empty queue is not completion, and the fourth or a later
accepted Increment can receive a Task under the existing mandate.
Display titles, notes, formatting, and technical plan refinements do not stale
a mandate; a plan refinement can be tied to its stable Increment ID but cannot
expand its normative Outcome. A changed Feature Outcome, criterion definition,
or Increment Outcome stales the mandate even if IDs remain unchanged. Reconcile
the Markdown, then explicitly replace by naming the exact stale mandate ID;
prior attempt/check attribution remains in history. A legacy mandate without
the normative Outcome binding is stale for new effects, but an already
checkpointed Task may be reported/reconciled only against its exact Feature,
mandate, Task, and evidence before explicit replacement. Default
implementation never closes the Feature.

Core checkpoints a Task before effects. A fresh session may inspect the
checkpoint but cannot report or replay the originating attempt; it must
reconcile that exact Task and mandate with an evidence reference first. A
checkpoint is not a filesystem grant, evidence of completion, host
cancellation, or permission approval. `BLOCKED`, `CANCELED`, and `REOPENED`
are reasoned same-Task lifecycle events; cancellation is not success, and a
reopened Task needs a new attempt and fresh linked check. Verification remains
bound to Core's current repository-input snapshots.

The deterministic AC1 adapter fixture drives four functional Increments and
an exact-ID technical plan refinement through the actual packaged adapter,
provider-neutral protocol, and Core against a temporary app root. It simulates
OpenCode sessions and permission callbacks and uses Node VM tests for app
behavior; it does not run a live model, OpenCode session, native permission
dialog, or browser.

The separate AC3 partial fixture also installs the packaged resources into its
isolated root. It completes exact partial Task/Increment work, reconciles one
real implementation effects, then explicitly replaces the finished PARTIAL
mandate with ALL using the exact old mandate ID. With unchanged repository
inputs, it checks that prior Task attempts and current linked check references
remain attributable, runs and verifies the remaining functional cross-module
test, and reconciles that test Task's unknown outcome in a fresh session without
replay. Separate acceptance and close writes finish the scenario. Its scripted
router reads the manifest-hashed installed `IMPLEMENTATION.md` for
canonical `implement` operations in PARTIAL and ALL mode, and does not read a
companion for `status`; measured bytes are fixture reads, not evidence of a
live agent or host loading a guide. These adapter/Core fixtures simulate host
sessions and permission callbacks; they do not establish native permission
display or approval. See the [AC1/AC3 fixture limits](ac0-consolidated-mvp.md).

### AC2: status, evidence, and explicit Feature closure

`/evospec.status` is read-only. Explain the current projected evidence state,
pending review decision, close readiness/blockers, any Core-provided
failure/staleness reason, and next eligible Task or supported next step implied
by Core's fields in ordinary language. Use IDs returned by Core as opaque
references; never ask the user to interpret a hash or digest.

`/evospec.verify` uses the selected criterion's declared check. Python/Node
checks run only the supported target and record the observed result. An
`artifact-present` check means only that the exact target is a regular file;
it does not validate contents or behavior. A `review` check records a report
as `REPORTED`, not a functional pass. For a review decision, show the current
report and obtain the explicit `ACCEPTED` or `REJECTED` choice and reason.
Reread status, then call `evospec_continuity` at the current revision with
`operation: "review_decision"` and the exact `feature_id`, `criterion_id`,
current `evidence_ref`, `decision`, `reason`, and active `mandate_id` when
present. Do not treat a permission result or review report as that decision.
Descriptive `build`, `integration`, and `functional` criteria are not
executable check routes.

Feature acceptance and closure are separate writes. At the current revision,
`accept` takes `feature_id`, a nonblank `reason`, and the active `mandate_id`
when present. After it succeeds, reread status and use the returned latest
`acceptance_id`, exact `feature_id`, and active `mandate_id` with `close` at the
new revision. Read `close_readiness`: `BLOCKED` means objective work or
evidence is missing, so do not accept or close; explain Core's blocker and next
step. `ACCEPTANCE_REQUIRED` or `ACCEPTANCE_STALE` means those objective gates
are clear but an explicit current acceptance is missing; with clear close
intent, accept and reread status, then close only at `READY` with that exact
acceptance. See the [coverage, revalidation, and close-journal contract](ac0-consolidated-mvp.md#ac2-coverage-revalidation-and-close-journal).
Neither completed Tasks, passing checks, `close_feature: true`, nor `accept`
closes a Feature implicitly.

There are two valid intent paths: (A) ordinary implementation starts with
`close_feature: false`; if the user later explicitly requests closure, perform
the same reasoned `accept`, then explicit `close` sequence when status shows
the evidence is current. (B) If the user clearly requests closure at mandate
start, record `close_feature: true`; carry that intent forward without asking
again, but still wait for current evidence and perform both explicit writes.
With no clear close intent, do not infer it from completion.

Only a closed Feature can be reopened. Use `reopen` with its exact
`feature_id` and a reason before making semantic changes; the new cycle retains
the prior closure and check history, while affected evidence must be current
again. Reopening and reasoned evolution are not implicit consequences of a
status or change request.

See the [AC2 evidence and state contract](ac0-consolidated-mvp.md) for fixture
execution status and the simulated/native, browser, and LLM evidence limits.

### AC3 owner-native dogfood checklist (not yet executed)

The packaged guidance and command text do not qualify a live host workflow.
Before claiming native behavior, an owner should run this small checklist in an
isolated, explicitly authorized fixture:

1. Pin the official [OpenCode v2.4.2 release](https://github.com/anomalyco/opencode/releases/tag/v2.4.2)
   as the baseline and record the exact host version and commit actually
   running. In the real owner session, directly confirm that the packaged
   `evospec_continuity` tool, skill and both sibling guides are loaded, and
   record the model identity shown by the host. Use the already selected model;
   do not switch, benchmark, probe, or fall back to another model/provider.
2. Use a disposable fixture with current, explicitly authorized Feature,
   Increment and Task state; do not use a real user workflow or production
   state. Exercise plain `/evospec.implement` with multiple pending items and
   verify the default full agreed scope, dynamic next-Task behavior and no
   implicit close. Exercise one explicit natural-language exact Task or
   Increment target and verify it narrows work without selecting another item.
   `--all` is compatibility-only; no other selector flags are part of this UX.
3. In the fixture, exercise recovery from an unresolved/unknown checkpoint:
   confirm the exact attempt is inspected and reconciled with evidence before
   any retry. Exercise a related or external pause with the exact return Task;
   confirm the pause is durable, the detour result is observed, and resume
   returns to that same Task without treating pause as cancellation.
4. Do not change credentials, accounts, model settings, host permissions or
   authentication, and do not run API/permission probes. Let native permission
   behavior occur normally. Record only prompts and decisions the owner directly
   observes; distinguish unobserved from observed absence. A successful tool
   result alone does not prove that an ask appeared or was approved.
5. Preserve the exact user inputs, loaded tool/model observations, fixture
   identity, Core results/revisions, and directly observed permission outcomes.
   Separate completed, skipped, blocked and unverified steps. Do not describe
   this checklist or automated fixtures as a native pass until the actual
   owner-session observations exist.

### R2-C2: detect host delegation contract candidates, fail closed

`evospec_auto_contract` is a separate, read-only **compatibility diagnostic** for the proposed Auto-first delegated authority in [#49](https://github.com/Edulynch/OpenCode-EvoSpec/issues/49). It reports whether the running host exposes a `permission.saved.list` function and whether an observed `permission.evaluate` event contains the candidate `rule.source` shape proposed in [OpenCode #61767](https://github.com/anomalyco/opencode/issues/61767). This observation is ephemeral and per-session: it stores a boolean, **not** rule values, resources, permission records, prompt texts, or user identities. It never calls the saved-rules function and does not issue a permission request.

Even if the new field or function is visible, its status is `SHAPE_OBSERVED_UNQUALIFIED` or `API_PRESENT_UNQUALIFIED`. Hook events can be altered by other plugins; a rule source alone does **not** establish that a human submitted a specific prompt, that the host is in Auto, or that policy did not change before execution. A trusted implementation also needs host-owned evidence of human-origin or explicitly configured delegation, exact root/session/action binding, policy revision/revocation and a **single-use execution admission** (see [OpenCode #61645](https://github.com/anomalyco/opencode/issues/61645)). All `required_trust` entries remain `UNVERIFIED`; every `automatic_*_allowed` flag remains `false`.

The stable output `AUTO_DELEGATION_CONTRACT_BLOCKED` is therefore a **dependency result**, not a failure of the user's Auto configuration. It does not modify EvoSpec Core state, host permissions, local files, acceptance receipts, or the active session. Normal application development is not expected to invoke this diagnostic. Do not represent an observed candidate API as a completed R2-C2 implementation; the host's future guarantees must be independently qualified before a new `HOST_DELEGATED` Core authority is considered.

### R2-C2A: session-request first Slice without terminal tokens (experimental)

For a **fresh, empty and initialized** E1 repository, `evospec_start(new)` now offers `evospec_session_first_slice(expected_revision)` as the default next tool for a small local single-file web app. The adapter reads the latest `type=user` admitted message preceding the invoking assistant tool call from `session.context`; the agent cannot submit a different message ID or rewrite the prompt. This is **session transport provenance**, not authenticated human identity: `session.prompt` can also create user-role messages. The tool calls `permission.assert` for `evospec_session_intake` and stops on any host denial; after a potentially asynchronous decision it rechecks the exact message, session root and Core revision.

**Multiline input:** normal prompts may contain paragraphs, bullet lists, tabs and CRLF or trailing line breaks. The adapter accepts those characters and passes the exact host text to Core, which retains its full statement/digest; only display titles trim surrounding whitespace. No request to “rewrite as one line” is part of the UX. Still reject NUL/unsupported control bytes, empty text, attachments or requests longer than the current 2048-character bounded intake contract.

Core records `source=SESSION_REQUEST`, a reference `session:<sessionID>:<messageID>:<text-sha16>`, Feature/Slice titles equal to the original request, and fixed generic Task/checkpoint. There is no invented user agreement on additional criteria. The initial autonomy envelope allows only a **new** `index.html` with eight bounded reversible operations, leaving the native host filesystem permission independent, preserving `deny`, retry budget zero, and no irreversibles. Existing files, unexpected root contents, stale state, other work or a missing trustworthy session context block. No terminal `ACEPTO` or Core `AUTHORIZE` for this exact first file; additional requested paths still require a separate authorization.

**Not yet delivered by C2A-start:** automatic fresh criterion testing, R3-B Slice outcome and Feature completion. A session-request agreement is *not* a certificate of success or a release decision. Do not use this path for high-risk or ambiguous work, do not auto-grant permissions on other paths, and do not imply that plugin-to-Core transport is a security boundary against arbitrary local code running as the same OS user. Real OpenCode dogfood and CI qualification remain distinct gates.

### Request-scoped objective: dedicated static-heading tool

The dedicated `evospec_request_scoped_objective` tool supports only the two exact original user-message forms and the inert one-`h1` `index.html` subset documented in [agent-protocol.md](agent-protocol.md#request-scoped-objective-one-exact-static-heading). It is not the general `evospec` raw protocol tool: that tool refuses this action, and the action is not a general lifecycle legal action. No new slash command is added.

The adapter recovers the original admitted `type: "user"` message from Core's canonical `source_reference` (`session:<sessionID>:<messageID>:<sha16>`) and full `request_sha256`, not by selecting the nearest user message. It requires one matching original and one unique actual invoking assistant ID in the exact executing session's bounded `session.context` transcript, with the source preceding invocation. Both before and after native permission it scans the entire returned transcript from beginning to end, checking plain records, valid unique IDs and supported event types. Any later user message must have no attachments and `text.trim()` exactly `continue` or `continúa`; substantive follow-ups, malformed/unknown records, duplicate IDs, or a missing/compacted original source fail closed. Post-permission it reloads Core and resolves the same source again, preserving the existing session/tool identity, root, repository, revision, stage and workspace-fingerprint checks.

Once the canonical user source and invoking assistant have been matched, every other top-level `type: "synthetic"` record anywhere in the returned bounded transcript—regardless of its position—is accepted only as an opaque non-user event. Its valid unique ID is checked, but its text, description, metadata, nested role/source/permission claims, or purported proof are never read or returned. It is not authenticated or trusted, and grants no consent, permission, authority, evidence, or provenance upgrade. OpenCode v2.3.2's public [synthetic API](https://github.com/anomalyco/opencode/blob/v2.3.2/packages/core/src/session/synthetic.ts) accepts caller-provided ID, text, description and metadata; the public [subagent completion producer](https://github.com/anomalyco/opencode/blob/v2.3.2/packages/core/src/session/subagent-completion.ts) and [Job.Info schema](https://github.com/anomalyco/opencode/blob/v2.3.2/packages/schema/src/job.ts) expose no protected correlation between that synthetic record and its actual producer notification/job. Its fields therefore cannot authenticate the event's origin. This is separate from the deliberate Core source binding, which resolves the original user message by canonical reference and full digest. Synthetic content may influence model choices, but not the persisted request, objective/scope, native-permission gate, or Core's fresh proof and verdict. The initial `SESSION_REQUEST` path remains unchanged and rejects synthetic events between the request and intake tool because no persisted source exists yet. Unknown/missing-source gates also remain unchanged. Do not infer provenance, fetch hidden history or bypass the dedicated host gate through raw Core/protocol or another local interface. A restart can recover only while the original remains visible in the same bounded transcript. Checks cover only the observed snapshot; there is no atomic guarantee for prompts arriving after the final host read. Host permission remains independent and proves neither human authorship nor native qualification.

Core independently verifies the actual file and performs its revision-bound evidence/outcome and terminal-closure writes. The exact success codes are `REQUEST_OBJECTIVE_VERIFIED`, then a fresh revalidated call returning `REQUEST_OBJECTIVE_COMPLETE`; exact completed replay returns `REQUEST_OBJECTIVE_ALREADY_COMPLETE`. A failed page is `BLOCKED` with `REQUEST_OBJECTIVE_CONTENT_NOT_VERIFIED`, without accepted criteria, outcome or closure.

This supported lane does not require a terminal `ACEPTO` token, but native tool permission is still separate from the original request and the Core objective check. Neither an allow effect nor model-authored/test-shaped output proves authorship, successful HTML, or completion. The admitted session message is transport provenance, not authenticated human identity; the local plugin and Core are not an OS sandbox against same-user code. Unsupported generic app requests, extra requirements, additional paths, or material choices must stop and use the existing workflow. These implementation contracts and automated tests do not claim independent OpenCode native qualification.

For this lane, the dedicated tool with native host permission is the only supported OpenCode mutation path. Do not fall back to direct Core, stdin-protocol, or Python calls if that tool is denied, canceled, or unavailable. Such local interfaces carry no OpenCode attestation; an effective `allow` does not establish Auto-mode origin or authenticated human identity, and this design provides neither protection from same-user local code nor atomic revocation. Core-only or harness checks do not qualify native OpenCode behavior.

### Request-scoped objective: personal-task web app

The same dedicated `evospec_request_scoped_objective(expected_revision)` tool supports Core's separately bounded `PERSONAL_TASKS_WEB` objective. It receives no model-authored operation, criterion, source text, result, or proof. The plugin uses the Core-projected ordered criteria and retains the original source, session/root, repository, revision, fingerprint, post-permission, and fresh revalidation checks. There is no additional permission assertion or TTY step; ordinary OpenCode file permission remains independent.

The adapter and skill permit only one `index.html` when Core reports the exact missing-artifact blockers and the current session-request scope, path, edit action, and operation budget still allow that file. The visible test affordances are `[data-evo-action="task-input"]`, `[data-evo-action="add-task"]`, one `[data-evo-task]` row per actual task, and—only for explicitly requested completion—`[data-evo-action="complete-task"]`. The baseline is create and consult; complete is in scope only when Core derives it from the original request as `EXPLICIT_REQUEST`. Design, layout, and persistence implementation details are discretionary. No extra files, features, dependencies, network activity, or material design questions are part of this lane. For read-only, material, unsupported, stale, or out-of-scope cases, do not write or suggest terminal recovery; report the exact Core blocker and safe ordinary-workflow guidance.

Core, not the plugin or model, runs the real browser proof. Platform availability, Windows-only setup, the Linux/other-platform `REQUEST_OBJECTIVE_BROWSER_UNAVAILABLE` path, and CI requirements are documented in the [Agent Protocol](agent-protocol.md#request-scoped-objective-personal-task-web-app). A successful `REQUEST_OBJECTIVE_VERIFIED` is followed by a distinct fresh-revision call for `REQUEST_OBJECTIVE_COMPLETE`. This is not independent live OpenCode native qualification.

### Auto-first R2-C1: read-only capability qualification (not yet automated acceptance)

OpenCode supports `session.permissions: "autoaccept"` in its TUI configuration, but that **does not provide** a trusted per-tool attestation of the user's chosen mode to plugin code. The permission `evaluate` hook exposes the effective `allow` or `ask` **effect**, not whether it came from Auto, a configured rule, or a previously saved approval. A `prompt` admission hook receives prompts before durable admission, including programmatic `session.prompt` calls, so an observed prompt is **not** proof of human origin. See the [OpenCode CLI settings](https://opencode.ai/docs/cli/config) and [plugin V2 server API](https://opencode.ai/docs/build/plugins/server).

The read-only `evospec_auto_readiness` tool reports the **executing session's root** (from `session.get`), which observation hooks are available, and whether a prompt or permission-rule effect was seen during the current plugin process. The observation is session-scoped, bounded to 64 sessions, contains **no prompt text, attachment contents, permission resources, or secrets**, and is not persisted. Unsupported prompt hooks are reported as unavailable rather than failing plugin startup. A changed/restarted host loses this observation and cannot silently inherit it.

Its explicit outcome is `AUTO_HOST_ATTESTATION_UNAVAILABLE` with `effective_auto_mode=UNVERIFIED`, `prompt_human_origin=UNVERIFIED` and **all automatic acceptance/grant/completion flags false**, even after an `allow` effect is observed. It never calls `permission.assert`, `session.update`, `permission.reply` or any Core writer. This is **R2-C1 only**: no TTY gate, Core validation, scoped edit requirement, or human decision rule has been loosened.

**Qualification needed for R2-C2:** prove a trustworthy host-issued, root/session/message/revision-bound delegation capability distinct from generic `allow` and programmatic prompt admission. If the host API cannot deliver that guarantee, present `BLOCKED` and an actionable integration dependency rather than inventing a `UserAcceptance(source="INTERACTIVE_TERMINAL")`.

### Accepted Slice: request one file edit without a blind permission loop (R2A-003)

After the human accepts the first Slice, Core deliberately starts with no file paths and without the reversible `edit` operation. A permitted Slice is not a file-write grant. The OpenCode plugin now exposes `evospec_propose_file_edit(expected_revision, path, remaining_operations?)` for an active, unambiguous **accepted** E1 Slice. It first queries Core's current `autonomy_evaluate` for `edit` on that exact repository-relative path. When permission is missing, it preserves existing permissions and stop conditions and proposes only the additional path, reversible `edit`, and a **finite operation budget** (three remaining Core operations by default; caller may request one to four). It never applies the grant itself. The strict provider-neutral protocol requires **all seven delta keys**, using `null` for unchanged authority fields; the helper supplies them automatically. Omitting a key yields `INVALID_REQUEST` before Core validation, while a complete delta with a zero operation budget is rejected by Core with its specific finite-budget reason. Core issues an explicit pending proposal whose **entire** delta requires a separate `AUTHORIZE`, `REJECT`, or `NARROW` user decision.

Fail closed for stale revisions, missing accepted Slice, unresolved human gates, existing proposals, malformed paths and incomplete canonical context; never retry or expand silently. This is a Core **authorization proposal**, not an OS filesystem sandbox or proof that the host gave write access. The actual OpenCode file permission remains independent. The base lifecycle/Task gate and E1 progress protocol are unchanged.

Core proposal rejection messages now preserve the safe, explicit `ServiceError` reason (for example, `an autonomy grant requires a finite positive operation budget`) through `WorkflowService` instead of emitting only a generic refusal. This improves agent remediation without granting permissions automatically.

### New Feature: first-Slice handoff (D-004)

When a **new material Feature** arrives in an initialized repository whose current projection shows an empty work slot and no accepted Slice, `evospec_start(operation="new")` now returns `FIRST_SLICE_HANDOFF_REQUIRED` instead of creating a classic active Feature/Change. The agent proposes only one user-observable Slice, an initial Task, and a checkpoint; `evospec_first_slice_handoff` checks the current Core revision and bounded empty-slot projection and returns an exact, read-only terminal command for `accept-slice`. Before the first agreement, `e1_schema_ready` can be `null`; **the proposal does not prove writer-schema readiness or full ledger emptiness**. The interactive Core operation makes those authoritative checks. No Feature, Change or agreement is created by this proposal.

The human runs the command **in an interactive terminal**, reviews the exact Core-rendered agreement, and enters `ACEPTO <token>` there to approve. A chat answer, model-issued question, or generic OpenCode permission dialog is **not** the Core-required attributable TTY acceptance. Once the human returns, the agent reloads `evospec_context` and continues only if the Feature, Slice and Task are actually accepted. Rejecting or ignoring the prompt creates no work; a stale revision or nonempty ledger fails closed. A previously active classic Feature cannot be converted by inventing an accepted Slice.

Legacy `evospec_start(operation="new", intake_route="legacy")` remains explicitly accessible for compatibility; `change` is unchanged. The new handoff is deliberately limited: it does not attach per-criterion mini-spec tests, certify Slice completion, authorize file writes or grant Git permissions. **Current UX limitation:** this is a single-command interactive TTY handoff, **not** zero-command native approval. A more ergonomic, provably attributable host-native confirmation remains an open investigation in [Dogfood R1 #43](https://github.com/Edulynch/OpenCode-EvoSpec/issues/43). Avoid silently treating an initial human intent as approval of unmentioned scope.

Natural language remains first-class. OpenCode should read canonical context first, respect the workflow's current legal actions and revisions, preserve foreign SDD evidence, and stop before convergence unless explicitly requested. **`legal_actions` and `continuation.next_action` describe lifecycle/work-queue guidance, not a global veto on specialized R3-B test/outcome tools**, which enforce their own permission, scope, coverage and Core guards. Do not bypass a refusal from those specialized tools. A new request in plain language does not constitute a persisted human-accepted Slice; a `CURRENT` objective outcome does not by itself complete the Task, Slice lifecycle or Feature.

Normal read-only recovery was qualified across two **independent** OpenCode sessions on Windows with the same Core revision and workspace fingerprint ([T4 #38](https://github.com/Edulynch/OpenCode-EvoSpec/issues/38)). This does **not** certify physical Windows power-loss recovery. The tools do not change EvoSpec's provider-neutral protocol.

## Refresh after an EvoSpec upgrade

Refresh every provider previously registered for the repository:

```text
cd <path>
evospec integrate --refresh
```

The V2 manifest records exact resource paths and hashes. Refresh updates only bytes that still match the last recorded ownership hash, restores missing resources named in the manifest, and stops on unknown edits. It never replaces, migrates, or deletes an unmanifested V1 installation automatically.

## Existing V1 integration

V1 plugins, instruction files, and V2-overlapping commands or skills are not adopted as V2 resources. If the V2 manifest is absent, exact byte-for-byte V2 resources may be claimed without changing their contents; legacy EvoSpec markers and any other occupied resource destinations cause a conflict. Review and remove or relocate old EvoSpec V1 resources yourself only when that is appropriate, then run the V2 install. Unrelated OpenCode and Spec-Kit files remain untouched.

OpenCode V2 does not load configured `instructions` entries. EvoSpec does not edit old `opencode.json` instruction references; any old entries remain user-owned configuration.

## Remove the integration

```text
cd <path>
evospec integrate opencode --remove
```

Removal deletes only resources named by a valid `.evospec/opencode-resources.json` manifest whose installed bytes still match the recorded hashes. It removes the V2 manifest and unregisters OpenCode using the same guarded writes and rollback as integration. Modified, unsafe, or unmanifested resources are preserved and reported as conflicts. Removal does not uninstall EvoSpec itself.

Remove a portable bundle manually as described in the [CLI guide](standalone-cli.md#native-distribution). `integrate opencode --remove` removes only project integration.

## Doctor and recovery

`evospec doctor` is read-only. It reports the manifest, registration, and resource states. `CURRENT` means the V2 resources match the manifest. `MISSING` or `STALE` means an owned V2 resource needs refresh. `CONFLICT` or `UNREADABLE` means manual review is required; doctor does not repair files or choose a recovery action.

The lifecycle protocol has a separate `/evospec.continue` command. Use it after reading `/evospec.context`, `/evospec.status`, or `/evospec.doctor` when returned guidance says continuation is legal. Treat terminal `NO_ACTION` and `USER` intervention as returned outcomes. Do not edit `.evospec` directly or invent a recovery step.

If context reports `initialization_state` as `UNINITIALIZED` or returns `INIT_REQUIRED`, run `/evospec.init` first. Integration registration is separate from lifecycle authority, so an integrated project can still require initialization.

## Troubleshooting

### A command or skill is missing

Confirm OpenCode V2 is running in the integrated project and inspect `evospec doctor`. After installation or refresh, restart OpenCode if its current session has not reloaded the local plugin and resource directories.

### Integration reports a conflict

Run with `--dry-run` to see the conflicting resource paths. The integration will not overwrite a user edit, an unmanifested file, or an old V1 installation. Preserve any needed content, resolve the collision explicitly, then retry.

### R6-B historical evidence in OpenCode

After a human explicitly reopens a Feature with the standalone `reopen-feature` CLI, `evospec_context` displays the current cycle and immutable history. The existing permission-gated `evospec_criterion_test_r3b` tool can validate a precisely named archived accepted Slice once a human has renewed its root-input coverage through `renew-r3b-coverage --slice-agreement-ref`. `evospec_accept_slice_outcome` accepts that optional historical reference and Core rechecks the archive, revision and fresh evidence. Neither tool activates a historical Task; the plugin never reopens the Feature or runs tests automatically.

### Nothing changes

`CURRENT` means the V2 resource bytes and ownership manifest already match. With `--remove`, no changes means no manifest-owned V2 integration is installed.

### I want to remove only EvoSpec files

Run `integrate opencode --remove` from the project directory or pass it with `--project`. Removal leaves unrelated OpenCode resources, configuration, and Spec-Kit material untouched. Unmanifested V1 resources are never deleted automatically.
