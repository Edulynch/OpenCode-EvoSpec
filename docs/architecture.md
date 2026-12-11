# EvoSpec Architecture

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow.

## Current architecture: Composed continuity

```text
OpenCode skill / fourteen Composed commands
  (e.g. /evospec.adopt or an explicit adoption request)
                 |
                 v
       evospec_continuity tool
                 |
                 v
        provider-neutral protocol
                 |
                 v
            WorkflowService
                  |
                  v
         continuity.execute
                  |
                  v
         ContinuityPersistence
           /             \
          v               v
.evospec/continuity.json  managed documents in specs/
```

Composed continuity is the sole supported operational authority in the selected
AC4.R1 target. Core owns revision checks, validation, canonical Feature and
Task projections, publication, journaling and recovery. OpenCode is a request
surface and supplies its executing session; it is not a second writer or state
owner. `.evospec/continuity.json` stores workflow identity and lifecycle state;
managed Markdown under `specs/<feature-directory>/` holds human-readable Feature,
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
revision-bound current or history pages (one record per dedicated page) for
the project and selected Feature. Follow `decision_next_offset` until null and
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

OpenCode reads the executing session's active V2 context. It requires a
separate user-role reply after the latest matching direct proposal tool call
and before the matching record call. Both the compact command and the exact
full line bind the canonical scope, Feature, question, decision, superseded
ID and revision to the repository, session and host-observed issuance.
Reissuing identical terms creates a new command. For compact confirmation the
adapter adds a deterministic `decision_presentation` block to the proposal
output and requires it verbatim in one ordinary assistant text part between
the proposal call and the user reply, with no other visible assistant text
in that interval. That text shows the terms and command together; it is
presentation evidence, never approval. The adapter recomputes the full proposal
output and after ordinary write permission rechecks it, the presentation
identity and text (compact path), the unique user reply, the original tool
requester, root and transcript calls. Exact-copy does not require this block.
Core checks the actual reply under its existing atomic revision and replay
gates. Ordinary scoped decisions and Constitution records do not retain the
reply text or issuance. Missing or ambiguous
history, a visible compact-code collision, or compaction across the exchange
fails closed. Obtain a fresh proposal rather than reconstructing consent. This
uses V2 session context, not a legacy message endpoint or Code Mode wrapper.
`OPENCODE_SESSION_CONTEXT` describes what the
adapter observed, not human authentication: a client can submit a programmatic
user-role prompt.
Provider-neutral callers may explicitly supply a matching exact-copy confirmation and
message identifier for ordinary scoped clarification; Core labels these
`CALLER_SUPPLIED`, never host-observed on the ordinary protocol route. The
Constitution and adoption require the observed route. The adapter's local
subprocess boundary is not a signature or protection against arbitrary code
running as the same OS user. Model-free adapter tests are not evidence of host
execution or a real permission dialog.

`WorkflowService` is the single application facade. It resolves the repository
root and forwards each operation, including injected `FileOperations`, to
`continuity.execute`. The continuity module retains dispatch and persistence
orchestration; `continuity_status.py` owns read-side status, document diagnostics
and mandate projections; `continuity_documents.py` owns Markdown codecs;
`lifecycle.py` owns lifecycle rules and shared mandate-definition digests.

Explicit `specify`, the first approved [Project Constitution](agent-protocol.md#project-constitution),
or approved [project adoption](opencode.md#adopt-an-existing-project) initializes Composed state
for a fresh root. Read-only `status`, `tasks`, empty `use`, and Constitution
and adoption reads/proposals do not initialize or recovery-write.
Corrupt, mixed, diverged, cross-root or ambiguous authority
fails closed. An old `.evospec/state.json` tree is preserved byte-for-byte and
is never read, recovered, converted or deleted by the Composed runtime. There
is no migrator; historical inspection requires a manually preserved copy and
a compatible old version run against that copy. `upgrade_markdown` is a
separate explicit operation only for clean older Composed JSON-in-Markdown
documents.

`/evospec.adopt` and an explicit adoption request both route to read-only
`adopt` discovery. An exact, separately approved proposal uses the existing
first Constitution admission and continuity journal to publish the Constitution,
project decision, and `specs/adoption-history.json` together. The adoption
admission retains the issuance digest for exact retries, not the reply text.
The archive preserves historical evidence; it is not a second ledger and
does not create current Features, Tasks, mandates, checks, or acceptance.
Default status exposes an archive reference; history and relevant gaps are
retrieved on demand.

The installed OpenCode route is `evospec_continuity` with fourteen Composed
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
