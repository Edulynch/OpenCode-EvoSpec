# Agent Protocol

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow.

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
`implement`, `use`, `change`, `status`, `list`, `review`, `converge`, `verify`, `review_decision`, `accept`,
`pause`, `resume`, `close`, `reopen`, `reconcile`, and `upgrade_markdown`.
The provider-neutral protocol also supports the revision-bound, read-only
`input_snapshot` and `verify_preflight` operations used internally by the adapter.
The latter resolves the exact Feature, Task, criterion, and mandate using the
same scope checks as receipt admission, before host permission or execution.
Neither is a user-facing OpenCode tool or slash command. Successful responses
carry `continuity`; their shape depends on the operation (full projection,
scoped decision proposal/receipt/page, or input snapshot). Errors carry a
structured `error`. Use exact IDs and the revision read from Core for every
mutation; stale revisions are rejected, not rebound or automatically retried.
The OpenCode bridge selects compact work replies at launch with
`--opencode-compact`; this is not a request-envelope field. `continuity.feature`
contains the relevant Feature and its current mandate without historical
copies. An optional `next_verification` supplies `task_id` and `criterion_id`
for the existing `verify` operation at the returned revision, under that
Feature and mandate. Native completion uses the private `--opencode-completion`
projection for status and acceptance/closure responses: only the selected
Feature's summary, readiness, receipt identity and basis digest cross the bridge.
Explicit `review` or decision detail retains its full contract.
Compact status and write replies can omit oversized work groups. The
`feature.work_omitted` entries report each group's `total` and `next_offset`;
progress and the next action still describe the full Feature. Use read-only
`review` with the exact `feature_id`, `work_view` (`tasks`, `criteria`, or
`increments`), and `work_offset`. Follow `work_next_offset` at the same
revision. A single oversized row is marked `detail_omitted`; `work_source`
names the managed Markdown for bounded definition reads. These pages do not
replace full review for history or grant authority from partial work.

Compact work projections omit scoped decision records. Start active-decision
recovery with `status` and `data: { "decision_view": "current" }`; follow
`decision_next_offset` at the same revision and in the same session.

