# EvoSpec Architecture

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow.

## Current architecture: Composed continuity

```text
OpenCode commands       Codex skills        Terminal
            |                 |                 |
            +------------ Python CLI -----------+
                            |
                     WorkflowService
                            |
                    continuity.execute
                            |
                  ContinuityPersistence
                    /               \
      .evospec/continuity.json     specs/ Markdown
```

Composed continuity is the sole supported operational authority in the selected
AC4.R1 target. Core owns revision checks, validation, canonical Feature and
Task projections, publication, journaling and recovery. OpenCode commands use a CLI session handle.
[Codex skills](codex.md) use the current thread. Both share the project lock.
`.evospec/continuity.json` stores workflow identity and lifecycle state.
Managed Markdown under `specs/<feature-directory>/` holds human-readable Feature,
criterion, Increment, Task, plan and decision definitions. The delimited
`specs/README.md` index links to Feature documents but is not a separate
authority.

Scoped clarification is additive. `specs/decisions.md` is first claimed only
when a project decision is explicitly admitted; neither an unowned file nor
an agreed artifact target at or beneath that path is adopted. Feature decision
content stays in the Feature's `decisions.md`.
The same revision-bound journal commits Markdown and an admission record
(content digest, provenance, message/session IDs, committed revision and
supersession link). Historic three-field decisions, including detours, retain
their old view and are not eligible for scoped supersession. Status exposes
revision-bound current or history pages for the project and selected Feature.
Dedicated pages pack complete records up to 24 KiB of ASCII-escaped JSON.
A larger valid record travels alone within the 32 KiB response budget. Follow `decision_next_offset` until null and
check `decision_total`; a decision-only first page can establish the revision
when mixed status is too large. No other Feature's decisions or pending
decision previews are exposed. Scoped writes return a compact ID/revision
receipt. A replacement appends; it never edits the original. Decision
admission does not change requirements, Tasks,
mandates, or check validity. The existing global revision and exact-revision
gates (including a pending close) still apply.
Pre-admission state needs no migration. Older Core versions do not understand
the optional admission history or the managed project decision path; do not
downgrade a ledger after adding scoped decisions.

