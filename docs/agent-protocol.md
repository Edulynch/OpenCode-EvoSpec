# Agent Protocol

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow.

## Codex MCP

The [project skill](codex.md) uses a local stdio server. `codex_mcp.py` handles JSON-RPC initialization,
tool discovery and form replies. `codex_tools.py` binds requests to `WorkflowService`, the same
Composed authority as the OpenCode and [Direct](#codex-direct) routes below.

- Each call takes `operation`, optional object `data` and a nonnegative `expected_revision` for writes.
  Results contain a JSON text item with `continuity` or `error`. Reads can require a revision for
  pagination, check preparation or a decision preview. Start with `read` and `status` or `list`.
- The trusted Codex client supplies `_meta.threadId` outside tool arguments. Core receives
  `codex:<thread UUID>`. The server checks the exact launch directory, physical identity and current
  registration. This separates threads and prevents accidental retargeting of copied projects.
  A local process with write access to the project is outside this trust boundary.
- **read** follows Core's effect classifier. **write** allows ordinary revision-bound changes.
  Both return compact work projections. Codex owns its tool permissions. The project configuration
  requests approvals for writes. No credentials, inference provider, hooks or global config are installed.
- **decide** runs a fresh preview for Clarify, Constitution, Stack and Adopt. It binds the response
  to the exact Core proposal. Review selects one pending `evidence_ref` and a proposed verdict.
  Complete targets the selected Feature and derives the acceptance ID and document basis on the server.
  Each operation requires a distinct [MCP form](https://modelcontextprotocol.io/specification/2025-11-25/client/elicitation).
  Missing support, cancellation, mismatched responses and stale revisions fail closed.
  The request ID identifies a host response. It cannot prove a person saw a particular UI.
- For `verify`, send only the preflight identifiers and any review report. Core observes artifacts.
  Python and Node test receipts require an exit code and digest supplied in the **decide** form.
  Core records `CALLER_FORWARDED_UNATTESTED`. Do not submit an OpenCode shell observation through Codex.
- The server accepts newline-delimited requests up to 1 MiB and refuses a form larger than 32 KiB.
  Inspect [the packaged skill](../evospec/resources/codex/SKILL.md) for operation examples.

## Codex Direct

The experimental [Direct skill](../evospec/resources/codex/DIRECT.md) uses one CLI process per request.
`codex_direct.py` sends the same operation, revision and data to `codex_tools.Project` as MCP.
Both routes use Core's effect classifier, validation, project lock and compact projections.

```text
evospec direct read list
evospec direct read status
evospec direct read review --revision N --data -
evospec direct write plan --revision N --data -
```

- `--data` takes one UTF-8 JSON object of up to 1 MiB. Omit it for `{}` or use `-` to read stdin.
  For example, plan data contains `feature_id` and `plan`. Duplicate JSON keys and non-finite numbers
  fail validation. Writes require the exact last observed nonnegative `--revision`.
- Run at the physical project root. The CLI checks Direct registration, skill ownership, runtime and
  project binding. It rejects `--project`, missing or malformed thread context, and host attribution fields.
  Codex passes [`CODEX_THREAD_ID`](https://github.com/openai/codex/blob/main/codex-rs/exec-server/README.md#command-metadata)
  to its shell. EvoSpec uses `codex:<thread UUID>` for continuity. Local environment variables are mutable
  and cannot establish who answered a question. The adapter cannot sandbox a process with project access.
- `read` covers inspection and previews. `write` covers ordinary changes such as `specify`, `plan`,
  Task execution reports and `verify` for Core-observed artifacts or review reports. Neither runs tests.
  A review report remains subject to independent review.
- `decide` is a stop signal for protected operations. Direct returns `CONFIRMATION_REQUIRED` before
  calling the decision handler. This also applies to requests for a mandate with `close_feature: true`.
  Direct has no queue or automatic fallback. Reopen the current proposal through a trusted host.
  Chat answers, hook output, shell approvals and hand-written receipts cannot authorize an admission,
  review verdict, acceptance or closure through Direct.
- A successful call returns JSON with `continuity` and exit 0. Adapter errors return `error.code` and
  `error.detail` with exit 2. Invalid CLI syntax prints usage on stderr. On `STALE_REVISION`, read again
  and reconcile. On `INVALID_PROJECT`, check the CLI location, mode and root with `evospec doctor`.
- `WRITE_PERMISSION_DENIED` means the OS denied writing the initial journal before replacement.
  Stop and [check access to the same project](codex.md#direct). Once writable, read the current revision.
  A failure publishing documents after journaling retains `RECOVERY_INCOMPLETE`. A directory sync failure
  after replacement can return `PUBLICATION_UNCERTAIN`. Inspect status before replaying any change.

<a id="private-review"></a>

### Discontinuation

The project decision maker can permanently stop one selected open Feature, including its unfinished
Tasks. Use `CANCELED` for withdrawal or `NO_GO` for a decision against proceeding. Both keep the
original criteria, attempts, checks, reviews, notes and prior cycles. Neither creates a passing result,
acceptance, successful closure or release authority. The permission boundary is the trusted host.
A session identifies the channel, not a verified legal identity.

- In OpenCode run `/evospec.discontinue NO_GO FEATURE_ID REVISION REASON` directly.
  The native handler rejects queued commands and rechecks the selection and session after permission.
- In Codex MCP, `decide` with operation `discontinue` takes the exact revision, `feature_id`,
  `outcome` and `reason`. The form must confirm the specific decision. Direct can inspect the result
  and recover publication. Its decision request returns `CONFIRMATION_REQUIRED`.
- Reconcile any unknown execution first. Resume paused work before making the decision. Use a visible
  single-line reason of at most 1024 UTF-8 bytes. Omit secrets. The Core checks the current document
  basis and stores the Feature ID, cycle, reason, outcome, publication revision and host provenance.
- A journal publishes the Feature status and index row together. After an interruption, inspect status
  and use `resume` for pending publication only. A stale revision or repeat request cannot append a
  second outcome. On restart, inspect the entry through `list` or explicit `review`. Session selections
  can still display history. Automatic selection skips discontinued work.
- Revisit the outcome with a new Feature referencing the old ID. The original stays read-only.
  Existing entries keep their old shape. Upgrade both clients before first use. Older readers
  reject an unknown Feature status and must not rewrite the ledger.

### Technical readiness and human decisions

Read the same three fields on the Feature in Direct and OpenCode via `status` or `review`.
They are derived at read time. Reading them never admits a decision, runs a check or closes work.

| Field | Meaning |
| --- | --- |
| `technical_readiness` | Whole-Feature engineering progress, exact blockers and the next action |
| `human_readiness` | Pending and rejected review counts, next review IDs and acceptance status |
| `close_readiness` | Existing protected completion checks and blockers |

`technical_readiness.status` is `COMPLETE` when required Tasks have attributable successful work,
objective checks have current observed passes and subjective reports are available for review.
Each check must cover its own Task and criterion. A working note, manual checkbox, forwarded result
or review report cannot pass an objective check. A current rejection requires corrective work.
An open Feature can be technically complete while human review or acceptance is pending.

For `BLOCKED`, inspect `blockers[].reason` and the IDs alongside `next_action`. Reconcile unknown
effects before retrying. Resume a pause only when authorized. Reverify stale evidence without
repeating completed work. Respect the active mandate even when blockers exist outside its scope.
Compact status shows up to five blockers and includes `blocker_count` when truncated. Read `review`
for the full list. Closed work is `HISTORICAL` until it evolves or reopens.

`REVIEW`, `ACCEPT` and `CLOSE` indicate outstanding human steps. Only the existing authorized
workflow can record them. None of these fields grants permission to publish a release.

### Observed Python tests in Direct

For a trusted standard-library project and authorized test execution, use
`evospec direct test verify --revision N --data -`. Pass exactly `feature_id`, `mandate_id`,
`task_id` and `criterion_id`. Direct reads the bound `python-unittest` module from Core after an
attributable implementation report. Arbitrary commands, supplied outcomes, MCP and `--ordinary` are
outside this route. No user decision or acceptance follows from a test.

The runner uses the EvoSpec interpreter with `-I -S -B`, a minimal environment, no stdin and a
30-second process timeout. It copies only Python sources into a temporary working directory.
It skips dot entries, `venv`, `node_modules` and `__pycache__`, rejects links and limits traversal
to 4096 entries, 24 levels and 8 MiB of sources. The fingerprint covers paths, bytes, interpreter
version, platform and runner policy. Use compatible clients before writing new receipts.
Only use self-contained, trusted tests. The child inherits host permissions and can still access
external resources. The snapshot cannot establish the freshness of external data or services.

Core records the attempt, scope, method, source `CODEX_DIRECT_OBSERVED`, input digest, exit code
and digest of the completion summary. Project output is discarded. Inspect `observed_test` for
`VERIFIED` or `FAILED` even on CLI success. No completed tests, skips, incomplete output, denial or
timeout leave no new receipt. Reread status after interruption and recover any pending journal.
Drift invalidates reuse. A current success returns `reused: true` and `reusable_evidence` at the
same revision. OpenCode can reuse it as well. Forwarded receipts and review reports cannot supply
this observation.

### Project approval policy v1

The policy controls how Codex Direct records routine answers for **all Features in one project**.
Read `status.approval_policy` or the working notes page. Absence means STANDARD and needs no migration.
Update both clients before opting in. Older readers can reject the optional `approval_policies` history,
even after rollback.

| Operation | STANDARD | GROUPED | EXPLICIT |
| --- | --- | --- | --- |
| Direct working notes | One answer | One answer or up to eight independent answers | Disabled. Use protected clarification |
| Material clarification | Existing authority | Existing authority | Explicit confirmation required, including Core callers |
| Reports and tests | Evidence rules unchanged | Same | Same |
| Review verdicts, acceptance, closure, discontinuation | Existing protected channel | Same | Same |
| Constitution, Stack and policy changes | Explicit authority | Same | Same |

Select a current open Feature as the review context. Resolve pending execution first.
The owner runs `/evospec.policy GROUPED FEATURE_ID REVISION` directly in OpenCode and grants permission,
or confirms Codex MCP `decide approval_policy` with `feature_id`, `version: 1` and `mode: "GROUPED"`.
Use the same route with STANDARD to roll back. Direct leaves the request pending without confirmation.
Each change appends a revision, source, session, message and context Feature. It never edits prior evidence.

In GROUPED, ask unrelated questions together. Send Direct `write working_note` with the exact revision,
`feature_id`, `note_basis` and `items` instead of a single pair. Each item has `question`, `answer`
and optionally `supersedes`. Never group a question that depends on another answer.
Active matching protected agreements are reused by zero-based index in `reused_agreements`.
If all match, nothing is written. Other answers remain unverified. A conflict, duplicate normalized
question, stale document basis or changed policy invalidates the whole batch. Reread before retrying.

### Conversational working notes

Use compatible clients before the first write. Existing projects need no migration, but older
readers may reject the optional `working_notes` field after a note is saved.

1. Select an open, unpaused Feature. Read `review` with `feature_id` and `work_view: "working_notes"`.
   The response binds `note_basis` to the project, Feature, revision and document digests.
2. Use Direct `write working_note` at that revision with `feature_id`, `note_basis`, `question` and
   `answer` (single lines up to 512 and 2048 UTF-8 bytes respectively). A correction must include
   `supersedes` with the latest ID and a different answer. Reread after a stale or uncertain result.
3. The receipt includes `working_note` with a stable version ID, revision, `source: "AGENT_REPORTED"`
   and `verified: false`. The state journal appends one row, up to 1000 per project. Status exposes
   `working_note_count` including history. Both clients read newest first, four rows per page.
   Pass `work_next_offset` back as `work_offset` at the same revision until null.

Questions match by NFKC normalization, case folding and collapsed whitespace. Paraphrases may differ.
A different answer to the same protected question returns `DECISION_CONFLICT`. A later conflicting
agreement marks the row `conflict: true`. Conflicting and superseded rows have `current: false`.
Treat current notes as unverified context only. They grant no authority or evidence. Use `change`
to amend a requirement and invalidate affected evidence. Protected decisions keep their original source.

### Ordinary executor requests

An optional host adapter can restrict a single Direct call with `--ordinary`. This is the
[Olympus executor contract](https://github.com/Edulynch/OpenCode-EvoSpec/issues/233).
It uses the current integrated root, native Codex thread and existing Core lock. It grants
no permissions. The host must authorize the exact operation, arguments and project first.
An offline assessment, a role name or a chat response cannot authorize execution.

```sh
evospec direct read status --ordinary
evospec direct read list --ordinary
evospec direct write use --ordinary --revision N --data -
```

Use UTF-8 JSON on stdin. Start with an existing Feature. Read the returned revision after
every request, even when selecting the currently active Feature leaves it unchanged.

| Operation | Required scope |
| --- | --- |
| Read status, list, use, tasks, review, constitution or stack | Existing read schemas and phases |
| Write use or plan | Current revision and exact `feature_id` |
| Write implement, phase start | Same Feature, requested scope and explicit `close_feature: false` |
| Write implement, phase begin or report | Same Feature, exact `mandate_id` and `task_id` |
| Read verify_preflight or write verify | Same IDs, current revision and exact `criterion_id` |

Each session retains its own selection. Another session can advance the project revision.
On `STALE_REVISION`, stop, read status again and reconcile before issuing a new request.
Never increment a revision locally or replay a failed write. Use the same thread for begin
and report. Leave pending work for reconciliation if that thread is unavailable.

Protected decisions remain pending. This route never opens a window, changes transport or
submits a terminal approval as human evidence. Missing or stale Direct blocks only this
integration. Inspect the project with `evospec doctor` before a reviewed refresh.
An OpenCode session may select the same Feature with `use`, then read `status` with
`decision_view: "history"` at the returned revision. Selection can itself advance the revision.

### Experimental private review

`evospec direct confirm clarify --revision N --data -` is a separate, explicit Windows CLI command.
Send one new Feature clarification with `feature_id`, `question` and `decision`. The optional scope
and phase can only be `FEATURE` and `apply`. Use visible single-line text. The shared tool dispatcher
rejects `confirm`. The [walkthrough](codex.md#private-review) covers user interaction and cancellation.

- Core previews the change at the supplied revision. Only the ledger and this Feature's decision document
  may change. The panel shows their paths, project, Feature, revision and exact text. Insufficient display
  space, unsupported sessions or unavailable desktop rights leave the proposal pending.
- A local guard process holds a return handle and checks that the private desktop denies ordinary access.
  It can restore the original desktop but cannot approve. The panel accepts a foreground mouse press and
  release on the enabled button. Timeout, lost focus, interrupted review or failed return cannot authorize a write.
- After a verified return, the adapter rechecks the project, thread, revision and preview. A process-local
  grant expires within 60 seconds of preparation. Core consumes it once, checks the preview binding under
  the writer lock and rechecks the context before publication. The CLI accepts no caller-supplied receipt.
- This is a local interaction signal. It does not authenticate a person or isolate hostile code in the same
  process. Windows can also classify UIAccess input as [hardware-origin input](https://learn.microsoft.com/en-us/windows/win32/api/winuser/ne-winuser-input_message_origin_id).
  Do not use this experiment for security-sensitive approvals.

### Direct clarification history

Core can read two local experiment sources in schema 1 decision history. A Feature clarification keeps
its original Codex thread, request ID, revision and document digest. No migration rewrites the record.

| Source | Request prefix | Recorded interaction |
| --- | --- | --- |
| `CODEX_DIRECT_WINDOWS_HELLO` | `codex-direct-hello:` | Local confirmation with Windows verification |
| `CODEX_DIRECT_LOCAL_CONFIRMATION` | `codex-direct-local:` | Local click without identity verification |

Each prefix must match the source and carry a unique, lowercase UUIDv4 in 32 hexadecimal digits.
These records can only introduce a Feature decision. They cannot supersede another decision or approve
project governance, verification, acceptance or closure. A pending publication must preserve prior history
and write only that Feature's decision document.

These labels describe stored history. They provide no proof of identity and grant no permission to
`direct decide`. Keep both hosts on compatible Core builds.
An older reader can report `CORRUPT_CONTINUITY` for an unknown source. Preserve the files and use
a compatible reader to inspect them.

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

The Composed operation set is `adopt`, `constitution`, `stack`, `specify`, `clarify`, `plan`, `tasks`,
`implement`, `use`, `change`, `status`, `list`, `review`, `converge`, `verify`, `review_decision`,
`resume`, and `upgrade_markdown`, plus the dedicated host-only `complete`.
`resume` is internal recovery for a
pending publication, checkpoint or previously persisted pause/detour; there
are no new pause, detour, manual Task-status or reopen writes.
The adapter's read-only `verify_preflight` resolves the exact Feature, Task,
criterion, and mandate before host permission or execution. It can return
`reusable_evidence` (receipt reference, source and recorded revision) for a
current passing host-observed shell or Core-observed artifact receipt. The
artifact digest must still match. No hint is returned for a failed or missing
check, a different Task, drifted scope, or caller-forwarded outcomes. The hint
does not perform a write or grant permission. After a supported
check, the adapter confirms the same targeted basis and submits the exit code
and output digest against the current Core revision. An `observed-shell`
criterion instead reuses a terminal OpenCode tool result. Its host-only
`verify` call additionally carries `shell_observation` (source session,
message and tool call IDs, start/end times and Task attempt). Core checks the
originating Task's closed interval or the current revision prepared by the
host for a fresh check. A prepared result must finish before the next host
preparation in that session; identical commands on different Tasks are not
interchangeable. Core rejects old or repeated observations and
does not accept a prose report as an exit code. No repository snapshot or
arbitrary result-import operation is provided. Successful responses carry `continuity`; their shape
depends on the operation. Errors carry a
structured `error`. Use exact IDs and the revision read from Core for every
mutation; stale revisions are rejected, not rebound or automatically retried.
The OpenCode bridge selects compact work replies at launch with
`--opencode-compact`; this is not a request-envelope field. `continuity.feature`
contains the relevant Feature and its current mandate without historical
copies. An optional `next_verification` supplies `task_id` and `criterion_id`
for `verify` at the returned revision, under that Feature and mandate. It may
coexist with `next_task`: successful implementation can unblock a dependent
without satisfying its prerequisite's evidence. The hint defers shared
checks while another linked Task in scope still needs implementation, and
does not schedule subjective evidence ahead of eligible implementation.
When no Task is eligible, a shared objective hint is advisory: use it only
if this Task's own check is demonstrable without the unfinished work.
Compact Task rows and paged `review` with `work_view: "tasks"` expose other
`advisory_criterion_ids` for that Task at the same revision.
Successful compact `implement` begin and report writes and individual
`verify` results can include a `receipt` with phase, Task ID and status.
Verification also identifies the criterion, evidence reference and state.
The inline rows focus on that Task and relevant checks. Increments and
unrelated work may be absent. Use the returned revision, whole-Feature
progress and next targets. Keep the original mandate scope. Read status
after a session change or use a targeted review page for missing detail.
When the focused detail exceeds the budget, ordinary paging applies to
the full lists. A fresh begin acknowledges one checkpoint. Later reads
still require reconciliation of an unresolved execution. Start, blocked
or unknown reports, failed checks, full callers and errors retain their
existing projections.

Native completion uses the private `--opencode-completion`
projection for status and atomic completion responses: only the selected
Feature's summary, readiness, receipt identity and basis digest cross the bridge.
Explicit `review` or decision detail retains its full contract.
Compact status and write replies can omit oversized work groups. The
`feature.work_omitted` entries report each group's `total` and `next_offset`;
progress and the next action still describe the full Feature. Use read-only
`review` with the exact `feature_id`, `work_view` (`tasks`, `criteria`,
`increments`, or `reviews`), and `work_offset`. Follow `work_next_offset` at the same
revision. A single oversized row is marked `detail_omitted`; `work_source`
names the managed Markdown for bounded definition reads. These pages do not
replace full review for history or grant authority from partial work.

**Opt-in status summary (#258, source after v0.20.0).** Pass `{"summary":true}` as the only
status data field. Existing callers, write receipts and the normal Direct status retain their shapes.
The summary carries revision and selection, Feature identity, cycle, progress, mandate identity
and scope counts, effective approval policy, next action, execution checkpoint when applicable,
and separate technical, human and closure readiness. For technical and closure blockers it gives
the first blocker, the total count and a flag for omitted text or rows. Read the regular Feature
review for all blockers and the complete mandate before acting on scope. Recovery and conflict
diagnostics take precedence over the summary. An uninitialized project still needs `list`.

The summary includes no inline work rows. Each `feature.work_omitted` entry gives the exact
number omitted as `total` and a `next_offset` of zero, or null for an empty collection.
Request `review` with `detail: true`, the exact Feature ID, a work view and the summary revision
even on the first page. The views are `tasks`, `criteria`, `increments`, `reviews` (pending reports)
and `working_notes` (newest first, including superseded notes). For example, in PowerShell 7
from a registered Direct project in its Codex thread:

```powershell
$state = (evospec direct read status --data '{"summary":true}' | ConvertFrom-Json).continuity
if ($LASTEXITCODE -ne 0 -or !$state.feature) { throw 'Inspect status before continuing' }
$offset = $state.feature.work_omitted.tasks.next_offset
while ($null -ne $offset) {
    $query = @{ feature_id = $state.feature.id; work_view = 'tasks'; detail = $true; work_offset = $offset }
    $json = $query | ConvertTo-Json -Compress
    $page = ($json | evospec direct read review --revision $state.revision --data - | ConvertFrom-Json).continuity
    if ($LASTEXITCODE -ne 0 -or $page.work_view -ne 'tasks') { throw 'Discard pages and reread status' }
    $page.work_items
    $offset = $page.work_next_offset
}
```

Use the supplied cursor until null. On a stale revision discard earlier pages and start again.
Detail pages return complete rows in Core order. They target 28 KiB of escaped row JSON,
except that a larger single row travels alone. Notes keep their existing four-row limit and
note basis. A revision pins the ledger, not external files or a permission grant.

**Offline size reference.** Run
`python -m unittest tests.test_codex_direct.CodexDirectTests.test_summary_large_utf8_and_lossless_pages`.
On the same 72-task, 72-criterion, 72-increment fixture, Direct's unpaged projection was
138,058 bytes with the inline budget raised only for the control. Normal bounded status was
34,343 bytes and summary was 1,854 bytes (94.6% smaller than normal). All use the same
UTF-8 JSON envelope, without the trailing newline. The test requires at least 80% reduction
against both controls. This measures initial response size only. Subsequent detail requests
have their own cost. No model usage, latency or token savings were measured.

Compact work projections omit scoped decision records. Start active-decision
recovery with `status` and `data: { "decision_view": "current" }`; follow
`decision_next_offset` at the same revision and in the same session. Consume
every entry on each page. Page sizes vary with the serialized records.
Compact `feature.next_question_id` is an advisory label for the next new
question, starting at Q01. Core uses the highest numbered pending note or
scoped question in this Feature, including superseded entries. Unnumbered
history and project decisions do not consume labels. The hint reserves
nothing and never replaces an authoritative decision ID.

The host supplies the executing session and enforces its ordinary tool
permission boundary. See the [current architecture](architecture.md#current-architecture-composed-continuity)
for decision pagination and provenance; [OpenCode guidance](opencode.md#implement-and-recover-within-the-current-mandate)
distinguishes evidence refresh from a new implementation attempt.

`status`, `list`, `review`, `tasks` with no requested change, `use` with no
target, and Constitution consultation/history/preview and non-recording
adoption phases are reads. They do not initialize state or write through
recovery. Explicit
`specify`, the first approved Constitution record, or approved adoption can
initialize fresh Composed state. Missing, corrupt, mixed, diverged, cross-root or
ambiguous authority fails closed. Valid human Markdown appears in reads and is
admitted by the next authorized mutation of that scope. It does not create
attempts, verify criteria, or imply acceptance. A legacy `.evospec/state.json` marker is not
read or converted. Preserve that tree; if historical inspection is needed,
make a copy manually and use a compatible older version only against the copy.
There is no State converter. Explicit, revision-bound `upgrade_markdown`
converts clean older Composed JSON-in-Markdown or refreshes the presentation
of clean v0.11.0 Composed Markdown. It admits no new work or decisions, rejects
conflicting edits, and is a no-op when the presentation is current.

`list` returns the codes, titles and states of current Features, including
whether each is selected for this session. `use` without a target reports
selection only in the compact adapter view. For a selection change, the adapter
resolves an exact `feature_selector` with `list` before permission, binds the
resolved Feature ID and revision, and rechecks the same selector before writing.
Codes are unique managed directory prefixes; ambiguous matches fail closed.
Selection never admits Feature edits, changes the active Task checkpoint, or
creates an execution slot. A bounded `change` on a completed Feature retains
its identity and starts a new cycle only when normative work changes. Exact
current evidence can carry forward while prior acceptance/closure is preserved.

The `plan` field in both `specify` and `plan` accepts **16,384 UTF-8 bytes** including line breaks.
That fits 16,384 ASCII letters or 8,192 copies of `é`. Omit the field for no initial plan or to keep
the current text on update. The empty string still denotes an empty plan. Whitespace alone is invalid.
On overflow, read the actual and maximum byte counts in `INVALID_REQUEST`, shorten the proposed text
and retry at the current revision. EvoSpec never trims an oversized request to fit. Use standard input
for large Direct payloads to avoid command-line limits.

The plan limit applies before Markdown rendering. Direct data and MCP lines have separate 1 MiB
limits. OpenCode passes a string to Core. Persisted documents are capped at 512 KiB each and the
recovery journal at 4 MiB. Those limits include other content and do not extend the plan allowance.

`plan` accepts optional `plan`, `criterion_bindings`, `increments`, and `tasks`
for an exact Feature. Pass the existing `id` to refine a pending definition;
omit it to append. Task rows use current `criteria_ids` (the numeric `criteria`
field belongs to Specify) and an optional existing `increment_id` or zero-based
`increment_index` into the resulting Increment list. Each `depends_on` entry
is an existing Task ID or a zero-based index into earlier Task rows in this
request, including edits. Core resolves indexes to IDs before checking
uniqueness. A repeated ID, self-reference or forward index rejects the whole
request. Omitted fields and work rows are preserved. Core validates
references and dependency cycles. See the [packaged command guidance](../evospec/resources/opencode/skills/evospec/SKILL.md#native-command-guidance).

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
| `apply` | `sources`, `snapshot_id`, `limitations`; also supply `data.constitution_markdown` and `data.rationale`. Optional `data.stack_markdown` plus the consulted `data.stack_basis` publishes explicitly agreed technology choices separately. The adapter calls the read-only `preview` internally. | `0`, fresh continuity only |
| `history` | Optional `view: "summary"`, `"sources"`, `"mappings"`, `"gaps"` or `"source"`, and `offset`; `"source"` additionally requires `source_id`. | Exact current revision |
| `impact` | `paths`: exact repository-relative relevance paths. | Exact current revision |

Use authorized repository-relative file paths, for example
`"sources": ["README.md", "docs/architecture.md"]`. For new adoptions,
Core accepts local files only. Read older Git and public-copy references
through `history` without resubmitting them.
Read files normally before selecting them. Core returns `SRC-…` source IDs,
hashes and byte counts. New `source` and history source pages return UTF-8 text
and `next_offset` at a UTF-8 byte boundary; legacy history retains base64 pages.
Metadata pages return at most one item, with a page-index `next_offset`.
Safe Unicode path spellings are retained exactly. Case and Unicode
normalization are used only for conservative alias checks, not to rewrite
the supplied source path.

`limitations` is a nonempty list of bounded statements describing source scope,
unobserved material and material uncertainty. The approver sees references,
hashes and limitations, not original contents. Original bytes are archived and
rechecked for drift during publication and recovery. Existing version 1
archives retain their mappings, assessments and impact holds without migration.
See the [adoption guide](opencode.md#adopt-an-existing-project).

For governed operations already requiring `constitution_review`, optional
`data.adoption_paths` supplies additional exact effect paths for impact
checking. Core also checks exact `artifact-present` targets supplied under
`criteria`. No match is not proof there is no semantic relationship; the
caller must disclose relevant paths and consult impact. A current, separately
approved project decision uses the exact `decision_question` from impact
and nonempty `adoption_paths` belonging to that gap. Replacing a future rule
requires its exact active `supersedes` ID, never a different question or
gap. The permissioned preflight binds the disclosed paths and transition
without granting execution or changing historical status. Adopt and historical
gap writes cannot be applied by ordinary protocol callers. After a lost reply,
consult status or history; provider-neutral archive reads work without a host.

### Project Constitution

Use the same `action: "continuity"` envelope. For example, consult with:

```json
{"action":"continuity","operation":"constitution","expected_revision":null,"session_id":"<host session>","data":{"decision_phase":"consult"}}
```

An uninitialized root returns revision `0` and `constitution: null` without
initializing anything; legacy fresh `status` still returns
`CONTINUITY_NOT_INITIALIZED`. An initialized root with no approved Constitution
also returns `null`, at its current revision. A current head includes its ID,
complete `constitution_markdown`, rationale when present, provenance, revision
and direct supersession link. An unrecorded human edit is marked `pending`.
Consult also returns `constitution_version`, independent of the global revision.
For `decision_phase: "history"` the first page may omit `decision_offset`.
Use the returned `constitution_next_offset` and the same revision for
subsequent pages; each page includes `constitution_total`. History is not
part of ordinary current status or the generic decision pages. Historical
versions retain the admitted `constitution_markdown` or legacy `terms`.

Core accepts complete Markdown for a standalone Constitution update. In OpenCode,
the user supplies natural-language intent, never this payload:

```json
{
  "action": "continuity",
  "operation": "constitution",
  "expected_revision": 0,
  "session_id": "<host session>",
  "data": {
    "decision_phase": "apply",
    "constitution_markdown": "# Project charter\n\nKeep records easy to inspect.\n"
  }
}
```

Markdown is nonblank UTF-8, without NUL or a required layout. It is written
verbatim. Amendments pass the exact consulted revision and `supersedes` head.
Send the entire document, preserving unrelated text. Core retains existing
rationale. Embedded legacy technology choices require explicit Stack separation
before replacing the document. Constitution creation never creates Stack or a Feature.
The adapter calls read-only `preview`, verifies `constitution_sha256` against
the draft, passes the exact Markdown to host permission, and rechecks the
proposal, requester and location. It then sends `apply` through the trusted
local boundary with `decision_observation` (`binding`, actual tool `message_id`).
The admission's `OPENCODE_TOOL_PERMISSION` source does not attest to a human
signature or to an ASK dialog. Ordinary protocol callers cannot apply it; the
old `propose`/`record` route is retired. Clarify and Adopt use the same
permissioned boundary. For ordinary provider-neutral Clarify, send `question`,
`decision`, and the applicable `decision_scope` and `feature_id`. Core records
`CALLER_SUPPLIED` without a host message or binding.

The receipt returns `constitution_id`, `constitution_version`, and
`constitution_changed` without echoing the document; an effective commit also
returns `recorded_decision_id` and advances the revision. A byte-identical
no-op returns the current version without requesting a write. Each document
and the encoded decision history must fit the 512 KiB document limit; JSON
escaping counts toward the latter. The serialized state and recovery journal
each have a 4 MiB limit. Invalid drafts return `INVALID_REQUEST`; size limits
return `LIMIT_EXCEEDED`. Denial and failure do not advance a version; an
unconfirmed outcome requires consultation before another effect. The subprocess
flag is not authentication against code running as the same OS user.

For an open Feature, a reported Task in review scope lists
`missing_review_criterion_ids` only when subjective links lack a current
report. Compare full or paged Tasks with pending reports at the same revision.
Missing registration does not establish that a check was never performed.
Report numbers and verdicts remain specific to their own evidence references.

An unpaged `review` returns `review_reconciliation` at the same revision as
the Feature. `missing_reports` and `stale_reports` identify Task/criterion
pairs. `shared_attempts` points to related work to inspect. These references
do not certify that evidence applies. `undecided_items` separates new decisions
from `prior_verdict_items` with incomplete attribution. The subset
`confirmation_items` identifies earlier approvals needing human confirmation.
On paged reads, join
Task, criterion and review pages by ID at one revision. Inspect gaps before
requesting verdicts. The read never registers evidence.

The OpenCode adapter requests a compact unpaged review by default. Use
`review_feature.pending_review_decisions` for the reports and Task `report`
for the latest observation. Set `review_detail: "full"` for complete history
when it fits the response limit. Direct Core reads remain full by default.

For batch registration, call adapter `verify` with a current revision,
`feature_id`, optional current `mandate_id` and `review_reports`. Each of
1–20 entries contains `task_id`, `criterion_id` and `report` (up to 4096 UTF-8
bytes). Only missing, stale or undecided review links are eligible. The
adapter checks all targets before requesting permission for the exact set.
It uses the existing Core verification operation with a distinct revision
per report. The batch is not atomic. On interruption re-read current state,
including the unconfirmed write, before retrying remaining links.

For a decision set, the adapter accepts `review_groups` of report item numbers,
recommendation, a short evidence summary in `rationale` and optional
`uncertainty`. Set `review_language` to `es` or `en` (default). The summary
identifies each Task, criterion and report. Set `full: true` on a group to
include its original text. Decision sets retain `review_presentations`.
Visible letters are assigned to present recommendations in accept, reject,
pending order. Each covers all displayed items under that heading. A report
number still selects just one item. Reconstruct scope from the visible text.
Send `review_presentation` verbatim and end the turn. A subsequent explicit
reply can decide any subset via `review_decision` with `data.decisions`
containing `criterion_id`, `evidence_ref` and `decision` (`ACCEPTED` or
`REJECTED`). Omit pending reports. An empty set writes nothing. Clarify
ambiguous scope in chat. Supply neither revision nor provenance for a verdict.

The adapter binds the structured set to the exact completed presentation and
subsequent user reply in the executing session and repository. It rejects
synthetic or delegated substitutes, malformed verdicts, and reports outside
the current presented set. It rechecks the reply, invocation, and report basis
after separate write permission. The adapter does not parse reply meaning:
the trusted model can misinterpret a genuine, correctly bound reply.

The trusted Core call carries the presented document basis, exact Feature and
mandate, host `verdict_message_id`, and distinct criterion/evidence decisions.
One revision publishes the complete set and Task Markdown or none. Core
rejects reuse of a reply, keeps original report cycle and scope, and preserves
previous valid acceptances and historical provenance. Assistant text or tool
permission approval is not a verdict. Host attribution in this trusted-local
framework is not cryptographic authentication of the person who submitted a
prompt; it cannot distinguish an otherwise identical API-submitted user message.
A replacement report does not clear a rejection of the same implementation,
even after compatible scope widening. Only an acceptance of the current
report or a superseding successful correction clears it for dependent work.

**OpenCode commands.** Ordinary slash invocations submit one normal session
prompt. Invocation metadata guides the presentation and does not authorize a
tool call or a Core write. The agent uses the same protocol as for ordinary chat.

**OpenCode completion.** The native `/evospec.complete` handler alone sends
`complete`. The model-facing tool cannot call it, and the older split
`accept` and `close` routes are no longer admitted on the wire. For commands supporting an explicit target, it takes precedence.
Otherwise Core resolves a session selection (`session`) or the latest open
Feature in reverse ID allocation order (`automatic`). The allocation ledger
is append-only. Directory names, shared default metadata, review history and
edit times do not establish creation order. With no selection or open Feature,
`selection_scope` is `none` and native Complete reports `NO_OPEN_FEATURE`.
Core resolves the target again on write. The handler binds the
Feature, cycle, worktree, revision and exact Markdown digest, then checks both existing host permissions
before a single Core write (only the close permission for current acceptance).
Denial advances neither receipt. Fresh acceptance and closure share one
revision; older acceptance is consumed without replacing it. OpenCode does not give the
command a user message ID or tool call source; the handler invents neither.
A native dispatch is not authentication of the human behind a client.

Review and native Complete cover the entire Feature. Implementation bounds
continue to constrain execution and evidence registration. Current reports
from prior scopes retain their original provenance. Review exposes all open
decisions. The optional `close_readiness.reconfirm` gives the count and first
ten task/criterion pairs missing attributable human approval. Both commands
treat those gaps as blockers. A tool receipt alone cannot grant approval.
Native Complete still checks the full evidence chain and both applicable
permissions. It never replaces an implementation mandate.

Consult current terms for affected work. An optional `data.constitution_review`
with the current Constitution version ID and `COMPATIBLE` or `CONFLICT` binds
the agent's assessment to that version. Core rejects stale assessments and
declared conflicts; it neither judges prose nor grants permission. Manual
amendments are versioned on authorized mutation without editor attribution.
This review is not an intake operation. See [Adoption](#adoption-operation)
for source and recovery constraints.

### Technology Stack operation

Use `operation: "stack"` with omitted `data` or `decision_phase: "consult"`.
The read returns the revision, `stack_path`, current `stack_markdown` or null,
`legacy_stack` or null, the full `constitution_markdown` or null, legacy product
`constitution_terms` when applicable, and
`stack_status` (`ABSENT`, `INDEPENDENT`, `LEGACY` or `CONFLICT` for coexistence).
It also returns an opaque `stack_basis` for the exact Stack and Constitution
bytes (including absence) in this session and revision. Reads never create,
link, migrate or version anything.

For a requested write, send `decision_phase: "apply"`, the exact consulted
revision and `stack_basis`, and agreed `stack_markdown`. Explicit separation uses `separate_stack: true`:
omit `stack_markdown` to move the current legacy choices into an absent
independent file, or supply explicitly reconciled Markdown if both exist.
The adapter uses the existing read-only `preview`, targeted host permission
and observed-request boundary. A stale consultation blocks the preview;
the binding and publication checks prevent a drifted approval from
overwriting intervening bytes. Previews and receipts carry the proposed
`stack_sha256` rather than echoing both documents. The adapter verifies that
digest against the exact proposed Markdown and includes the Markdown in the
permission request. An applied write reports `stack_changed: true`; consult
to reread the current Markdown.
No Stack version or decision admission is recorded. Historical Constitution
and adoption records retain their original representation. Core does not parse
Stack choices or judge compatibility; the agent reports concrete conflicts and
holds affected work pending an explicit decision.

See [methodology](methodology.md) for current workflow rules.
[State-era Semantic Locks](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/semantic-locks.md)
are not part of the Composed protocol.