The host supplies the executing session and enforces its ordinary tool
permission boundary. See the [current architecture](architecture.md#current-architecture-composed-continuity)
for decision pagination and provenance; [OpenCode guidance](opencode.md#implement-and-recover-within-the-current-mandate)
distinguishes evidence refresh from a new implementation attempt.

`status`, `tasks` with no requested change, `use` with no target, and
Constitution consultation/history/preview and non-recording adoption phases
are reads. They do not initialize state or write through recovery. Explicit
`specify`, the first approved Constitution record, or approved adoption can
initialize fresh Composed state. Missing, corrupt, mixed, diverged, cross-root or
ambiguous authority fails closed. A legacy `.evospec/state.json` marker is not
read or converted. Preserve that tree; if historical inspection is needed,
make a copy manually and use a compatible older version only against the copy.
There is no migrator. Explicit `upgrade_markdown` applies only to clean older
Composed JSON-in-Markdown documents and is not a State converter.

`list` returns the codes, titles and states of current Features, including
whether each is selected for this session. `use` without a target reports
selection only in the compact adapter view. For a selection change, the adapter
resolves an exact `feature_selector` with `list` before permission, binds the
resolved Feature ID and revision, and rechecks the same selector before writing.
Codes are unique managed directory prefixes; ambiguous matches fail closed.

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
| `record` | Exact draft and terms, with adapter-observed decision attribution. | Original basis `0` |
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
(empty only for `DOCUMENTED`). `limitations` is a nonempty list of bounded
study-scope statements. Historical assessment states are:

| Status | Meaning | Later historical assessment may be |
| --- | --- | --- |
| `DOCUMENTED` | Sufficient selected evidence. | `CONFLICTING` |
| `PARTIAL` | Selected evidence answers part of the question. | `DOCUMENTED`, `CONFLICTING`, `INDETERMINABLE` |
| `UNDOCUMENTED` | No answer in assessed sources. | `PARTIAL`, `DOCUMENTED`, `CONFLICTING`, `INDETERMINABLE` |
| `CONFLICTING` | At least two attributable sources give incompatible answers. | `PARTIAL`, `DOCUMENTED`, `INDETERMINABLE` |
| `INDETERMINABLE` | Proportionate inquiry left the answer unknown. | `PARTIAL`, `DOCUMENTED`, `CONFLICTING` |

These are assessment transitions, not edits to an admitted chain or proof no
decision existed. See the [adoption guide](opencode.md#adopt-an-existing-project).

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
ID, typed terms, historical rationale when present, provenance, revision, and direct supersession link.
Consult also returns `constitution_version`, independent of the global revision.
For `decision_phase: "history"` the first page may omit `decision_offset`.
Use the returned `constitution_next_offset` and the same revision for
subsequent pages; each page includes `constitution_total`. History is not
part of ordinary current status or the generic decision pages.

OpenCode's model-facing tool accepts only typed principles for a standalone
update. The user supplies natural-language intent, never this payload:

```json
{
  "action": "continuity",
  "operation": "constitution",
  "expected_revision": 0,
  "session_id": "<host session>",
  "data": {
    "decision_phase": "apply",
    "terms": {"principles": ["Keep records easy to inspect."]}
  }
}
```

Principles allow one to five distinct lines (240 UTF-8 bytes each). Use the
exact consulted revision and `supersedes` head for amendments. Core preserves
existing non-principle terms and rationale. The adapter first calls read-only
`preview`, asserts the applicable write permission, and rechecks the exact
proposal, requester and location. It then sends `apply` through the trusted
local boundary with `decision_observation` (`binding`, actual tool `message_id`).
The admission's `OPENCODE_TOOL_PERMISSION` source does not attest to a human
signature or to an ASK dialog. Ordinary protocol callers cannot apply it; the
old standalone `propose`/`record` route is retired. Historical reads and the
initial adoption contract are unchanged.

The receipt returns the current Constitution, its version, and
`constitution_changed`; an effective commit also returns `recorded_decision_id`
and advances the global revision. No-op preview returns the current version
without requesting a write. Denial and failure do not advance a version; an
unconfirmed outcome requires consultation before another effect. The subprocess
flag is not authentication against code running as the same OS user.

The OpenCode adapter uses the observed route for `review_decision` after
binding a user message to the exact current report and checking again around
host permission. Core retains the optional message identity and guards replay.
Existing receipts with or without that field remain readable.

**OpenCode completion.** The native `/evospec.complete` handler alone sends `accept` and `close` on
behalf of OpenCode; the model-facing tool exposes neither. The argument-free
handler pins the session-selected Feature ID, cycle, worktree and session
before requesting permission and
revalidates current authority for each write. It calls the ordinary Core
protocol with the exact target and revision. OpenCode does not give the
command a user message ID or tool call source; the handler invents neither.
A native dispatch is not authentication of the human behind a client.

Before `specify`, `clarify`, `plan`, `change`, `reconcile`, Task addition, and
implementation `start`/`begin`, pass
`data.constitution_review: {"id":"<current Constitution Decision ID>","status":"COMPATIBLE"}`
when a Constitution exists. Core rejects missing or stale review, declared
`CONFLICT`, or divergent authority before the effect. This is a binding to
current governance and the agent's assessment, not an automated judgment of
prose or additional permission. Report semantic gaps and use existing hold or
revalidation routes. Amendments do not rewrite open work or prior receipts;
the normal global-revision and exact mandate/evidence guards still apply.
This review is not an intake operation. Project adoption has its own
[approval and recovery contract](#adoption-operation).

See [methodology](methodology.md) for current workflow rules.
[State-era Semantic Locks](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/semantic-locks.md)
are not part of the Composed protocol.
