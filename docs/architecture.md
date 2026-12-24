# EvoSpec Architecture

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow.

## Current architecture: Composed continuity

```text
OpenCode skill and commands          Codex project skill
            |                                 |
    evospec_continuity             stdio MCP or Direct CLI
            |                                 |
      agent_protocol                    codex_tools
            |                                 |
            +------- WorkflowService ---------+
                            |
                    continuity.execute
                            |
                  ContinuityPersistence
                    /               \
      .evospec/continuity.json     specs/ Markdown
```

Composed continuity is the sole supported operational authority in the selected
AC4.R1 target. Core owns revision checks, validation, canonical Feature and
Task projections, publication, journaling and recovery. OpenCode supplies the executing session.
The [Codex adapter](codex.md) uses its host thread, the same workflow facade and the same project lock.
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

OpenCode also searches `.agents/skills`. The Codex skill opts out of automatic invocation there.
When both hosts are integrated, the project OpenCode skill takes precedence over the compatibility path.

The Codex project manifest selects one transport. MCP keeps its schema 1 skill and configuration
ownership. [Direct](agent-protocol.md#codex-direct) uses schema 2 to bind the project and runtime
and owns only its skill. Both transports check the installed mode before dispatch. Removing one
mode before installing the other keeps a stale server from acting on a Direct project.
Direct can preview protected actions. A thread ID or shell approval cannot turn a preview into a decision.
The opt-in [private review](agent-protocol.md#private-review) binds one new Feature clarification to a
specific preview. Only its local process can submit the in-memory grant to the same Core writer. Normal
tool dispatch cannot request a desktop switch or supply an approval.

The [Codex MCP contract](agent-protocol.md#codex-mcp) uses a fresh native form reply for protected
decisions. The additional `CODEX_MCP_ELICITATION` admission source records the thread and request ID.
A Codex review or closure keeps the form ID in its existing verdict or observation field.
Old records retain their provenance. Refresh both adapters to the same build before writing from Codex.
Older readers can reject the new source, even after removing the Codex integration.

The OpenCode adapter uses the same structured path for Constitution, Adopt and Clarify
in chat and slash commands. It obtains a revision-bound Core preflight,
requests ordinary host permission, and rechecks the exact terms, scope,
requester, root and any adoption snapshot before writing. It does not
reconstruct a transcript, match approval phrases, or ask for an approval ID.
The agent records only what the user requested or explicitly decided.
`OPENCODE_TOOL_PERMISSION` records the tool message identity, not a human
signature or evidence of a visible permission prompt. Older observed records
are retained as history; ordinary provider-neutral clarification uses
`CALLER_SUPPLIED` without invented host attribution. Core validates revision,
bound scope and publication atomically. The adapter's local
subprocess boundary is not a signature or protection against arbitrary code
running as the same OS user. Model-free adapter tests are not evidence of host
execution or a real permission dialog.

Completion uses the native command boundary, not an observed chat message.
The argument-free command binds the active Feature and its cycle once,
then checks the existing acceptance and closure permissions before one Core
transaction; a current accepted-but-open decision needs only the closure
permission. The existing journal carries both receipts together. A title,
shared default or historical display is not completion authority. It does
not synthesize message provenance. See the
[protocol contract](agent-protocol.md#composed-continuity-wire-contract).

`WorkflowService` is the single application facade. It resolves the repository
root and forwards each operation, including injected `FileOperations`, to
`continuity.execute`. The continuity module retains dispatch and persistence
orchestration; `continuity_status.py` owns read-side status, document diagnostics
and mandate projections; `continuity_documents.py` owns Markdown codecs;
`lifecycle.py` owns lifecycle rules and shared scope checks for status and
generated Task checklists. Scope receipts retained for history are not extra
human approval steps.

Explicit `specify`, the first permission-gated [Project Constitution](agent-protocol.md#project-constitution),
or [project adoption](opencode.md#adopt-an-existing-project) initializes Composed state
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

The installed OpenCode route is `evospec_continuity` with seventeen Composed
commands; it has no legacy dispatcher or State fallback. The standalone CLI
keeps `version`, read-only `status` and `doctor`, and integration
install/refresh/remove. It does not provide Composed lifecycle
mutation parity. The two request-scoped objective variants and their dedicated
browser verifier are not Composed features and are retired by the selected
scope. See [OpenCode integration](opencode.md), the
[agent protocol](agent-protocol.md), and the
[Composed MVP contract](ac0-consolidated-mvp.md).

[State-era Semantic Locks](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/semantic-locks.md)
are historical, not Composed authority.
