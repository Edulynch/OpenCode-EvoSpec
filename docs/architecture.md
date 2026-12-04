# EvoSpec Architecture

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow; no published release is claimed. Historical sections below do not
> authorize retired commands or supersede the current contract.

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
or approved [project adoption](project-adoption.md) initializes Composed state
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
keeps read-only `status` and `doctor`, the read-only `ui` dashboard, and
integration install/refresh/remove. It does not provide Composed lifecycle
mutation parity. The two request-scoped objective variants and their dedicated
browser verifier are not Composed features and are retired by the selected
scope. See [OpenCode integration](opencode.md), the
[agent protocol](agent-protocol.md), and the
[Composed MVP contract](ac0-consolidated-mvp.md).

---

## Historical State-era architecture snapshot

> The material below is retained for historical traceability and is not current
> architecture or operating guidance. It describes the pre-AC4.R1 State
> runtime, including surfaces selected for retirement. Use the Composed
> sections above and the linked current documents instead.

EvoSpec has a simple responsibility split:

```text
agent or caller reasoning
          |
          v
   WorkflowService
          |
          v
 deterministic Core authority
          |
          v
  local persisted state and Living Specs
```

> **E0 V2 boundary:** [`methodology.md`](methodology.md) is an approved method-level contract, not an approved architecture. This page describes the existing runtime boundary below; it does not select or prove an implementation of the E0 method.

The agent or caller interprets intent, chooses what to inspect, supplies evidence, and makes semantic judgments. Core does not infer product meaning. It validates the facts and requests supplied to it, persists them, enforces lifecycle rules, recovers state, and guards publication.

## Agent owned reasoning

Agents own semantic reasoning. They can assess a request, identify material ambiguity, propose research depth, interpret evidence, and supply review, verification, lock, or convergence assessments. Those assessments must be attributable and structured when they cross into the workflow.

Core is agent independent. A different agent, model, conversation, or integration can recover the same persisted context without treating conversation memory as authority. Core does not run an agent, invoke a model, perform research, review code semantically, gather verification evidence, repair work, or decide to publish Product Truth.

## Deterministic Core authority

Core is the durable authority for:

* persisted workflow state and revision history
* valid lifecycle and phase transitions
* recovery of primary and side contexts
* accepted decisions, observations, checkpoints, review results, and verification evidence supplied by callers
* immutable Living Spec publication when guarded convergence explicitly requests it

Each mutation is checked against the current persisted state. An `expected_revision` lets a caller say which state it inspected. If that revision is stale, Core rejects the mutation rather than silently applying it to newer state. A successful mutation advances the stored revision.

## WorkflowService

`WorkflowService` is the application facade. It turns intent into a usable workflow, discovers repository context, routes new work and changes to existing capabilities, classifies changes internally, selects proportional research and verification depth, asks material clarification questions, and prepares structured evidence.

It delegates every durable mutation to Core. It also coordinates the conceptual phases:

```text
RESEARCH -> CLARIFY -> READY -> IMPLEMENT
          -> REVIEW -> VERIFY -> CONVERGE -> DONE
```

WorkflowService may evaluate structured workflow evidence for review. It does not replace human or agent judgment about product meaning. `review` inspection is read only, and convergence remains a separate guarded operation.

## Local persistence and recovery

State is persisted locally with atomic publication operations. Recovery reads the authoritative state rather than reconstructing progress from a conversation. The persisted context includes the active feature, current change, focus, phase, decisions, constraints, progress, review state, verification state, and resume information.

Side work preserves the primary context. When side work ends, Core restores the saved primary context through a validated operation. A failed publication leaves the prior authoritative state in place. Paused work resumes only through the stored valid state and phase. Terminal work is reported, not reopened automatically.

### Composed continuity and Markdown authority

The separate, explicit composed-continuity mode uses ordinary Markdown for
current Feature, criterion, Increment, Task, plan and decision definitions.
Its schema-1 `.evospec/continuity.json` index retains operational lifecycle,
stable IDs, semantic/byte digests, evidence freshness and a bounded recovery
journal—not a second mutable Feature definition. `status` and `tasks` are pure
projections. Human edits are adopted only by a revision-bound Core
`reconcile`; identity retirement and closed-Feature reopening are explicit.
Legacy JSON-in-Markdown is read-only until a clean source is upgraded through
the explicit Core operation. Legacy `state.json` remains a separate authority
and is never migrated automatically. See the [composed continuity contract](ac0-consolidated-mvp.md)
for the document grammar, discrepancy categories, recovery limits and
qualification boundary.

### Provisional Slice format (experimental fixture support)

Schema 22 is a dedicated, experimental persistence format for provisional future-Slice proposals. It leaves the ordinary `SCHEMA = 15` default and schema 15–21 layouts unchanged. Canonical immutable revisions live under `.evospec/records/provisional-slices/`; exact State references and one current head per proposal are the sole authority. Recovery checks canonical IDs and digests, root and existing Feature-agreement binding, provenance shape, and a contiguous linear history. Unreferenced files are inert. The production package retains this model, serialization, validation, recovery, and ordinary-writer rejection, but has no D1 publication operation.

