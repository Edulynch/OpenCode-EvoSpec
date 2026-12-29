# Agent Protocol

The explicit integrations use the [Python CLI](standalone-cli.md). The independent JSON
entry points `evospec-agent` and `evospec-agent-protocol` share its WorkflowService and Core.
They have no host confirmation flags. The registered CLI handles
[agent-relayed chat decisions](standalone-cli.md#chat-review). Direct local confirmation
uses [terminal review](standalone-cli.md#terminal-review). An agent cannot supply a relay
through this JSON protocol. The wire accepts only the read-only delegation operation
with phase inspect. Use a registered CLI for [chat or signed requests](standalone-cli.md#delegation).
See [migration](migration.md) for historical readers.

## Composed continuity wire contract

Pass `--root PATH` or run in the target directory. Supply one UTF-8 request on standard input.
Read one JSON response with `continuity` or `error`. Use the revision returned by Core.
An explicit session ID correlates work and cannot establish human approval.

```json
{
  "action": "continuity",
  "operation": "status",
  "expected_revision": null,
  "session_id": "<host-supplied session>",
  "data": {}
}
```

The [request schema](../evospec/agent_protocol_schema.py) defines operation names and fields.
The [CLI operation map](standalone-cli.md#operation-map) distinguishes reads, ordinary writes
and protected requests. The protocol rejects acceptance, closure and completion. It cannot
supply tool observations or confirm a proposal. No workflow command starts a model session.

Use `resume` to recover a pending publication or reconcile a checkpoint.
The adapter's read-only `verify_preflight` resolves the exact Feature, Task,
criterion, and mandate before host permission or execution. It can return
`reusable_evidence` (receipt reference, source and recorded revision) for a
current passing host-observed shell or Core-observed artifact receipt. The
artifact digest must still match. No hint is returned for a failed or missing
check, a different Task, drifted scope, or caller-forwarded outcomes. The hint
never grants permission. Use the bounded CLI runner for
[Python evidence](standalone-cli.md#ordinary-writes). Historical shell receipts remain readable.


Compact work projections omit scoped decision records. Start active-decision
recovery with `status` and `data: { "decision_view": "current" }`; follow
`decision_next_offset` at the same revision and in the same session. Consume
every entry on each page. Page sizes vary with the serialized records.
Compact `feature.next_question_id` is an advisory label for the next new
question, starting at Q01. Core uses the highest numbered pending note or
scoped question in this Feature, including superseded entries. Unnumbered
history and project decisions do not consume labels. The hint reserves
nothing and never replaces an authoritative decision ID.

`status`, `list`, `review`, `tasks` with no requested change, `use` with no
target, and Constitution consultation/history/preview and non-recording
adoption phases are reads. They do not initialize state or write through
recovery. Use `specify` to initialize fresh Composed state. Missing, corrupt, mixed, diverged, cross-root or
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
for large payloads. Inspect [compact status and pages](standalone-cli.md#fetch-just-the-details-you-need)
at a single revision before resuming work.

### Adoption operation

Use the same `action: "continuity"` envelope with `operation: "adopt"`.
Set `data.decision_phase` and pass the fields below as `data.adoption`.

| Phase | `data.adoption` | Revision |
| --- | --- | --- |
| `discover` | Optional `sources` list; omit to probe only fixed structure and local Git HEAD. | `null` or exact current revision |
| `preview` | Proposed sources, snapshot, limitations and governance data | Fresh revision |
| `source` | `sources`, `snapshot_id`, `source_id`, `offset` (bytes) | Exact inventory revision |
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
normalization are used only for conservative alias checks, not to rewrite the supplied path.

Historical adoption receipts preserve the original sources, mappings, limitations and impact
holds. Registered clients use [chat decisions](standalone-cli.md#chat-decisions) to apply adoption. The public protocol cannot supply an observation or a chat receipt.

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

Registered clients can commit the exact preview in the same session through the chat decision boundary.

### Technology Stack operation

Use `operation: "stack"` with omitted `data` or `decision_phase: "consult"`.
The read returns the revision, `stack_path`, current `stack_markdown` or null,
`legacy_stack` or null, the full `constitution_markdown` or null, legacy product
`constitution_terms` when applicable, and
`stack_status` (`ABSENT`, `INDEPENDENT`, `LEGACY` or `CONFLICT` for coexistence).
It also returns an opaque `stack_basis` for the exact Stack and Constitution
bytes (including absence) in this session and revision. Reads never create,
link, migrate or version anything.

Use the consulted basis for a preview. Existing Stack records remain readable.
See [methodology](methodology.md) for the workflow and the
[archived adapter specification][archive] for historical provenance and payloads.

[archive]: https://github.com/Edulynch/OpenCode-EvoSpec/blob/f910b34/docs/agent-protocol.md
