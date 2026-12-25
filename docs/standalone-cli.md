# Standalone CLI

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow. See [uv distribution](#uv-distribution) for availability.

## Explicit project setup

Available from source after v0.20.0. In an existing directory, empty or populated, run
`evospec init` to choose integrations in a terminal. For scripts, select one or both hosts.

```sh
evospec init --agent opencode --agent codex --dry-run
evospec init --agent opencode --agent codex
evospec doctor
evospec integrate --refresh
```

OpenCode receives `/evospec.<action>` commands and Codex receives explicit
`$evospec-<action>` skills. Setup leaves history, project content and provider configuration
alone. Request adoption separately through `/evospec.adopt` or `$evospec-adopt`.
Use `evospec help ACTION` for host intent and `evospec COMMAND --help` for CLI syntax.
Installing resources does not grant permission to run a workflow or authorize a decision.

Existing `integrate opencode`, `integrate codex` and `integrate codex --direct` keep their
legacy behavior. To switch modes, inspect `doctor`, preserve local edits and explicitly
remove the old integration with `evospec integrate AGENT --remove` before installing the new one.
The same removal command works for explicit actions. Use `--dry-run` to preview changes.
A copied project or a conflicting ownership hash requires manual inspection.

## Terminal review

Available from source after v0.20.0. Run in the project root or put
`--project <root>` before `review`. Use an exact Feature code or ID, even when
another Feature is active. No integration, model, network or MCP server is required.

```sh
evospec review 005
evospec review 005 --approve-all
evospec review 005 --close
```

The first command only displays the Feature, criteria, evidence reports and blockers.
Check the project, revision and all reports. Run `evospec review 005 --approve-all --close`
to perform both steps in one session. Type each displayed phrase in the terminal.
Enter or end of input cancels that step. Redirected input and output cannot confirm.

1. **APPROVE** accepts every displayed pending review report in one Core revision
   (up to 200). It never supplies missing reports or changes failed test results.
   For a subset or a rejection use the existing host review flow.
2. **CLOSE** uses a fresh review and a separate prompt for whole-Feature acceptance
   and closure. The Core still checks scope, documents, evidence and revision.
   If blocked, cancelled or interrupted, inspect the Feature again. Previously
   committed votes remain valid. Retry closure alone when ready.

Exit codes are 0 for success, 1 for cancellation or interruption and 2 for errors.
A trusted local operator controls the terminal. The terminal receipt identifies the
session and action, without proving who typed the phrase. A program controlling a
pseudo-terminal can submit input. Never automate a real owner's confirmation.
Older readers may reject grouped terminal receipts. Update all readers before use.

## Universal reads

Available from source after v0.20.0. Run in the project root or put
`--project <root>` before a local command. Existing plain `status` and `review FEATURE`
keep their terminal output. Append `--json` for a single [JSON v1 result](#json-v1-and-failure-semantics).

| Command | Result |
| --- | --- |
| `evospec status --json` | Compact state, current revision, blockers, omitted counts and next action |
| `evospec list` | Feature codes, IDs, status and the selected row marked with an asterisk |
| `evospec review 005 --json` | Review a specific Feature by code or exact ID |
| `evospec tasks 005` | Inspect that Feature's tasks. Omit the selector for the current selection |
| `evospec constitution` | Read the current Constitution |
| `evospec stack` | Read project technology choices and their basis |
| `evospec verify --preflight 005 --task T-ID --criterion C-ID` | Check eligibility without running a test |

Use actual IDs from the project. Add `--mandate D-ID` to preflight when a mandate exists.
For Constitution or Stack proposals use `--revision N --preview -` with a single UTF-8 JSON object
on stdin, or supply inline JSON. Supply only proposal fields, such as `stack_basis` and
`stack_markdown`. The CLI sets the preview phase. It accepts no approval or apply phase.
For an empty project, `list --json` returns revision zero and an empty array.
`status --json` returns `CONTINUITY_NOT_INITIALIZED` until authority exists.

### Fetch just the details you need

Use the revision from the same summary or list. For example, in PowerShell 7:

```powershell
$result = evospec status --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$result.continuity.feature) { throw 'Check project status' }
$state = $result.continuity
$offset = $state.feature.work_omitted.tasks.next_offset
while ($null -ne $offset) {
    $page = evospec review $state.feature.id --view tasks --offset $offset --revision $state.revision --json |
        ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $page.continuity.work_view -ne 'tasks') { throw 'Discard pages and refresh' }
    $page.continuity.work_items
    $offset = $page.continuity.work_next_offset
}
```

The other views are `criteria`, `increments`, `reviews` and `working_notes`. Start at zero,
follow the supplied cursor and discard earlier pages after a revision conflict. The normal
task view may abbreviate large collections. The detail view returns complete rows.

### Choose the reader

An explicit Feature overrides selection for one read. Without a target the session's selection
wins, then the newest open Feature by allocation order. No read changes the selection.
Local reads use a stateless identity by default. `evospec session open` prints a local handle
without writing a project file. Pass it before the command as `evospec --session HANDLE list`.
See [ordinary writes](#ordinary-writes) to change selection for one session.

For explicit OpenCode commands run `evospec --client opencode session open` once in the project
root. Keep its handle in that conversation and prefix calls with
`evospec --client opencode --session HANDLE`. It correlates CLI work, without attesting a native
OpenCode identity or granting permissions. Never substitute another session after losing the handle.

In a project with explicit Codex skills or Codex Direct, use `evospec --client codex status --json`.
Use that same prefix for every page. This requires the current registered root and native
Codex thread. Missing metadata never falls back to the local reader. Do not combine it with
`--project` or `--session`. JSON, client-bound and paged review cannot approve or close work.
Only the [plain interactive terminal flow](#terminal-review) accepts the protected flags.

## Ordinary writes

Available from source after v0.20.0. Start in a disposable project with PowerShell 7.
Keep one handle throughout the work. Stop on any failure and inspect status before continuing.

```powershell
$session = evospec session open
$list = evospec --session $session list --json | ConvertFrom-Json
$spec = @{
    title = 'Export reports'
    outcome = 'Download a CSV file.'
    criteria = @(@{ description = 'Document the format'; check_kind = 'review'; check_target = 'README.md' })
    tasks = @(@{ title = 'Explain the export'; criteria = @(0) })
}
$created = $spec | ConvertTo-Json -Depth 8 |
    evospec --session $session specify --revision $list.continuity.revision --data - --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw $created.error.detail }
$feature = $created.continuity.feature
@{ feature_id = $feature.id; plan = 'Document the CSV fields.' } | ConvertTo-Json |
    evospec --session $session plan --revision $created.continuity.revision --data - --json
```

For later steps, use the returned revision each time. Send one object through `--data -`
or use inline JSON. Supply the full `feature_id` for existing work. Use `use 005 --revision N`
to change just this session's selection. Bare `use` inspects it. To append a task, pass
`tasks --data -` with `feature_id`, `task_title` and `criteria_ids`. Omit the positional selector.

1. Inspect `implement` with `phase` set to `queue` or `preflight`. Pin preflight to a revision.
2. Send `phase: start` with the intended mode and scope. Keep `close_feature` false.
   Take the mandate ID from `continuity.feature.mandate.id`.
3. Use `phase: begin` with the Feature, mandate and Task IDs. After the actual work, use
   the same IDs and session for `phase: report`, with `result` and a factual `report`.
4. For `verify --data -` add the criterion ID. Include a report for review checks only.
   EvoSpec derives the check and its basis from preflight. A report still needs human review.
5. For authorized checks in trusted standard-library Python projects, run
   `test --revision N --data - --json` with the same session or client prefix. Supply exactly
   `feature_id`, `mandate_id`, `task_id` and `criterion_id`. The bounded runner checks for current
   evidence first. Inspect `observed_test.evidence_status` or `reused`. A successful CLI call may
   record a failed test. The runner executes project code and does not sandbox untrusted projects.

Explicit integrations and terminal sessions record `CLI_PYTHON_OBSERVED`. Direct retains
`CODEX_DIRECT_OBSERVED`. Reuse preserves the original source, attempt and evidence reference.
Older readers may reject new sources. Update readers before writing new evidence.
The host actions `/evospec.test` and `$evospec-test` report project behavior without writing receipts.
Arbitrary shell output cannot substitute for a Core observation.

See the [operation map](#operation-map) for `note`, `change`, `resume` and `converge`.
Use `resume --data '{}'` only after inspecting a pending publication. Supply the exact Feature
for task reconciliation. Manual journal conflict resolution and worktree-wide selection are
outside these commands. Run `upgrade-docs --revision N` without data only for a clean upgrade.
Use [terminal review](#terminal-review) for separate interactive approval and closure.

## Direct migration

Use the universal CLI for new shell workflows from source after v0.20.0. Keep
`evospec integrate codex --direct` as the project registration. Both command forms require
the same current registration, working directory and native thread. They share the Core ledger.
Switching syntax performs no conversion. A terminal handle cannot take over a Codex checkpoint.

Replace the prefix `evospec direct` on the left with `evospec --client codex` on the right.
Append `--json` to the new form. For writes use the current `--revision N` and one `--data -`
object unless noted. Inline JSON also works.

| Existing invocation | Preferred invocation |
| --- | --- |
| `read list`, `read use`, `read tasks` | `list`, `use`, `tasks [FEATURE]` |
| `read status` | `status` for compact state, then `review FEATURE` for detail |
| `read review` | `review FEATURE [--view VIEW --offset OFFSET --revision N]` |
| `read constitution`, `read stack` | `constitution`, `stack`. For previews add `--preview - --revision N` and omit the phase |
| `write use` | `use FEATURE --revision N` without data, session scope only |
| `write specify`, `write plan`, `write tasks` | `specify`, `plan`, `tasks` |
| `read implement`, `write implement` | `implement` with explicit phase and Feature ID |
| `read verify_preflight` | `verify --preflight FEATURE --task T --criterion C --mandate M --revision N` |
| `write verify`, `test verify` | `verify` for reports or artifacts, `test` for bounded observation |
| `write working_note`, `write change`, `write converge` | `note`, `change`, `converge` |
| `write resume`, `write upgrade_markdown` | `resume` for explicit recovery, `upgrade-docs --revision N` without data |

Existing scripts retain their JSON envelope and exit codes. Opt into JSON v1 explicitly.
Check the error code before reading `continuity`. Stop after denial or uncertain publication.
Never try another syntax to bypass a failure. The optional Olympus executor must keep
`direct TOOL OPERATION --ordinary --data -` and its existing revision, identity and permission
checks. It cannot change the worktree selection or initiate confirmation. Do not translate
that invocation into an unrestricted command. No Olympus installation is required.

Use `clarify --preview -` or `adopt --preview -` with the current revision. Keep legacy syntax for specialized conflict resolution
and optional Windows confirmation. Protected decisions stay separate from ordinary commands.
Retirement depends on parity and verified upgrade and rollback paths. No removal date is set.

### Reader and rollback boundary

Before recording a grouped terminal review, upgrade **every** reader to a build containing
[5237752](https://github.com/Edulynch/OpenCode-EvoSpec/commit/5237752b7698a4ce884c2a4f49ec7baaac42668a)
or a compatible successor. This is a source minimum. Released v0.20.0 rejects a group of
24 verdicts sharing a terminal receipt. A development wheel can still carry that version label.
Check the build provenance. Keep a consistent backup of the whole project before upgrading.
Preview a refresh with `evospec integrate codex --direct --dry-run`, check local edits, then
refresh the owned resources explicitly and run `evospec doctor` before resuming.

Switch back to the old syntax on the compatible runtime if needed. Downgrade the runtime only
when all records are readable by that build. Otherwise retain the compatible runtime or recover
a consistent pre-upgrade snapshot at its original root after reconciling subsequent work.
Never strip, split or rewrite receipts to make an old reader accept them.

## Supported CLI surface

The CLI delegates workflow requests to the shared Core.

- `evospec status` — read the Composed status projection.
- `evospec doctor` - read-only diagnostics. It checks the nearest directory
  with `.git` or `.evospec`, and recognizes `.opencode` in the current directory
  only. Auto-discovery stops before the home directory or filesystem root.
  `evospec --project <root> doctor` checks that exact root. If neither selects
  a project, doctor explicitly reports a runtime-only result.
- `evospec integrate opencode`, `evospec integrate --refresh`, and
  `evospec integrate opencode --remove` — manage manifest-owned OpenCode
  resources while preserving unowned or modified files.
- `evospec integrate codex` installs the [Codex project skill and MCP server](codex.md).
  Add `--direct` to choose the experimental CLI instead. Use `evospec integrate codex --remove`
  for either mode. Preview each command with `--dry-run`.
- `evospec direct` accepts [project-bound requests](agent-protocol.md#codex-direct) from a Codex shell.
  It requires an integrated Direct project and runs at the root without `--project`.
- `evospec version`, `evospec --version`, and `evospec -v` - print the same
  normalized version offline.
- `evospec update` — check the official GitHub repository for its latest
  stable release and print manual commands if a newer release is available.
  The check is read-only and does not take `--project`.

Version, status, and doctor do not check for updates. Runtime installation and
project integration refresh are separate actions.

Use the local CLI, OpenCode or Codex for workflow changes. Direct supports ordinary changes
and leaves protected actions pending by default. On Windows, `evospec direct confirm clarify`
opens an [experimental private review](codex.md#private-review) for a single new Feature decision.
Status and doctor do not initialize or recover state. The `ui` command and
embedded dashboard, already absent in v0.7.0, are retired in the current CLI.
A ready integration on a fresh project may report
`Authority: UNINITIALIZED` and still be ready to start. This is not a failure.
In OpenCode, Constitution consultation or history does not initialize
state. An explicit, permission-gated [Constitution update](opencode.md#project-constitution)
can initialize a fresh Composed ledger without creating a Feature.
`/evospec.specify` can initialize without a Constitution or add a Feature to
the same ledger. State-era CLI lifecycle and schema-upgrade commands are retired.

If `.evospec/state.json` is present, including a corrupt or symlink marker,
stop and preserve its bytes/tree. The Composed runtime does not read, recover,
convert, or delete it. For historical access, make a preserved copy manually
and use a compatible older version only against that copy; no migrator exists.
The explicit Composed `upgrade_markdown` operation is not a State converter.
See [refreshing Composed Markdown](opencode.md#refreshing-composed-markdown)
for existing projects. There is no dedicated static-heading or personal-task
browser objective CLI path.

### Install from source

Install from a trusted source checkout with Python 3.11 or newer. If the
consumer project needs a separate test environment, see [Python criterion
checks](opencode.md#python-criterion-checks). See [release
readiness](release-readiness.md) for the distribution boundary:

```sh
git clone https://github.com/Edulynch/OpenCode-EvoSpec.git
cd OpenCode-EvoSpec
python -m pip install .
```

Then run retained read-only commands against the target project:

```text
cd <target-project>
evospec --version
evospec status
evospec doctor
```

No PyPI release is used. See the distribution options below.

## Universal CLI contract

**Design for Feature 006, T001 ([#257](https://github.com/Edulynch/OpenCode-EvoSpec/issues/257)).**
The [read surface](#universal-reads) is implemented in source.
[Ordinary writes](#ordinary-writes) are in source. See [Direct migration](#direct-migration) for existing scripts.
This section does not announce shipped commands. See [supported commands](#supported-cli-surface)
and [terminal review](#terminal-review) for the current source. The protected review command
landed after v0.20.0.

### One workflow, separate clients

The CLI parses the command, resolves a project and client, validates the payload and renders the result.
All workflow clients call `WorkflowService.continuity`. Composed owns intent, session selection,
revision checks, documents, execution checkpoints, evidence and recovery. The CLI must reuse
`is_read_operation` and the [protocol schemas](agent-protocol.md) before dispatch. A read route
rejects a write phase. Output format changes neither effect nor permission.

| Client | Binding and lifetime | On mismatch |
| --- | --- | --- |
| Local terminal | Explicit project-bound handle for ordinary stateful work, described below | Fail before dispatch |
| Codex skills or Direct | Registered physical root and native thread UUID mapped to `codex:<uuid>` | Reject missing registration, wrong root or thread |
| OpenCode commands | Project-bound OpenCode CLI handle | Reject missing registration, wrong root or handle |
| Legacy OpenCode | Native plugin session in its worktree, with existing permission checks | Keep host errors and require the original session |
| Optional Codex MCP | Registered project, host thread and existing form channel | No fallback to shell approval |

The plain terminal is the default for standalone invocations. The Codex skill must explicitly
select `--client codex` for universal calls. Existing `direct` calls already select it. Reject
conflicting client selectors, local handles in a host session and project overrides on Direct.
If native thread metadata is present, never silently downgrade a host request to a local writer.
Legacy OpenCode installations retain their plugin. Never copy session IDs or permissions between clients. Share project
history through Core. Existing `direct ... --ordinary` keeps its narrower allowlist, JSON shape,
stdin handling, errors and revision requirements, including `close_feature=false` on start.

### Terminal session lifecycle

1. Resolve the exact current directory or explicit `--project` root. Only doctor searches parents.
   `evospec session open` returns a new opaque handle for that root. Opening a session
   is local and does not initialize a Feature, write a ledger or change any user's settings.
2. The handle is a versioned, caller-held locator carrying a random 128-bit session nonce and a
   binding to the canonical root, physical directory identity and Core repository identity.
   Use the same deterministic root identity before initialization. Do not include mutable revision,
   selected Feature, credentials or approval data. The handle only correlates work in a trusted
   local environment. It does not authenticate a person or make a process trustworthy.
3. Pass it explicitly as `--session HANDLE` on each ordinary terminal write and session-aware read.
   Validate the version and root binding before use and check the physical directory again before
   publication. Map only a valid handle to a stable `cli:<nonce>` Core session. Reject raw session
   IDs, copied or moved roots, replaced directories and foreign handles. No global current session,
   parent PID heuristic, environment configuration edits or second selection database.
4. Separate shells open independent handles. Passing a handle intentionally resumes the same
   session across processes. Discard it to stop using it. Loss of a handle never transfers a
   running attempt. Read the checkpoint and reconcile through the supported recovery flow.
   Do not start the same work again to regain ownership.

Invocation sequence from source after v0.20.0:

```text
evospec session open --json
evospec --session HANDLE list --json
evospec --session HANDLE use 005 --revision N --json
evospec --session HANDLE status --json
evospec --client codex status --json
```

The first command returns the local handle. Use the revision from list for the selection.
The final line illustrates a separate Codex invocation in its own integrated root.
It never inherits the terminal selection.

An explicit target resolves only inside the selected project. Resolve a Feature code to its exact
ID at the observed revision. A targeted read never changes selection. Without a target, reads
use Core's explicit session selection, otherwise its latest open Feature in allocation order,
otherwise none. Report the selection source. Stateless status keeps the existing read-only
identity. List on a new root returns revision zero and no Features. Do not invent a selection.

Require exact IDs for writes to existing work. `use` changes only the requesting session by
default. A worktree-wide action needs the existing explicit scope and authorization. An explicit
mutation cannot silently retarget a session or weaken an operation's active-Feature requirement.
Two sessions can read concurrently. All writers share one project revision and one active execution
checkpoint. After another writer commits, reread before acting. A matching revision alone cannot
transfer a task. Begin and report require the original session, root, Feature, mandate when present
and Task. Successful report records work, never an independent test result or owner verdict.

### Operation map

The following payloads describe the public contract. Use the existing Core field names and
validators for nested objects, allowed combinations and limits. A CLI selector is resolved
before dispatch. R means read, W means revision-bound mutation, P means a separate protected
interaction. Every row uses the result and failure rules below.

| Public surface | Core operation and effect | Payload or restriction |
| --- | --- | --- |
| `session open` | Local locator only | Exact root, no caller-supplied identity |
| `status`, `list` | R status, list | Current selection or list, optional exact selector for list |
| `review FEATURE` | R review | Feature ID, optional work view and offset at a pinned revision |
| `use` | R use without data, W use with target | Exact Feature, session scope by default |
| `specify` | W specify | Title, outcome, criteria, optional increments, tasks and plan |
| `plan` | W plan | Feature, plan text, bindings or work rows. Preserve 16,384 UTF-8 bytes |
| `tasks` | R tasks with Feature only, W tasks to append | Task title, criteria IDs, optional increment, dependencies and mandate |
| `implement` | R queue or preflight, W start, begin or report | Scope and mode on start, Task on begin, result and report on finish |
| `verify` | R verify_preflight, W verify | Feature, Task, criterion, applicable mandate and basis. Check artifact or report review |
| `test` | Bounded observation then W verify | Authorized runner and preflight IDs only. No supplied commands, exit codes or digests |
| `note` | W working_note | Feature, current note basis and question/answer or policy-permitted group. Unverified |
| `change` | W change | Explicit amendment of outcome, criteria or corrective work |
| `resume` | W resume | Explicit reconciliation or journal resolution, never auto-replay |
| `converge` | W converge | Exact correction criteria and task fields, no dependencies |
| `upgrade-docs` | W upgrade_markdown | Explicit clean-document upgrade only. No implicit migration |
| `constitution`, `stack` | R consult or preview | Consult current terms. Apply remains protected |
| `clarify --preview -`, `adopt --preview -` | R clarify or adopt | Supply the revision and proposal fields. Existing protected routes handle decisions |
| `adopt --discover -` | R adopt | Supply a JSON object with a nonempty `sources` array of authorized local paths |
| `review FEATURE --approve-all` | P review_decision | Exact displayed pending reports and document basis, at most 200 per batch |
| `review FEATURE --close` | P complete | Fresh basis, checks and separate interactive whole-Feature confirmation |

Writes include current mandate and Constitution assessment where required. Keep adoption,
governance, policy changes, discontinuation, replacements, manual receipts and selective verdicts
on their existing authorized channels. No new ordinary `decide`, `accept` or `close` verb.
The local review flow uses fresh terminal receipts, independent of ordinary handles.
Keep both prompts interactive. Refuse redirected confirmation and protected flags with JSON.
A cancelled close leaves a previously confirmed batch intact.

Existing utilities stay outside the new workflow envelope. Version and help are local reads.
Doctor inspects readiness (0 ready, 1 attention, 2 error). Update checks release metadata
without installation. Integrate manages owned resources and the locator, with list and dry-run
for inspection. Keep their existing text and exit codes, including 2 for skipped indexed updates.
See [Direct](agent-protocol.md#codex-direct) for its unchanged wire and confirmation boundaries.

### JSON v1 and failure semantics

Text remains the default. For new ordinary commands, `--json` requests version 1. Emit one
UTF-8 JSON object and a newline on stdout, no prompts or progress. Use stderr for diagnostics.
On a syntactically valid JSON request, including a rejected payload, return exactly one of
these envelopes. The list example represents an empty project at revision zero.

```json
{"schema_version":1,"operation":"list","continuity":{"mode":"COMPOSED","revision":0,"features":[]}}
```

```json
{"schema_version":1,"operation":"plan","error":{"code":"STALE_REVISION","detail":"Read current state."}}
```

Use the canonical operation name. The local session-open exception returns `operation` equal to
`session_open` and `session: {"handle":"..."}` instead of continuity. Do not repeat the handle in
subsequent responses. Clients ignore additive fields and reject unknown major versions. No
mixing success and error. Preserve Core codes and omit raw payloads and secrets from errors.
CLI syntax errors before command dispatch retain usage on stderr and exit 2.

Use at most one `--data` JSON object inline or via `--data -` on stdin, bounded to 1 MiB UTF-8.
Reject duplicate keys, unknown fields, caller-provided authority and contradictory targets.
Supply one nonnegative `--revision N` for mutations, including zero for first specification.
For protected prompts the CLI captures the revision and basis itself. Use the returned revision
even after a no-op. Compact output must retain omissions, next action, blockers, recovery signals
and separate technical, human and closure states. Fetch detail pages at the same revision.

| Exit | Meaning | Caller action |
| --- | --- | --- |
| 0 | Operation returned a result | Inspect readiness and evidence. Failed or unavailable checks can be valid results |
| 1 | Human cancelled or interrupted the interactive command | Reread state before continuing |
| 2 | Invalid request, binding, conflict, permission or operational failure | Inspect the code and reconcile |

Reject failed admission without changing authority or managed documents. Use `INVALID_REQUEST`
for invalid shapes, `INVALID_SESSION` for missing or malformed handles, `INVALID_PROJECT` for
root mismatches and `FEATURE_REQUIRED` for unavailable targets. Preserve `CONTINUITY_NOT_INITIALIZED`
on uninitialized workflow reads where Core raises it. For `STALE_REVISION` reread and reconsider.
For `OUTCOME_UNKNOWN` reconcile the original attempt. On `WRITE_PERMISSION_DENIED` stop at the
host boundary. For recovery or uncertain publication inspect the journal through Core before
retrying. An interrupted publication cannot be assumed to have left the project unchanged.

### Qualification boundary

The offline regression `test_universal_session_contract_across_projects_and_processes` exercises
existing Core identities in two disposable roots, concurrent reads, explicit targeting, stale
and foreign requests, and begin/report across child processes. The protected review regression
tests the separate interactive path. Neither fixture implements or certifies the planned handle,
new commands, native host interaction or JSON v1. Qualify those separately before advertising them.

## Codex and shared projects

The [Codex preview](codex.md) installs one project skill. The default MCP mode manages a delimited
server entry. Direct leaves Codex configuration untouched. The manifest is `.evospec/codex-resources.json`.
An existing unowned skill, a conflicting server, invalid TOML, an edited block or a redirected path
stops installation. MCP removal deletes a newly created config file only when it would be empty.
Refresh preserves the selected mode. To switch, remove the integration, install the other mode
and reopen Codex. Neither removal nor a mode change deletes the project history.

`doctor` inspects the connected hosts and reports the most severe result. It checks files and bindings
offline. Client trust, skill discovery and actual approval behavior need a running host.

Both integrations use `.evospec/integrations.json`. Run `evospec integrate --refresh --dry-run`
to preview the changes for all registered hosts. Local refresh preflights all providers and rolls
back a failed publication together. Indexed updates require existing registration, ownership and
the same physical project. Removing one provider keeps the other enrolled.
A generated Codex binding includes the local interpreter, package and project identity.
Use a local refresh to rebind a moved checkout, then reopen Codex at that root.

## OpenCode Installation Utility

`integrate opencode` installs the packaged plugin, skill and companion, tracked
by `.evospec/opencode-resources.json`. The plugin registers all seventeen
[EvoSpec commands](opencode.md#current-composed-integration); there are no
installed EvoSpec command templates. Integration does not edit `opencode.json`,
add project Node dependencies, or initialize workflow authority.

Preview an installation:

```text
cd <repository>
evospec integrate opencode --dry-run
```

Apply the installation:

```text
cd <repository>
evospec integrate opencode
```

To refresh only this repository rather than [the projects in the per-user index](#update-or-uninstall):

```text
cd <repository>
evospec integrate --refresh
```

The provider registry and per-resource ownership manifest are separate tool-owned state under `.evospec`; they do not alter lifecycle state. Refresh dispatches registered providers and recognizes a valid V2 manifest. It does not adopt or migrate V1 integration resources or infer an integration from arbitrary `opencode.json` configuration.
Refresh removes retired command files only when the manifest
owns their unchanged bytes, and preserves modified or foreign files.
If the CLI warns that the project operation completed but inventory is not
confirmed, the local install, refresh, or removal still exits with status `0`.
On Windows, the optional per-user index relies on Windows to enforce filesystem
access. EvoSpec does not inspect ownership or certify that other accounts
cannot modify the index. Keep the profile isolated using OS access controls;
the index locates projects but does not grant ownership of their resources.
If the OS denies access, EvoSpec reports the denial rather than resetting the
index. Explicit `integrate list` and `integrate update` exit with status `2`
if the index cannot be read safely.

Remove manifest-owned V2 resources whose bytes still match their recorded hashes:

```text
cd <repository>
evospec integrate opencode --remove
```

Removal unregisters OpenCode. `--refresh` is provider-less and cannot be combined with `opencode` or `--remove`.

The utility stops on conflicts instead of overwriting unrelated files. An exact byte match to a packaged V2 resource can be claimed without rewriting it; all other unmanifested files remain conflicts. Unmanifested V1 resources are preserved and are never migrated or deleted automatically. OpenCode V2's native command surface and the provider-neutral agent protocol are documented in [opencode.md](opencode.md) and [agent-protocol.md](agent-protocol.md).

## uv Distribution

Use these v0.18.0 examples once the official [stable v0.18.0 release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.18.0)
is publicly available. For another published version, use the CLI guide at its
[release tag](https://github.com/Edulynch/OpenCode-EvoSpec/releases).
The wheel is the end-user install; the sdist is provided for source builds.
EvoSpec is distributed through GitHub Releases, not PyPI. Do not install by package name alone.

1. Save the wheel and `SHA256SUMS` from the same official stable release.
   Compute SHA-256 (`Get-FileHash -Algorithm SHA256` on PowerShell or
   `sha256sum` on Linux). Compare against the single record for the wheel's
   exact filename. Stop on a missing, duplicate or mismatched record.
   The manifest checks download integrity, not independent publisher authenticity.
2. With [uv](https://docs.astral.sh/uv/getting-started/installation/) installed,
   install the verified wheel as your ordinary user, outside the consumer project.
   EvoSpec needs Python 3.11 or newer; the example requests 3.11.

   ```text
   uv tool install --no-index --python 3.11 ./evospec-0.18.0-py3-none-any.whl
   ```

3. Confirm `evospec --version` matches the tag without `v`, and run
   `evospec doctor` outside a project. uv installs `evospec`, `evospec-agent`,
   and `evospec-agent-protocol` into its user executable directory. If necessary,
   locate it with `uv tool dir --bin` and invoke `evospec` by full path, or use
   uv's documented PATH setup and open a fresh shell. Inspect existing
   resolutions with `Get-Command evospec -All` in PowerShell or `type -a evospec`
   in Bash before updating any project. Do not force a name collision.

No project integration is installed or modified by these steps.

### Update or uninstall

- **Check:** Run `evospec update` from any working directory. It compares the
  installed version with the official repository's latest published stable
  release as designated by GitHub. It reports whether you are up to date or
  ahead, and exits `2` if the release cannot be checked. It does not install
  anything or change projects.
- **Install manually:** If a newer release is available, close running EvoSpec
  processes and run the printed `uv tool install` command for the exact Git tag
  if you use the Git-tag route. For a wheel, verify the newer official wheel
  and use the [wheel installation steps](#uv-distribution); for other installs,
  use your original installer.
- **Refresh indexed integrations:** After installation succeeds, confirm the
  new runtime with `evospec --version`, then run the printed
  `evospec integrate update` command from any working directory. It visits only
  projects in the per-user index. Use `evospec integrate list` to see them; for
  a locally registered project not listed, run `evospec integrate --refresh`
  in that project. See [batch refresh](opencode.md#refresh-enrolled-projects)
  for per-project results and dry run. Refresh does not move
  [embedded Stack choices](opencode.md#technology-stack).
- **Refresh existing Composed Markdown:** After verifying the new runtime
  and refreshing the integration, open that project in OpenCode and explicitly ask
  EvoSpec to refresh its Composed Markdown. This is separate from integration
  refresh. The [permissioned Markdown refresh](opencode.md#refreshing-composed-markdown)
  checks the current revision and admitted document bytes. Preserve and reconcile
  unadmitted edits first; do not reset documents to force a refresh. A repeat
  refresh on already-current documents is a no-op.
- **Uninstall:** Before removing the runtime, refresh enrolled projects to a
  different working runtime or explicitly remove their integrations with
  `evospec --project <project> integrate opencode --remove` and, where applicable,
  `evospec --project <project> integrate codex --remove`. Then run
  `uv tool uninstall evospec`. This removes the uv-managed runtime and its
  launchers, not project integration files, specifications or workflow authority.

### Manual archive installation

The published [v0.6.0 release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.6.0)
has portable Windows/Linux x86_64 ZIPs that do not need Git or Python.

1. From the official [v0.6.0 GitHub Release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.6.0),
   save the ZIP for your platform and `SHA256SUMS`. Use a stable release
   tag, not a draft or prerelease.
2. Compute the selected archive's SHA-256 and proceed only if it matches the
   single record for that exact filename in `SHA256SUMS`. For example:

   ```powershell
   Get-FileHash -Algorithm SHA256 .\evospec-0.6.0-windows-x86_64.zip
   ```

   ```sh
   sha256sum evospec-0.6.0-linux-x86_64.zip
   ```

   A checksum from the same release checks integrity, not independent
   publisher authenticity. Stop on a mismatch or missing record.
3. Inspect the archive before extracting. Expect one top-level `evospec/`
   directory with the three launchers and `_internal/`. Reject paths that
   escape that directory, links, or other unexpected entries. Extract into a
   new trusted local directory outside the project, preserving executable
   permissions on Linux. Keep the bundle together, then run the executable
   by its full path with `--version` and compare the result with the release
   tag (without `v`). No PATH change is required.

### Switch from v0.6.0

1. Keep the v0.6.0 bundle intact while installing the verified new wheel. If
   a v0.6.0 command shadows uv, use the uv entry by full path and confirm
   its version. If uv refuses a collision in its executable directory, stop:
   identify the conflicting file and move or remove it only if you can prove
   it is a registration for your own old bundle. Do not overwrite it by force.
2. From the verified new runtime, use `--project <project> integrate --refresh`
   for each existing integration or `--project <project> integrate opencode`
   for a new one. The old project binding does not switch with shell PATH.
   Refresh honors manifest ownership and stops on conflicts; resolve these
   without deleting user resources. Check each binding with `doctor` and reload
   OpenCode if needed before retiring the old runtime.
3. Once no project or process uses the old bundle, remove only its known user
   PATH entry or launcher/symlink (if you configured one) and the single verified
   unpacked bundle. Leave other versions, unrelated files and user PATH entries,
   project specifications and `.evospec` authority untouched.

## Related Boundaries

The current CLI has no Semantic Lock commands; [State-era lock behavior](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/semantic-locks.md) is historical. See [architecture](architecture.md) for current persistence and authority.
