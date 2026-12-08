# EvoSpec Roadmap

This roadmap is intentionally human-readable. It answers three questions:

1. What is done?
2. What are we working on now?
3. What comes next?

## Roadmap maintenance rule

- Every completed major task or feature must update this file in the same commit/PR or immediately after.
- When the active milestone changes, update the **Current focus** section in both `ROADMAP.md` and `README.md`.
- Keep `master` current after a major task/feature is validated and integrated.
- Register new features, material scope changes, and milestone or priority changes here before implementation. Clear, bounded, low-risk corrections need only a proportional change/evidence trace and do not require a roadmap entry unless they affect a milestone or priority.

## Current focus

### Next — qualify the v0.7.0 portable candidate before experimental OlympusGate use (P0)

The [v0.6.0 native release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.6.0)
is published. The source/package version is `0.7.0`, an unpublished
candidate with remote installers ([#107](https://github.com/Edulynch/OpenCode-EvoSpec/issues/107)).
See the [native distribution guide](docs/standalone-cli.md#native-distribution)
for what's available now. AC7 Constitution and AC8 Project
Adoption are integrated within their accepted scope. The canonical Adoption
began in COMPOSED revision 1. The owner-reported final local review confirms
revision 14, preserved Constitution, historical archive, eight originals, eight
mappings, three open Knowledge Gaps, and seventeen managed resources. Operational
Composed-only cutover and real self-dogfooding are
[`ACCEPTED_SCOPED`](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7454518714).
AC9 documentation integration and administrative closeout remain separate from
authorization to start experimental consumer work or qualify a release.

The integrated source baseline includes the native confirmation correction
[PR #99](https://github.com/Edulynch/OpenCode-EvoSpec/pull/99) (`05d8fa0d8d61486b7235f08fede2b3783a858860`),
Spec Kit retirement [PR #101](https://github.com/Edulynch/OpenCode-EvoSpec/pull/101)
(`5cf2f18fd0383882d3751abec434d498dc5c3d04`), and roadmap reconciliation
[PR #100](https://github.com/Edulynch/OpenCode-EvoSpec/pull/100) (`1a21988ae7feefce2ba474affc6d44271feb8b47`), and local resource reconciliation
[PR #102](https://github.com/Edulynch/OpenCode-EvoSpec/pull/102)
(`c676429b187cfdce328e646233b8a545090d78a9`).
The [postmerge CI run](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/47599525757)
succeeded at the PR #102 merge SHA. This is the base of this documentation
update, not qualification of the final native-host or release candidate.

| Milestone | Current disposition |
| --- | --- |
| AC0–AC4 and AC-DOC | Integrated within accepted source/fixture scopes ([#73–#77](https://github.com/Edulynch/OpenCode-EvoSpec/pull/73), [#79–#83](https://github.com/Edulynch/OpenCode-EvoSpec/pull/79), [#92](https://github.com/Edulynch/OpenCode-EvoSpec/pull/92)); [#64](https://github.com/Edulynch/OpenCode-EvoSpec/issues/64), [#65](https://github.com/Edulynch/OpenCode-EvoSpec/issues/65), [#66](https://github.com/Edulynch/OpenCode-EvoSpec/issues/66), [#67](https://github.com/Edulynch/OpenCode-EvoSpec/issues/67), [#70](https://github.com/Edulynch/OpenCode-EvoSpec/issues/70) and [#71](https://github.com/Edulynch/OpenCode-EvoSpec/issues/71) are closed scoped. Pending native, UX and cost criteria are consolidated, not marked passed. |
| AC7 — Constitution | [#94](https://github.com/Edulynch/OpenCode-EvoSpec/issues/94) complete scoped; [PR #97](https://github.com/Edulynch/OpenCode-EvoSpec/pull/97) merged. |
| AC8 — Project Adoption | [#95](https://github.com/Edulynch/OpenCode-EvoSpec/issues/95) complete scoped; [PR #98](https://github.com/Edulynch/OpenCode-EvoSpec/pull/98) merged. |
| AC9 — Canonical Adoption | Complete as [reported](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7434194238). The owner reports canonical Spec Kit retirement and source sync complete ([#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72)). No repeat Adoption. |
| AC9 — Cutover and Zero Legacy Code | [#96](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96) technical acceptance scoped; publication and administrative closeout remain separate. Spec Kit retirement #101 and resource reconciliation #102 are merged. [Canonical sync](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7450384927), [native discovery/status](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7450660233) and [final local review](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7454518714) are accepted within their operator-evidence scopes. Historical material and supported Composed compatibility remain. |
| AC9 — Real self-dogfooding | [Feature CLOSED](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7454332428) at COMPOSED revision 14: one completed Task/one attempt, three accepted review reports, separate acceptance and closure, [fresh-session recovery](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7451074093) without replay. The accepted command-catalog correction is included in this documentation update; local Core authority and managed records are excluded. |
| AC5 — Native evaluation | [#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68) owns remaining real-use, UX and comparative evidence; scoped longitudinal results retained. No repeat benchmark or claim of measured savings. |
| AC6 — Historical release readiness | The earlier v0.6.0 qualification snapshot in [#69](https://github.com/Edulynch/OpenCode-EvoSpec/issues/69) recorded G5 BLOCKED; G6 NOT_QUALIFIED; G7/G8 DEFERRED_PUBLICATION; RELEASE_GO=NO. It is not a gate for #107. |
| Deferred evaluation | [#78](https://github.com/Edulynch/OpenCode-EvoSpec/issues/78) and [Draft PR #85](https://github.com/Edulynch/OpenCode-EvoSpec/pull/85) HOLD; residual efficiency work parked, termination unconfirmed, no candidate or measured improvement. |

### AC9 acceptance and closeout

- [x] Prepare and validate the isolated 35-deletion Spec Kit candidate: exact commit `e5cc29fecfafda44378cba616957da85025c1a02`, sole parent `05d8fa0d8d61486b7235f08fede2b3783a858860`, tree `2cbdd9441b017b123e9b8fa4138d53b602131e90`. The [historical operator receipt](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7445522850) records backup 35/35, eight focused tests PASS and an independent expected-tree match.
- [x] Merge the Spec Kit retirement (PR #101); canonical retirement and sync are owner-reported complete.
- [x] Merge and apply the AC9 resource reconciliation (PR #102); [canonical receipt](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7450384927) reports seventeen managed resources and prior local state preserved.
- [x] Confirm actual native discovery of fourteen current commands and no retired EvoSpec or Spec Kit commands, plus read-only status at COMPOSED revision 1 ([scoped evidence](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7450660233)).
- [x] Complete a useful bounded development change and recover without replay; Feature acceptance at revision 13 consumed by closure at revision 14 ([operator report](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7454332428)).
- [x] Accept the scoped operational Composed-only cutover and Zero Legacy Code after [final local verification](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7454518714). Preserve history and supported compatibility; do not claim universal dead-code elimination.
- [ ] Integrate this documentation update after exact-head validation and owner authorization, reconcile canonical source safely, and close the AC9 issue. Publication of Core-managed records requires separate content and ownership review.

### Next milestones and evidence boundaries

1. Qualify the unpublished v0.7.0 portable candidate in [#107](https://github.com/Edulynch/OpenCode-EvoSpec/issues/107)
   before experimental OlympusGate use. [PR #93](https://github.com/Edulynch/OpenCode-EvoSpec/pull/93)
   is merged by ancestry; its frozen historical G1–G4 evidence remains scoped
   to the earlier baseline. Validate the exact v0.7.0 candidate independently.
   Publication requires separate approval.
2. Experimental [OlympusGate](https://github.com/Edulynch/OpenCode-OlympusGate/issues/1)
   use requires separate approval of a safe pinned runtime. Actual use, rather
   than speculative infrastructure, should justify further changes.
3. Reuse attributable AC9 and later consumer evidence for #68. The reported
   representative native full-line admission/recovery, canonical Adoption,
   and normal fresh-session continuity do not establish the actual canonical
   confirmation form, interactive ASK, or interrupted-publication/admission
   recovery. The host-specific ASK investigation is deferred to
   [NativeLab #11](https://github.com/Edulynch/opencode-nativelab/issues/11);
   no additional product-side harness trial. Full NativeLab migration is not
   a new release prerequisite.
4. Keep the measured comparison and post-benchmark work on HOLD. Resume
   parked efficiency work only with attributable safe lifecycle evidence and
   separate owner authorization; no speculative cache or compaction.

The single execution queue and standing rules are in
[#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72).
The active work owners are #96 (documentation closeout), #107 (portable candidate) and #68 (evaluation).
The earlier implementation references remain available as closed historical
records. Current qualification and platform boundaries are maintained in
[release readiness](docs/release-readiness.md). This roadmap authorizes no
new destructive operation, native run, merge, tag or release.

<details>
<summary>Previous AC6 focus (historical checkpoint; superseded by the current focus above)</summary>

### AC6 — Documentation and first-release readiness (current focus; not released)

The owner selected `0.6.0` as the first public release target. The candidate
is not yet qualified or published. The Composed-only retirement, modularization,
and method-evolution increments are integrated. The living work and evidence
records are [#69](https://github.com/Edulynch/OpenCode-EvoSpec/issues/69) (AC6), [#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68) (AC5 evaluation),
and [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72) (context).

| Work | Disposition |
| --- | --- |
| AC-DOC, AC1–AC3, intent/evidence and execution efficiency | Source/fixture scope integrated ([#74](https://github.com/Edulynch/OpenCode-EvoSpec/pull/74)–[#77](https://github.com/Edulynch/OpenCode-EvoSpec/pull/77), [#79](https://github.com/Edulynch/OpenCode-EvoSpec/pull/79), [#80](https://github.com/Edulynch/OpenCode-EvoSpec/pull/80)); broader native UX and cost criteria remain open. |
| AC4.R1–R3 | Integrated ([#81](https://github.com/Edulynch/OpenCode-EvoSpec/pull/81), [#82](https://github.com/Edulynch/OpenCode-EvoSpec/pull/82), [#83](https://github.com/Edulynch/OpenCode-EvoSpec/pull/83)); no State fallback or migrator; existing Composed compatibility preserved. |
| AC5.A and longitudinal dogfood | Scoped functional results reported complete; [#84](https://github.com/Edulynch/OpenCode-EvoSpec/pull/84), [#86](https://github.com/Edulynch/OpenCode-EvoSpec/pull/86) integrated. Partial native positive and deterministic negative confirmation coverage; exclusive causal attribution and full native E2E not established. |
| AC5 robustness and recovery | [#89](https://github.com/Edulynch/OpenCode-EvoSpec/pull/89) / [#88](https://github.com/Edulynch/OpenCode-EvoSpec/issues/88) and [#90](https://github.com/Edulynch/OpenCode-EvoSpec/pull/90) / [#87](https://github.com/Edulynch/OpenCode-EvoSpec/issues/87) closed within reproduced defect scope; [#91](https://github.com/Edulynch/OpenCode-EvoSpec/pull/91) recovery guidance merged; broader [#67](https://github.com/Edulynch/OpenCode-EvoSpec/issues/67) remains open. |
| Additional context efficiency | Parked: two completed fixture baselines, third timed-out batch with termination unconfirmed, no candidate or measured improvement. See [#69](https://github.com/Edulynch/OpenCode-EvoSpec/issues/69#issuecomment-7389587170). No blind retry or speculative optimization. |
| Controlled comparison and multiagent evaluation | Measured benchmark NO_GO; [Draft PR #85](https://github.com/Edulynch/OpenCode-EvoSpec/pull/85) HOLD, AC5.C NO_GO, [#78](https://github.com/Edulynch/OpenCode-EvoSpec/issues/78) HOLD. The exploratory pilot is not a controlled comparison. |
| AC6 | Prepare `0.6.0` and qualify the exact final candidate. Remaining limits and publication require owner approval; final tagging and public verification are deferred. |

Current qualification and platform boundaries are maintained in
[release readiness](docs/release-readiness.md). Neither CI success nor this
roadmap authorizes a release (`RELEASE_GO=NO`). The blocked efficiency
execution is independent of documentation work; its unresolved termination
and missing measurements remain recorded, not treated as completed.

The earlier migration decision is superseded by the owner-approved
[AC4.R1 disposition](docs/ac4-r1-legacy-retirement.md). Historical records
below are preserved for traceability, not current work instructions.


</details>

### Earlier T5–T6 closeout status (historical snapshot; superseded as current focus)

The following T5–T6 and milestone notes record the earlier closeout state;
they are retained as history, not the current active target.

The E0 V2 methodology was approved on **2026-11-12**. E1 selected repository/worktree-local state **without cross-computer synchronization**, and the first accepted Feature/Slice/Task with independent-session recovery was integrated in [PR #3](https://github.com/Edulynch/OpenCode-EvoSpec/pull/3). At the time of this snapshot, the source package was **0.5.0** and no GitHub Release or native installer assets had been published here.

**Integrated milestones (merged code/CI; not universal native qualification):**

- **E1:** human-accepted first Slice and recovery, then guarded accepted Task progress ([PR #3](https://github.com/Edulynch/OpenCode-EvoSpec/pull/3), [PR #6](https://github.com/Edulynch/OpenCode-EvoSpec/pull/6)).
- **R3-A/B:** objective criterion receipts and separately accepted Slice outcomes ([PR #14](https://github.com/Edulynch/OpenCode-EvoSpec/pull/14), [PR #16](https://github.com/Edulynch/OpenCode-EvoSpec/pull/16)), followed by Windows executable/permission corrections ([PR #33](https://github.com/Edulynch/OpenCode-EvoSpec/pull/33), [PR #34](https://github.com/Edulynch/OpenCode-EvoSpec/pull/34)).
- **R4-A/B:** read-only indexes of active and multiple accepted Slices ([PR #19](https://github.com/Edulynch/OpenCode-EvoSpec/pull/19), [PR #21](https://github.com/Edulynch/OpenCode-EvoSpec/pull/21)).
- **R5-A/B/C:** explicit next-Slice approval, canonical multi-Slice continuation and distinct second-Slice coverage/evidence/outcome ([PR #23](https://github.com/Edulynch/OpenCode-EvoSpec/pull/23), [PR #25](https://github.com/Edulynch/OpenCode-EvoSpec/pull/25), [PR #27](https://github.com/Edulynch/OpenCode-EvoSpec/pull/27)).
- **R6-A/B:** human-approved Feature completion on schema 18 and explicit reopened Feature cycles on schema 19 ([PR #29](https://github.com/Edulynch/OpenCode-EvoSpec/pull/29), [PR #31](https://github.com/Edulynch/OpenCode-EvoSpec/pull/31)).

**Independent native qualification (separate from CI and publication):** [T1 #35](https://github.com/Edulynch/OpenCode-EvoSpec/issues/35) isolated preflight PASS; [T2 #36](https://github.com/Edulynch/OpenCode-EvoSpec/issues/36) R3-B PASS; [T3 #37](https://github.com/Edulynch/OpenCode-EvoSpec/issues/37) second-Slice and idempotent acceptance PASS with three owner-confirmed `Allow once` prompts during the final replay; [T4 #38](https://github.com/Edulynch/OpenCode-EvoSpec/issues/38) PASS for **normal** recovery between two independent OpenCode sessions, preserving the same Core revision and fingerprint. Earlier blocked/uncertain attempts remain recorded in their issues.

**Historical closeout plan:** [T5 #39](https://github.com/Edulynch/OpenCode-EvoSpec/issues/39) reconciles documentation and follow-up issues; [T6 #40](https://github.com/Edulynch/OpenCode-EvoSpec/issues/40) will independently evaluate installation/upgrade smokes and a release-candidate `GO/NO_GO`. **`RELEASE_GO=NOT_APPROVED`** until the owner explicitly authorizes publication.

**Limits:** R3-B local operational evidence is not an OS sandbox. The OpenCode v2.3.2 TUI generic custom-tool dialog displays a tool name but not the `repository_root` resource/metadata; the specifically approved qualification boundary used a separate root/fingerprint preflight and human-observed `Allow once`. Windows physical power-loss recovery, cross-machine synchronization and generalized native R6 testing are **not** claimed. E0 method-level proposals remain distinct from installed runtime commands. The historical Autonomy Pass below stays paused.

## Historical implementation planning (paused)

### Feature 10 — Autonomy Pass / v0.6.0 [paused; historical planning]

Goal: EvoSpec should finish normal work with dramatically fewer human handoffs.

- [x] **10.1 Core Outcome Taxonomy**
  - Project deterministic `HUMAN_MATERIAL_DECISION`, `SAFE_AUTOMATIC_OPERATION`, `BOUNDED_DELEGATION`, `EXTERNAL_WAIT`, and `STRUCTURAL_DEFECT` outcomes from Core facts.
  - Preserve the exact compatibility projection: human decisions require `USER`; safe operations, bounded delegation, and waits remain `AUTOMATIC`; structural defects remain `NONE`.
  - Require structured, distinct Core-offered choices before projecting `HUMAN_MATERIAL_DECISION`; terminal contexts carry completion through existing facts with `outcome: null`.

- [x] **10.2 Autonomy Envelope**
  - Persist the work goal, allowed scope, budgets, reversible actions, external waits/retries, irreversible permissions, and stop conditions.
  - Core evaluates proposed operations against conservative, canonical-path authority without executing continuations.
  - Persist distinct monotonic metrics for material decisions, operational handoffs, and automatic/delegated operations.

- [x] **10.2.1 OpenCode V2-only Migration**
  - Replace the V1 adapter with a dependency-free OpenCode V2 local plugin, retaining the provider-neutral protocol and typed tools.
  - Retain the EvoSpec skill and exactly nine native commands; stop editing `opencode.json` and remove the obsolete ChangeBudget integration.
  - Track exact V2 resource ownership in `.evospec/opencode-resources.json` and keep install, refresh, and removal transactional.
  - Preserve unmanifested V1 installations, user resources, and foreign Spec-Kit material; do not migrate or delete V1 resources automatically.
  - Verify clean-project dependency resolution, actual OpenCode V2 plugin loading, package/native behavior, Core/autonomy tests, and basedpyright.

- [x] **10.2.2 Explicit Irreversible Authorization**
  - Persist revision-bound, one-shot Core authorization records with active Feature/Change, exact branch, base/result SHAs, identity policy, reviewed commit mapping, and purpose.
  - Keep ordinary commits, pushes, and CI distinct from prohibited force pushes, history rewrites, destructive resets, tags, and releases; recompute any authorized commit map and execute only the exact one-shot operation.
  - Verify the remote result, preserve unrelated refs, consume authority inside Core, and block concurrent Core mutations while execution is reserved.
  - Project pending and consumed authorization through the provider-neutral protocol, preserve audit history, and invalidate stale authority.

- [x] **10.2.3 Explicit Autonomy Grant**
  - Persist one exact pending envelope delta bound to the repository, active Feature/Change, and request revision; proposing it never grants authority.
  - Require a revision-bound `AUTHORIZE`, `REJECT`, or strict-subset `NARROW` decision, and retain the resolved proposal in append-only Core audit history.
  - Keep canonical path containment, explicit budgets, monotonic human-decision/handoff metrics, and hard exclusions for force/history rewrite/reset/tag/release operations.
  - Project the exact proposal and decision options through Core so material choices remain user-driven.

- [x] **10.3 OpenCode Autonomous Continuation**
  - Consume Core's structured outcome and the active Autonomy Envelope.
  - Wait for CI/Oracle/builds instead of ending the session.
  - Retry safe transient failures within policy.
  - Ask the human only for material decisions.

- [x] **10.3.1 Typed Material Clarification**
  - Require Core-selectable, durable decisions and distinct options at assessed intake; resolve only exact pending choices in stable order.
  - Preserve legacy unresolved clarifications as fail-closed until exact, revision-bound Core recovery structures their choices without answering them.

- [x] **10.3.2 Legacy Non-Material Recovery**
  - Recover an exact legacy detail explicitly confirmed as non-material by recording it as an unaffirmed Observation in the same durable Core mutation that removes the blocker.
  - Preserve auditability and autonomy state; keep remaining unstructured detail fail-closed and resume only when no material work remains.
  - Expose the distinct exact recovery through the provider-neutral protocol and typed OpenCode V2 tool without inferring classification from prose.

- [ ] **10.4 ChangeBudget Envelope Bridge**
  - Allow exact-path amendments automatically when they fit a previously authorized envelope.
  - Allow bounded numeric budget adjustments without repeated approval.
  - Handle authorized `BASELINE_HEAD_MOVED` transitions without unnecessary handoffs.
  - Represent pre-existing preserved untracked files without forcing them into feature commits.

- [ ] **10.5 Autonomy Acceptance Suite**
  - Normal feature: **<= 5 human interventions**.
  - Normal release: **1 prompt** when publication is pre-authorized.
  - Tests/builds/Oracle/CI/waits/worktrees/hashes/uploads: **0 prompts**.
  - More than 10 human handoffs for a normal feature is an autonomy failure.
  - Produce an end-of-work autonomy report.

---

## Completed features

### Feature 1 — Core [complete]

- [x] Define the project architecture and stack.
- [x] Create durable project authority.
- [x] Create feature/change lifecycle.
- [x] Add revisioned state and validation.
- [x] Add `AUTOMATIC / USER / NONE` guidance.
- [x] Add safe restart/recovery behavior.
- [x] Deliver schema 9 and safe compatibility behavior.

### Feature 2 — Work Queue [complete]

- [x] Add `ACTIVE`, `READY`, `BLOCKED`, `FROZEN`, `WAITING`, and `DONE`.
- [x] Allow blocked/frozen work without freezing the whole repository.
- [x] Model dependencies, conflicts, locks, resume points, review, and verification state.
- [x] Preserve history and resume safely after restart.
- [x] Dogfood the queue on EvoSpec itself.

### Feature 3 — Scalable Discovery [complete]

- [x] Keep repository discovery bounded and deterministic.
- [x] Avoid turning large repositories into an automatic dead end.
- [x] Add safe evidence discovery and external SDD structural awareness.
- [x] Preserve fail-closed behavior when evidence is insufficient.
- [x] Handle historical managed OpenCode resources safely.

### Feature 4 — Capability Selection [complete]

- [x] Detect `AMBIGUOUS_CAPABILITY`.
- [x] Persist structured candidate snapshots.
- [x] Add revision-bound `select_capability`.
- [x] Support existing-capability selection.
- [x] Support explicit `CREATE_STANDALONE_CAPABILITY` for `NEW`.
- [x] Reject stale, forged, replayed, malformed, or unoffered selections.
- [x] Expose the flow through the typed protocol.

### Feature 5 — Discovery Recovery [complete]

- [x] Add `DISCOVERY_RECOVERY_REQUIRED`.
- [x] Persist pending discovery recovery.
- [x] Add Core-owned `recover_discovery`.
- [x] Validate exact evidence IDs, fingerprints, limits, and provenance.
- [x] Fail closed when evidence is invalid or insufficient.
- [x] Survive restart before evidence collection.
- [x] Connect successful recovery to capability selection when required.
- [x] Prove the natural flow without manually constructing `IntentAssessment`.

### Feature 6 — Natural OpenCode Integration [complete]

- [x] Project Core-owned recovery and selection state.
- [x] Expose typed recovery/selection helpers.
- [x] Prevent the model from fabricating assessments, candidates, or evidence conclusions.
- [x] Continue automatically when Core guidance allows it.
- [x] Ask the human only for actual ambiguity/material decisions.
- [x] Keep managed OpenCode resources refreshable and fail-closed on unknown edits.

### Feature 7 — Human Dashboard [complete]

- [x] Add `evospec ui`.
- [x] Serve a loopback-only, read-only dashboard.
- [x] Add `/api/context`.
- [x] Add SSE `/api/events` with polling fallback.
- [x] Make the UI human-first: current work, blockers, features, tasks, and technical details.
- [x] Add responsive desktop/mobile behavior.
- [x] Preserve tab selection across realtime rerenders.
- [x] Package dashboard assets in installed and native distributions.

### Feature 8 — Reproducible Release / v0.5.0 [complete]

This completed product milestone is represented by the source snapshot. Prior-repository tags, release assets, CI run evidence, and commit references are not imported or claimed here.

- [x] Include reproducible build and package-metadata validation tooling.
- [x] Include Windows and Linux native build and installer sources.
- [x] Document release identity and artifact validation gates.

---

## Paused work

### Feature 9 — External Blocker Reconciliation [paused]

Goal: safely reevaluate a persisted blocker when new attributable evidence shows that the external condition changed.

- [ ] Define the blocker/evidence reconciliation model.
- [ ] Record attributable external evidence.
- [ ] Reevaluate whether the blocker still applies.
- [ ] Preserve blocker history and auditability.
- [ ] Let Work Queue choose the next legal state after the blocker is satisfied.
- [ ] Use the historical 0.4.3 artifact-quota blocker as a real acceptance case.

**This remains paused unless a future roadmap decision explicitly re-prioritizes it; the Autonomy Pass is historical planning, not an active prerequisite.**

---

## Future

- [ ] Additional providers beyond OpenCode.
- [ ] Broader workflow validation across more project types/platforms.
- [ ] Dashboard write actions only if a future product decision justifies them.
- [ ] Continue simplifying EvoSpec whenever a safety mechanism creates unnecessary human coordination.