The write orchestration exists only in `_ProvisionalSliceTestHarness` in `tests/test_persistence.py`. It writes isolated test fixtures and reuses the production lock, recovery and validation logic, generic immutable-record publisher, and atomic state replacement primitive. It is not an enabled product operation: the production package exposes no private or public D1 publisher and there is no service, CLI, protocol, agent, host, or UI publication route. The test harness publishes no AgreementRecord, accepted criteria, Task, checkpoint, verification, or acceptance state. `USER_EXPRESSED` retains exact attributable text and a digest; its shape does not authenticate a host message or establish consent, acceptance, or human presence. Agent suggestions remain distinct.

D2 adds only a read-only `provisional_slice_inventory` to the existing agent context and `context_json`. It uses current heads from the already validated `inspection.state`; it does not reload State or expose superseded revisions. The projection returns at most 32 heads, ordered by `(feature_id, proposal_id)`, with total and truncation/completeness metadata. It preserves the stored repository, proposal/head, Feature, title, ordered criteria and provenance-kind identities. Accepted agreement identities stay in the separate canonical inventory rather than being duplicated or associated with each provisional proposal. `PROVISIONAL` and `USER_EXPRESSED` never mean accepted, authenticated or authorized. Initialized schema 15–21 states are known-empty; an uninitialized root is marked separately, while invalid/cross-root schema-22 authority remains a recovery error. This projection enables no D1 publication route.

Executed for this P1/P2 change: `python -m unittest tests.test_persistence tests.test_persistence_atomic` passed all 56 tests, covering canonical encoding, strict provenance and reference validation, CAS/replay/conflict and supersession behavior, recovery, atomic record/state publication and retry, ordinary schema-22 writer rejection, and source-runtime API absence. `tests/installed_runtime_smoke.py` now checks that test modules are absent from wheels and that the installed Python, persistence, service, workflow, CLI, and protocol namespaces expose no D1 publisher; that wheel automation has not been run for this change. The prior Push run [45160802302](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/45160802302) and PR run [45162507781](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/45162507781) succeeded for the audited base SHA `4fba43c670c8adacfe87e065d9ebf276c3cdef8e`; they predate and do not verify this change. Production activation is intentionally absent; exact-baseline mutation, G1–G3, browser behavior, the built-wheel smoke, independent Nox gates, and broader schema 16–21 fixture coverage remain unverified.

For a disposable fixture, use the platform's temporary directory and the ordinary accepted-Feature test fixture before adding only a D1 proposal:

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from tests.test_persistence import _ProvisionalSliceTestHarness, _create_provisional_fixture, _make_provisional_revision
from evospec.persistence import PROVISIONAL_SLICE_SCHEMA, StateStore

with TemporaryDirectory(prefix="evospec-d1-") as path:
    root = Path(path)
    base = _create_provisional_fixture(root)
    revision = _make_provisional_revision(base)
    d1 = _ProvisionalSliceTestHarness(root).publish(base, revision, None)
    state_path = root / ".evospec" / "state.json"
    assert StateStore(root).load_state() == d1
    assert __import__("json").loads(state_path.read_text(encoding="utf-8"))["schema"] == PROVISIONAL_SLICE_SCHEMA
```

The fixture's ordinary acceptance is synthetic test setup, not evidence of real human consent; the test-only publisher only preserves it. A production writer route should reject schema 22 before any mutation; the focused regression asserts an ordinary Core writer fails closed with unchanged bytes. This is not an independently run exact-baseline mutator or a product activation test.

## Provider neutral protocol

`evospec.agent` projects authoritative context into a bounded provider neutral shape. The related JSON protocol carries context, legal actions, structured intent, progress, review, verification, and convergence requests through WorkflowService. It returns the current revision and reports stale revision errors so an agent can reload before trying again.

The additive provisional Slice inventory documents D1 proposal heads only; it is not a writer or accepted-agreement projection. Its 32-item stable order, empty/uninitialized behavior and fail-closed recovery boundary are specified in the [agent protocol guide](agent-protocol.md).

The same read-only context projection can include bounded structural evidence of recognized external SDD layouts. This evidence is recomputed at context time and is never persisted, routed as EvoSpec authority, or used to infer activity, history, unknown state, or a conflict. Agents own those semantic assessments and preserve foreign material rather than changing it automatically.

This boundary keeps EvoSpec independent of any one provider. The protocol guide is [`agent-protocol.md`](agent-protocol.md). Semantic Lock details belong in [`semantic-locks.md`](semantic-locks.md), rather than in this overview.

## CLI and optional OpenCode adapter

The local CLI is a thin adapter over the same WorkflowService. Its supported workflow surface is seven commands: `init`, `new`, `change`, `clarify`, `continue`, `status`, and `review`. The CLI does not create a second state authority. Review inspection is read only; application API callers supply the richer review, verification, and convergence operations.

An optional OpenCode adapter uses the provider neutral protocol and does not make OpenCode a Core dependency. It adds an integration surface, not a new lifecycle authority. Installation and adapter details are documented in [`opencode.md`](opencode.md), with the standalone local usage described in [`standalone-cli.md`](standalone-cli.md).

## Expected revisions and explicit convergence

The protocol is context first. A caller reads the current context, follows the returned legal action, and includes the latest `expected_revision` on each mutation. This prevents an old agent view from overwriting newer persisted work.

The architecture has no automatic convergence. Core accepts a convergence request only when review is acceptable, verification is sufficient, and the caller has supplied the required reconciliation. When Product Truth changes, explicit Product Truth content is required for publication. When it does not change, the accepted outcome can be archived without a new publication.

Code and tests remain evidence at this boundary. Neither can publish Product Truth by itself. Only an explicit, guarded convergence request can publish a new immutable Living Spec revision.
