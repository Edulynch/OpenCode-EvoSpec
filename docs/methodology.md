# EvoSpec Methodology

EvoSpec defines how project intent, decisions, tasks, acceptance, evidence, and continuity are kept understandable across interruptions. It does **not** orchestrate agents, measure or benchmark models, provide a sandbox, scheduler, network service, or Docker/runtime requirement. A host and its agents execute the work; project permission systems authorize actual effects.

People own the current Markdown. Read it before changing work, preserve its
history and references, and record only the decisions and evidence that matter.
A check records an observation of agreed scope, not continuous certification of
unrelated repository contents. A Markdown checkbox is progress, not verification
or acceptance.

This guide describes the method, not a permission grant or API specification.
See the [current OpenCode workflow](opencode.md) and [Composed MVP contract](ac0-consolidated-mvp.md).

The v0.8.0 happy path is **specify → implement → complete**. Governance and
controlled stages are optional. Inspecting reports is read-only. With
[chat review](standalone-cli.md#chat-review), the agent can also relay explicit approval
of a selection. Converge corrects and rechecks only agreed scope. Completion requires
a separate decision.
The [approved E0 validation and scenario matrix](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/e0-v2-validation.md)
records the original method-only approval, not today's command surface.

Resolve material uncertainty before implementing. Then continue eligible
agreed work and record demonstrable objective checks without routine
confirmation. Successful work can unblock dependent Tasks while some evidence
is pending; it does not establish a PASS. Defer checks that need later work
and leave subjective judgment and final completion with the owner by default.
With [signed project delegation](standalone-cli.md#delegation), an owner can authorize specific
decisions for eligible work. Each delegated decision needs independent review and retains its
own provenance. Explicit human requirements and unresolved product choices stay with the owner.

## Core terms and boundaries

| Term | Meaning in this contract | Boundary |
| --- | --- | --- |
| **Project / Constitution** | Project identifies the durable repository/capability context. A Constitution is a short set of stable identity, goals, invariants, and limits. | Not a PRD or backlog. A missing Constitution does not require an administrative fix dossier for a clear bounded repair. Material cross-cutting rules require an attributable decision. |
| **Feature** | An agreed user outcome/value hypothesis with boundaries and a separately stated completion condition. | A clear, direct user request is explicit agreement for the outcome it states; do not require duplicate confirmation. Unstated material behavior still needs a decision. Accepting a slice or finishing its tasks does not complete the feature. |
| **Increment** | An optional, useful, independently verifiable portion of a Feature outcome (a method-level slice). | A task or isolated endpoint is not an Increment merely because it exists. Future Increments are outcomes, not detailed task plans. |
| **Task** | A bounded implementation step linked to current Feature scope and applicable criteria, directly or within an Increment. | Executors choose technical steps within the agreement. A Task does not enlarge the outcome or grant implementation permission. |
| **Change** | A bounded requested correction, evolution, or unrelated item, evaluated against the active feature and current authority. | A request is not automatically an accepted requirement, a scope expansion, or a focus change. |
| **Decision** | An attributable choice with its question, selected answer, rationale, scope, and any superseded decision it replaces. | Recommendations, defaults, observations, and agent guesses are not accepted decisions. Preserve prior decisions and why they were superseded. |
| **Evidence** | A traceable observation (for example, a test, inspection, playtest, or runtime result) tied to its source and applicable revision/context. | Evidence says what was observed, not what should be true. It does not by itself grant authority, establish usefulness, accept a slice, complete a feature, or publish Product Truth. |

Use only the structure the outcome needs. One observable criterion and one
linked Task can be enough for a Feature. A plan and Increments are optional.
In a Task batch, use `depends_on: []` for independent Tasks and record only
real prerequisites. Capture future work as outcomes or open questions, not
speculative task plans.

### Minimum agreement for the next outcome

When a material feature is clear enough to plan, a compact agreement for the *next* slice records only what is needed to implement and judge it:

- intended outcome and a user-observable example;
- in-scope behavior and explicit exclusions;
- relevant accepted decisions, constraints, and technical choices;
- objective acceptance criteria and the evidence needed to check them;
- material unknowns, risks, approvals, and effects on existing behavior.

This is semantic content, not a requirement for a new file. A clear, bounded, low-risk change can follow a lighter route without a feature or mandatory mini-spec. A material feature requires agreement before it is treated as accepted.

When the user has already expressed a clear intent and context identifies its target, do not ask for redundant confirmation; ask only for a missing material decision that could change the current slice. Treat only what the user actually stated as intent. That intent is not implementation permission and does not authorize commit, push, publication, merge, or destructive effects; those remain subject to separate current authority and host/project permissions.

## Proportional routes and materiality

Choose rigor by ambiguity, user impact, reversibility, data/security risk, and required evidence—not by file count, line count, or the label “small slice.” The method does not promise deterministic semantic classification: uncertain or conflicting evidence stays uncertain and is surfaced rather than silently forced into a route.

| Route | Use when | Minimum behavior |
| --- | --- | --- |
| **Lightweight change** | Intent is clear, bounded, low-risk, already authorized, and has objective checks. | Inspect only relevant context, make the bounded change, run proportional checks, and leave a minimal trace of outcome/evidence. No feature ceremony or new mini-spec merely for formality. |
| **Feature / material evolution** | The user outcome, scope, or accepted behavior needs a new or changed agreement. | Resolve only material decisions, record agreement and exclusions, define the next useful slice, then implement within current authorization. Do not detail all future tasks. |
| **High-risk change** | Permission/security/privacy, data integrity or migration, destructive/irreversible effects, installation/global paths, publication, or material regression is involved. | Apply the relevant explicit authority, risk review, rollback/safety plan, and stronger evidence regardless of size. A slice label cannot bypass these gates. |

### `/change` preflight

Before routing a change, inspect the active feature, relevant agreement/decisions, repository/worktree identity, observed behavior, and available evidence using authorized read-only access. Then classify its relationship and missing information:

| Finding | Route | Do not |
| --- | --- | --- |
| **A — Clear, bounded, authorized** | Proceed with the lightweight route, focused checks, and minimum trace. A small change may remain a correction inside the active slice. | Create a feature/mini-spec solely to satisfy a ritual; treat a recommendation as authorization. |
| **B — Material decision or deliverable needed** | Propose a new feature or a delta to the compatible active feature. State boundaries and choices; wait for the required attributable agreement before treating them as approved. | Auto-approve scope, pick an answer for the user, or turn the whole future architecture into a prerequisite. |
| **C — Essential fact/decision missing** | First inspect available sources read-only. If the missing item cannot be observed and changes the current slice, ask one smallest material question. Defer non-blocking unknowns. | Ask for facts already inspectable, fabricate an inspection, or write around unresolved material uncertainty. |

Relationship to the active Feature is explicit: a **correction** satisfies an
existing agreement; keep it in the current Task when covered, without a new
plan, detour, Increment or Feature. Use `change` for a **material evolution**
of accepted behavior, scope, criteria or constraints. **Unrelated work** stays
separate and does not switch focus by implication. If a proposed change may
materially worsen observable behavior, surface it before making the
incompatible change. An observation is not automatically a requirement.

Examples that defeat size-based routing: a one-line permission change is high risk; a thousand-line mechanical rename may still be low semantic risk if reversible and bounded; a tiny deletion that removes observed offline behavior needs a material decision; passing tests do not resolve whether a game mechanic is fun. These are method examples, not deterministic classification guarantees.

### From a direct correction to staged Increments

In Composed, an Increment is a Slice. A genuinely direct correction needs only
its bounded Task and focused evidence; the Task can belong directly to the
Feature with zero Increments. Do not invent an Increment, detour, or mini-spec
just to record it.

If attributable evidence reveals a material related opportunity, state what was
observed, where, and what would change. Add the smallest useful Increments to
the same Feature only when the proposed outcomes and boundaries have explicit,
attributable human agreement and still fit that Feature's identity. A clear
human request can supply that agreement for the scope it actually states. If
evidence is inadequate, agreement is missing, or the target is ambiguous, stop
the expansion and resolve only the material gap. Keep unrelated work separate.

Preserve Feature identity and correction origin, decisions, untouched
definitions, attempts, receipts, checkpoints and closure history. Carry
earlier evidence forward only while applicable and current. See the
[optional worked example](../evospec/resources/opencode/skills/evospec/IMPLEMENTATION.md#direct-corrections-and-material-changes)
and [AC4.R3 historical evidence](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/ac4-r3-method-evolution.md).

Product agreement is not execution authority. Recording a decision or adopting
documents through Composed does not authenticate agreement, expand an `ALL` or
`PARTIAL` mandate, or grant permission to execute, accept, close or publish.
Use the existing revision, scope, evidence and permission gates.

## Evidence, evolution, and separate acceptance gates

When a decision changes, preserve its earlier answer and reason for supersession. Reopen only tasks and evidence affected by the change, and record why each was invalidated; do not replay an entire historical chain. Code and observed behavior may reveal a regression, but do not silently turn observation into a permanent requirement. Before a material degradation of observable behavior, ask whether to preserve it, change it, or defer the incompatible work.

Keep these outcomes separate:

1. **Technical verification** — attributable checks show what worked under stated conditions. A test `PASS` is not a value judgment.
2. **Outcome assessment** — compare agreed outcomes and constraints with fresh attributable evidence. Report missing coverage or an unresolved subjective choice; ask only for the material decision.
3. **Feature acceptance and closure** — each has its own Core gate. Neither follows from a Task report, passing check or one completed Increment. Early stopping or reprioritization needs explicit agreement and can leave planned outcomes incomplete.
4. **Product Truth publication or release** — each has its own explicit authority, review, and evidence gates. Neither follows automatically from verification, slice acceptance, feature status, or a plan.

Missing, stale, mock-only, conflicting, or unattributable mandatory evidence is not a PASS. A subjective criterion such as usefulness or fun requires appropriate human/value feedback; automated tests cannot decide it.

## Composed Project Constitution

A Project Constitution is optional governance, not a Feature, backlog,
authority grant, or acceptance of work. Explicit approval can establish
project identity and purpose, principles, invariants, boundaries, and success
conditions before the first Feature or in an existing project. Amendments
name the current approval they replace and preserve prior terms, rationale,
and provenance.

Apply current terms during relevant research, specification, clarification,
planning, changes, and implementation. If an effect conflicts with those
terms, describe the conflict and hold the effect pending an explicit
compatible amendment, replan, or revalidation. Preserve open work and
Evidence; do not silently reissue authority or assume every receipt is stale.
Consultation does not grant authority. Distinguish approved governance from a
Proposal, imported claim, Evidence, and Knowledge Gap.

See the [Composed wire contract](agent-protocol.md#project-constitution) for
Core checks and the [controlled technical English profile](../evospec/resources/opencode/skills/evospec/IMPLEMENTATION.md#controlled-technical-english)
for normative writing and the canonical glossary.