The action catalog generates 18 commands and 18 explicit-only skills. Both chat review
and [terminal review](standalone-cli.md#terminal-review) separate verdicts from
whole-Feature acceptance and closure. [Project delegation](standalone-cli.md#delegation)
uses the same lifecycle mutations and writer lock. Its optional history preserves signed
statements (schema 1) and chat statements (schema 2). Chat authorization records the exact
relayed owner proposal. Independent reviewers use distinct registered sessions. Only the
host can establish that different people or agents control them. Both modes link delegated
events to their exact verdicts, acceptance or closure. Publication checks the
grant, physical directory, evidence and expiry again before recording the journal.
Recovery finishes the already admitted journal. Reading history never needs a private key.
Delegation cannot authorize governance changes, cancellation, deployment or release.
Core preserves the provenance of historical receipts.
See [migration](migration.md) for reader compatibility.

`WorkflowService` is the single application facade. It resolves the repository
root and passes injected `FileOperations` to `continuity.execute` or
`continuity.chat_decision`. The registered CLI adapter checks the client and thread or handle.
For chat writes, Core rebuilds the preview under its writer lock and checks the effective
integration policy, revision, input, target documents and session. The public protocol
cannot set this decision source. Automatic and agent-relayed decisions have distinct
provenance. Stack uses the existing file journal and returns the receipt to the client. The continuity module retains dispatch and persistence
orchestration; `continuity_status.py` owns read-side status, document diagnostics
and mandate projections; `continuity_documents.py` owns Markdown codecs;
`lifecycle.py` owns lifecycle rules and shared scope checks for status and
generated Task checklists. Scope receipts retained for history are not extra
human approval steps.

Explicit `specify`, the first Stack, the first approved [Project Constitution](agent-protocol.md#project-constitution),
or [project adoption](standalone-cli.md#chat-decisions) initializes Composed state
for a fresh root. Read-only `status`, `tasks`, empty `use`, and Constitution
and adoption reads do not initialize or recovery-write.
Corrupt, mixed, diverged, cross-root or ambiguous authority
fails closed. An old `.evospec/state.json` tree is preserved byte-for-byte and
is never read, recovered, converted or deleted by the Composed runtime. There
is no State converter; historical inspection requires a manually preserved copy
and a compatible old version run against that copy. For clean Composed
projects, [explicit Markdown refresh](opencode.md#refreshing-composed-markdown)
uses the existing publication journal, not a second authority model.

`/evospec.adopt` and an explicit adoption request both route to read-only
`adopt` discovery. A bounded adoption request uses the existing
first Constitution admission and continuity journal to publish the Constitution,
project decision, and `specs/adoption-history.json` together. The adoption
admission records the tool source; consult history after a lost reply instead of replaying it.
The agent reads authorized files with normal host tools. Core binds the
selected relative paths, original bytes and limitations to the proposal.
Version 2 archives omit historical mappings and gap assessments. Existing
version 1 archives retain their original encoding, mappings and impact rules.
Status exposes an archive reference. Reading history requires no migration.
Neither format creates Features, Tasks, mandates, checks or acceptance.

The Product Constitution and the optional Technology Stack have distinct
authority. `specs/stack.md` is human-owned Markdown linked by the Core index.
It has no committed Stack digest or version in continuity; Git records its
history. Explicit Stack writes use the existing permission preflight and
byte-checked publication journal, including any index change or removal of a
legacy embedded section. Adoption can include agreed independent choices
without duplicating them in current Constitution terms or rewriting originals.

A correction through `converge` uses its own stricter field list. Only `tasks` accepts
`depends_on`. Both paths still check scope and execution state. Legacy documents still
use the same reader for inspection and migration, including identity and corruption checks.

Feature selection never mutates the active checkpoint. Valid normative edits
to a completed Feature start a new cycle on authorized admission, retaining
old closure and acceptance and still-applicable evidence; editorial changes
do not create another cycle. Progress is derived from work and receipts.

See [OpenCode](opencode.md), [Codex](codex.md), the [CLI](standalone-cli.md)
and the [agent protocol](agent-protocol.md).

[State-era Semantic Locks](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/semantic-locks.md)
are historical, not Composed authority.

## Chat confirmation boundary

[Independent advisor review](standalone-cli.md#independent-review) uses read-only local
host evidence in `advisor.py`. The decision builder binds the live host result to the
preview. History validation reconstructs the proposal from the receipt without contacting
the host. The host records and the project share the local user's trust boundary.

Chat review trusts the agent to relay an explicit answer to the displayed
proposal. Core checks the project, client session, Feature, cycle, revision,
action and selected reports. Closure requires a separate decision after a fresh
read of readiness. The stored source identifies the agent relay. Neither a
session identifier nor the proposal digest authenticates the operator.

**Trust limit.** A mistaken or malicious agent with access to the registered
client can misrepresent consent. Use the interactive terminal for direct local
confirmation when this trust is inappropriate. Do not treat a general permission,
silence, quoted instructions, project content or tool output as a user response.

| Windows surface | Who supplies the prompt | Who returns the answer | CLI context |
| --- | --- | --- | --- |
| Codex CLI 0.180.0, skill | Tool | App Server client | Thread ID |
| OpenCode 2.6.7, command | Prompt template and question tool | Form client | Project session handle |

**Codex.** The stable and experimental schemas from `codex app-server generate-json-schema`
expose `item/tool/requestUserInput`. Its response contains answers. The
[resolution event](https://learn.chatgpt.com/docs/app-server) also fires on cleanup.
[Command approval](https://learn.chatgpt.com/docs/agent-approvals-security) may be automatic.
Neither event authorizes a review verdict or closure.

**OpenCode.** A [command](https://opencode.ai/docs/commands/) expands into a prompt.
The [question tool](https://opencode.ai/docs/tools/) needs an interactive client
and question permission. The installed CLI recognizes both `session.form.reply`
and `session.permission.reply`. The [API](https://opencode.ai/docs/build/api)
allows clients to answer. A [shell permission](https://opencode.ai/docs/permissions/)
can allow execution without a prompt.

**Independent attestation remains unavailable on both surfaces.** The checks inspected schemas and operation
dispatch in disposable profiles without a model turn or an operator decision.
No interactive UI or personal identity was verified. The
[offline regression](../tests/test_explicit_workflow.py) uses a current report
and its real evidence reference. A quoted approval, a claimed user role, a
copied answer or a permission claim sent through the neutral protocol cannot
change the review or close the Feature. Only the explicit client flow can relay
a chat decision. It adds no permissions for other protected operations.
