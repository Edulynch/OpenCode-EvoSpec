# Changelog

This changelog records EvoSpec source changes. Previous-repository tags, release assets, CI records, and commit references are not imported or claimed here.

## 0.27.2 - Scope independent decisions and supply exact verdicts

- Assess studies against their agreed outcome, methods and evidence. A negative result can complete a study without authorizing product selection, spending or launch. Required thresholds and human decisions still apply.
- Supply both independent reply blocks with the exact proposal ID for review, acceptance and closure. Codex and OpenCode relay the blocks unchanged. Strict verification, prior decisions and the acceptance required for closure remain in force.
- Upgrade the CLI and run `evospec integrate update` to refresh managed integrations. Preserve project history, grants and review policies.

## 0.27.1 - Verify Codex advisor histories on Windows

- Recognize equivalent normal and extended local drive paths in the same Codex thread. Check directory identity and the child filename before opening the resolved history.
- Distinguish an unreadable or invalid path from missing or duplicate verdicts. Preserve rejection, strict verdict parsing and independent review. An unverifiable history still blocks a decision.
- Upgrade the CLI and refresh managed integrations with `evospec integrate update`. Existing grants, review policies and Feature history are preserved.

## 0.27.0 - Independent review across native and optional hosts

- Separate decision rules from host history readers and optional private execution receipts. Include current report decisions and acceptance evidence where applicable.
- Accept one fenced verdict or surrounding whitespace. Preserve rejection reasons and block extra prose, mismatched identifiers and repeated decisions.
- Pass JSON directly to avoid shell pipelines. Refresh commands and skills with `evospec integrate update`. Existing grants and independent sessions remain valid.

## 0.26.2 - Verify isolated OpenCode advisors in the active profile

- Support private OlympusAgents reviews with Kovan and a fresh, tool-free Vera under the same Kael. Core checks the recorded preview and the exact proposal before each decision.
- Read the active OpenCode profile database. A conflicting override or missing history stops verification without searching another profile or requesting manual acceptance.
- Upgrade all readers before recording Vera receipts. Refresh managed commands and skills with `evospec integrate update`. This patch preserves existing grants and independent-session reviews.

## 0.26.1 - Attribute Codex advisor verdicts to the child turn

- Fix false rejections when a Codex child inherits prior answers and tool calls. EvoSpec validates the parent, child and recorded history boundary before checking the child's own turn. New Codex reviews request a fresh child without inherited turns.
- Only an explicit negative verdict for the current proposal returns ADVISOR_REJECTED. Missing, ambiguous or invalid evidence returns ADVISOR_UNAVAILABLE. Stop and report the technical block without asking for manual acceptance. Human-only work and separate-session review keep their existing requirements.
- Refresh managed actions with `evospec integrate update`. Existing preferences, grants and decision history need no migration.

## 0.26.0 - Independent advisor review in the implementing thread

- Codex Desktop and OpenCode can use a fresh independent advisor for each delegated review, acceptance and closure. The coordinator applies the proposal. Core checks the native child verdict against the exact evidence and records the actor, reviewer and executor separately.
- Registered auto projects default to INDEPENDENT_ADVISOR. Use `evospec integrate --reviewer INDEPENDENT_SESSION` for separate-session review, add `--global` for the user default or use `--reviewer inherit` to remove a project override. Manual decisions, signed grants and human-only criteria retain their safeguards.
- Upgrade all readers and run `evospec integrate update` before using advisor review. Older readers cannot read schema 3 preferences or advisor receipts. Verification depends on accessible local host records and trusts the local account. Missing or ambiguous proof blocks the advisor route.

## 0.25.0 - Automatic and manual project decisions in chat

- Codex and OpenCode can now apply adoption, Constitution and Stack changes, material clarifications, working notes policy and cancellation of eligible unused corrections. Finish adoption before creating the first Feature. Original files and history are preserved.
- The effective integration mode now covers these decisions. Use `evospec integrate --approval manual` for explicit confirmation in one project or `evospec integrate --global --approval manual` for projects that inherit the default. Review existing auto settings before upgrading.
- Core binds the preview to the project, session, revision and content. Automatic decisions and explicit replies relayed by the agent have distinct receipts. Feature grants retain their limits and an independent reviewer is still required for delegated review.
- Upgrade all readers before recording new decisions. Older versions may reject the new history. Refresh owned actions with `evospec integrate update` and reopen both clients.

## 0.24.0 - Automatic approval with an independent reviewer

- New projects inherit automatic delegation in Codex and OpenCode. A separate reviewer can review eligible evidence, accept the Feature and close it. Self-review and human-only decisions remain blocked.
- Use `evospec integrate --global --approval manual` to require human decisions by default. Override one project with `evospec integrate --approval auto` or `--approval manual`. Use `--approval inherit` to remove the override. Check `evospec integrate list` and `evospec delegation --json`.
- Upgrade all clients before refreshing managed actions with `evospec integrate update`. Older projects retain their explicit grants and human review settings. The new user index uses schema 2. Earlier versions cannot read it.
- Automatic enrollment records INTEGRATION_AUTO. Revocation, signed authority and scoped grants retain their limits. No publication or deployment permission is included.

## 0.23.2 - Shorter project delegation prompts

- Codex and OpenCode now request a two-line preview for chat grants and revocations. The question covers the project, permissions gained or lost, scope and duration. A short note explains who relays consent and the limits of identity verification.
- Clients keep the proposal ID and revision for the exact CLI operation. Host instructions can still require a visible revision. The OpenCode guidance also calls for standalone CLI commands without shell suffixes.
- Refresh the managed actions in existing projects. Existing grants and history remain valid. No migration or new consent is needed to retain them.

## 0.23.1 - Review preparation materials under delegation

- A Feature title mentioning real participants no longer blocks delegated review
  of preparation materials by itself. Actual participant work and explicit human
  decisions remain protected. When Core requires a person, it identifies the
  field and rule without copying the field contents ([#290](https://github.com/Edulynch/OpenCode-EvoSpec/issues/290)).
- Upgrading from v0.23.0 requires no history migration or new grant.

## 0.23.0 - Delegate Feature decisions in chat

- Use `$evospec-delegation` in Codex or `/evospec.delegation` in OpenCode to
  grant, inspect or revoke project permissions. Choose review, acceptance
  and closure independently. One chat confirmation covers current and future
  Features until revoked. Human decisions remain the default.
- The client relays consent and assigns an independent reviewer. Core checks
  separate sessions, current evidence and permissions. It cannot authenticate
  people. Signed grants support selected Features and expiry. Chat cannot
  override a signed project.
- Human-only decisions stay with the owner. Delegation excludes releases,
  deployments, cancellation and governance changes. This version also
  clarifies cancellation prompts and the OpenCode closure preview.
- **Upgrade every reader before granting permissions.** Keep a backup, update
  the CLI, preview `evospec integrate --refresh --dry-run`, then apply
  `evospec integrate --refresh`. Reload clients and check `evospec doctor`.
  Earlier releases reject delegation history even after revocation.

## 0.22.0 - Cancel unused corrections from chat

- Use `$evospec-discontinue` in Codex or `/evospec.discontinue` in OpenCode
  to cancel an active, unused correction. Review the exact target, revision and
  reason before confirming. Core trusts the agent to relay the reply and
  cannot authenticate the speaker.
- Cancellation is permanent. Core records `CANCELED`, retains the history and
  excludes the correction from automatic work selection. It records no delivery,
  acceptance or closure. Ordinary Features, work already started and `NO_GO`
  remain outside this action.
- **Upgrade every reader before the first cancellation.** Back up the project,
  update the CLI, teammates and automation to v0.22.0 or a compatible successor,
  then preview and apply `evospec integrate --refresh`. Reload the clients and
  check `evospec doctor`. v0.21.0 rejects the new receipt. Keep a compatible
  reader for rollback. Removing the actions leaves the receipt intact.

## 0.21.0 - Native chat workflows

- Install 17 explicit Codex skills and 17 OpenCode commands with `evospec init`.
  Both clients use the same CLI and Core. Setup leaves existing history intact.
- Review selected reports in chat, then confirm acceptance and closure separately.
  Core checks the proposal, session and revision. It trusts the agent to relay your
  reply and cannot authenticate the speaker. Interactive terminal review is also available.
- Keep the same OpenCode session across turns. Live testing covered OpenCode Build
  on Windows. Kael and Desktop V1 remain outside that qualification.
- Chat cannot commit adoption, binding clarifications, governance or policy changes,
  or discontinuation. The CLI can record bounded Python test observations.
- **Breaking migration from v0.20.0.** The plugin, MCP, Direct and private desktop
  confirmation are removed. Stop writers, back up the complete project and disconnect
  old registrations with their original executable before switching. Upgrade every
  reader to v0.21.0 or a compatible successor before recording new evidence or decisions.
  Older readers may reject the history. Removing integrations does not undo receipts.
  Keep a compatible reader or restore a consistent backup after preserving later work.
  Follow the [migration guide](https://github.com/Edulynch/OpenCode-EvoSpec/blob/v0.21.0/docs/migration.md).

## 0.20.0 - Conversational work and technical readiness

- Keep routine answers as unverified working notes in Codex Direct. Project owners
  can group up to eight independent answers or require explicit confirmation.
- Capture scoped test results and distinguish technical readiness from human
  review, acceptance and closure. A passing test never grants acceptance.
- Record cancellation or NO-GO without losing evidence or claiming delivery.
  Restart discontinued work as a new Feature.
- See actual and maximum UTF-8 byte counts for oversized plans. The limit remains
  16,384 bytes. Whitespace alone is invalid. An empty string still means no plan.
- Update both clients before using the new records. Older readers can reject
  this history even after reverting the policy. Existing projects keep their defaults.
- [English guide](https://github.com/Edulynch/OpenCode-EvoSpec/blob/v0.20.0/docs/codex.md) · [Guía en español](https://github.com/Edulynch/OpenCode-EvoSpec/blob/v0.20.0/docs/codex.ES.md)

## 0.19.0 - Codex CLI and shared project continuity

- Resume a Feature in Codex CLI or OpenCode using the same Core, project
  decisions and task progress. Each session keeps its own selection.
- Use `evospec integrate codex` for MCP or add `--direct` for experimental
  terminal access without MCP. Direct leaves protected decisions pending
  by default. Review the optional Windows confirmation limits in the guide.
- Check readiness with `evospec doctor`. Refresh both integrations from the
  same version before recording Codex decisions. Older readers may reject
  their provenance.
- Restore OpenCode skill discovery and verify published assets with
  authenticated release metadata and independent public downloads.
- [English guide](https://github.com/Edulynch/OpenCode-EvoSpec/blob/v0.19.0/docs/codex.md) · [Guía en español](https://github.com/Edulynch/OpenCode-EvoSpec/blob/v0.19.0/docs/codex.ES.md)

## 0.18.1 - Release automation and contributor checks

- Follow the installation and quick-start guides in English or Spanish.
- Valid draft pull requests now keep the promotion check pending until
  review. The check reads the current PR state and ignores superseded commits.
- Owner-approved releases now qualify the same distribution on Linux and
  Windows before publishing the wheel, source archive and SHA256SUMS as
  immutable GitHub release assets.

This patch updates documentation and delivery tooling. CLI behavior and
project data formats are unchanged.

## 0.18.0 - Continuity in delegated turns

- Prompt API clients can omit the continuity schema for a child turn that
  needs no workflow reads or writes. Set `evospec_continuity_required` to
  `false` in the user message metadata. The next unmarked turn restores
  normal behavior. Existing permissions and Core state stay unchanged.
- Refresh the [OpenCode integration](docs/opencode.md#refresh-after-an-evospec-update)
  after upgrading. Built-in OpenCode 2.5.1 delegation forwards only text.
- Full Linux qualification now runs three groups in parallel and includes
  the pinned adoption history check.

## 0.17.0 - Simpler adoption and workflow continuity

- Adopt existing projects using local file paths, an agreed Constitution
  and an optional Stack. Describe uncertainty without reconstructing history.
  Older archives remain readable without migration. New requests use paths
  instead of selector objects, mappings and gaps. Refresh the OpenCode
  integration with the matching Core before using the new contract.
- Clarify preserves pending choices across sessions and stops once the
  requirements are sufficient to plan.
- Implement distinguishes intermediate reports from completion and points
  to the next eligible task after context recovery.
- Compact write receipts reduce repeated task and criterion details. Full
  state remains available for inspection and recovery.

## 0.16.0 - Planning, clarification and review

- Plan can register increments, tasks, earlier-row dependencies and checks
  together. The command guides initial registration, read-only previews,
  evidence ownership and qualification without starting implementation.
- Clarify uses scoped decisions and Core question identifiers. Selection
  falls back to the most recently created open Feature when appropriate.
- Review can collect multiple reports and group explicit decisions.
  Complete checks the selected scope and earlier approvals before closure.
- Task progress shows short criterion and prerequisite references. Refresh
  managed OpenCode resources separately from updating project Markdown.
  Existing plans and decisions are not reassigned by installation.

## 0.15.0 - Readable Feature Markdown and Task Review

- [Task evidence](https://github.com/Edulynch/OpenCode-EvoSpec/pull/160) now identifies missing review reports for each reported Task, including shared criteria. Review guidance checks existing observations before suggesting another verification. Human verdicts and explicit Complete remain separate.
- [Feature Markdown](https://github.com/Edulynch/OpenCode-EvoSpec/pull/161) leads with a progress snapshot, grouped checklists and short links. New Specs show increments before acceptance criteria. Writing guidance covers named scenarios and phased plans.
- Use `upgrade_markdown` on clean admitted documents to move existing progress above Task definitions. It preserves authored plans, notes, evidence and history. Installing the release does not rewrite projects.

## 0.14.0 — Evidence Reuse & Grouped Acceptance

- **Objective evidence:** EvoSpec automatically reuses sufficient, attributable evidence for the current Task without rerunning a valid check. Stale artifacts, shell results invalidated by later observed effects, and evidence from another Task or outside the current mandate do not count. Existing host permissions still apply to writes.
- **Subjective acceptance:** Review can group several reports. The model presents its recommendations and ends the turn. Only an explicit subsequent human reply in ordinary chat can accept or reject selected reports; undecided reports stay pending. Workflow decisions use no native question dialogs or deterministic parser for reply meaning. Host permission approval is not acceptance.
- **Integrity and continuity:** The model interprets natural language and can misunderstand it. The adapter and Core enforce message provenance, scope, report eligibility, freshness, and replay protection, and record a group of decisions in one transaction. They do not verify the model's interpretation. Task Markdown still shows progress, and prior valid acceptance and historical provenance are preserved. Explicit human Complete remains a separate action, and all 15 commands remain.
- **Evidence:** [#156](https://github.com/Edulynch/OpenCode-EvoSpec/pull/156) records the implementation and review. Live native OpenCode qualification was not performed.

## 0.13.0 — Technical Markdown & Task Progress

- **Specification and planning:** The Skill guides agents to write concise technical English that reads well in raw and rendered Markdown. Specs state observable outcomes and acceptance criteria; optional plans explain the approach, milestones, dependencies, and verification. Existing authored content and stable IDs are preserved.
- **Progress in `tasks.md`:** A compact summary separates completed Tasks from reports awaiting verification and shows which acceptance criteria have verified evidence or accepted review. Core updates it automatically at authorized, committed Task publication checkpoints. Governed preparation or state-only recovery can leave a labeled snapshot until the next permitted publication; consult Core status for current progress. Generated checkmarks are display only and cannot verify or accept work.
- **Evidence and compatibility:** Changes to a criterion can invalidate evidence for current progress without erasing history. Legacy criteria without anchors link to the Spec; Task or index documents may stay in their existing format if a format-only refresh would exceed the document limit. Autonomous Implement, explicit human Complete, the flexible Constitution, the independent optional Stack, and all 15 commands remain.
- **Existing projects:** After updating, [explicitly request a Composed Markdown refresh](docs/standalone-cli.md#update-or-uninstall) for existing documents. Installing or reading does not refresh them. [#153](https://github.com/Edulynch/OpenCode-EvoSpec/pull/153) records the implementation and evidence; live native OpenCode and editor qualification was not performed.

## 0.12.0 — Readable Feature Documents & Project Decisions

- **Feature documents:** Specs, plans, Tasks, and the Feature index use readable titles and links while preserving durable identities. Task snapshots distinguish completed work from reported work awaiting verification. They link attributable evidence to criteria and revisions; Core status still shows current progress.
- **Project decisions:** The decision log links to the current Constitution instead of showing serialized content in the main text. Earlier versions and authored history remain intact, including history that cannot be reformatted within document limits.
- **Planning:** The primary Skill explains how to write an optional plan around the actual approach, milestones, dependencies, open decisions, and verification. Existing authored plans are preserved unless an agreed change calls for revision.
- **Existing projects:** After updating, [explicitly request a Composed Markdown refresh](docs/opencode.md#refreshing-composed-markdown) for clean v0.11.0 projects; installing or reading does not refresh them. The operation preserves identities, evidence, and checkpoints without accepting work. [#149](https://github.com/Edulynch/OpenCode-EvoSpec/pull/149) records the scope and evidence; live native OpenCode qualification was not performed.

## 0.11.0 — Autonomous Implement & Explicit Complete

- **Implement:** Continue eligible, agreed work without routine confirmations, even when subjective review or future criteria are pending. Explicit scope limits, actual host permissions, and blockers for dependent work still apply.
- **Objective evidence:** Reuse an attributable terminal foreground result from the exact Task checkpoint without replaying implementation. A result does not transfer between Tasks.
- **Review and Complete:** Explicit Review shows the exact Task and criterion and uses native Yes/No without copying a token. Explicit human Complete checks the existing host permissions before recording fresh acceptance and closure in one Core transaction. Existing review bindings are not rewritten automatically.
- **Compatibility and evidence:** All 15 native commands remain. [#145](https://github.com/Edulynch/OpenCode-EvoSpec/pull/145) records source and hosted CI evidence; live native OpenCode qualification was unavailable and is not claimed.

## 0.10.0 — Lean Skills, Zero Legacy & Read-Only Update

- **Lean Skills:** The packaged skill and its companion shrink from 53,686 to 15,381 bytes (71.4% fewer bytes), with all 15 native commands retained. Routine guidance stays in the primary skill; advanced implementation and recovery use the relevant companion section only. Token savings were not measured.
- **Zero Legacy:** Removed the `evospec upgrade` alias and stopped teaching the compatibility `--all` spelling. Pre-Composed or unreadable authority is not a fresh start; the workflow stops without falling back, migrating or deleting user files. Supported Composed history is preserved.
- **Update guidance:** `evospec update` checks the latest published stable release and prints the exact-tag manual install command for a newer release. It does not install or change projects. After installation, run `evospec integrate update` to refresh all registered projects in the per-user index, and use `evospec version` for offline version reporting. See the [CLI guide](docs/standalone-cli.md#update-or-uninstall).
- **Evidence:** [#133](https://github.com/Edulynch/OpenCode-EvoSpec/issues/133), [#142](https://github.com/Edulynch/OpenCode-EvoSpec/pull/142), and [release readiness](docs/release-readiness.md) record the scope and evidence. No full native OpenCode E2E or runtime upgrade was qualified.

## 0.9.2 — Flexible Markdown Constitution

- **Fixed:** Create and amend the Project Constitution using flexible Markdown rather than fixed sections, single-line terms, five-item lists and a 2 KiB structured limit. Existing document safety bounds remain.
- **Preserved:** Native consultation, versions, history, explicit decisions, human edits, ordinary host permissions and independent Technology Stack. Existing unresolved embedded choices require explicit separation; direct historical replacement without sufficient separation evidence is blocked to preserve data.
- **Evidence:** [#139](https://github.com/Edulynch/OpenCode-EvoSpec/issues/139) and [#140](https://github.com/Edulynch/OpenCode-EvoSpec/pull/140) record the original OlympusGate Constitution acceptance and read-only native Build consultation, ordinary Windows/Linux CI and focused regressions. This is not full native OpenCode E2E qualification.

## 0.9.1 — Windows Inventory Compatibility

- **Fixed:** The optional project inventory relies on Windows filesystem permissions instead of custom owner, SID and ACL checks. Legitimately writable SYSTEM-owned profiles can enroll, list, refresh and remove integrations without ownership changes.
- **Simplified:** Removed 92 net production lines and obsolete ACL fixtures. Atomic writes, locking, path/schema checks, POSIX safeguards and independent project/resource ownership remain.
- **Evidence:** [#132](https://github.com/Edulynch/OpenCode-EvoSpec/issues/132) and [#137](https://github.com/Edulynch/OpenCode-EvoSpec/pull/137) record ordinary Windows/Linux CI and successful acceptance on the affected profile. This is a focused compatibility fix, not full native OpenCode E2E qualification.

## 0.9.0 — Independent Technology Stack & Transparent Decisions

- **Independent Technology Stack:** `/evospec.stack` is the fifteenth native OpenCode command. Consult without arguments; use plain language to define or amend agreed choices in optional, human-editable `specs/stack.md`. The Constitution keeps the product vision and principles.
- **Upgrade from v0.8.0:** Explicitly separate legacy Stack choices from the Constitution and reconcile both sources if they coexist. This preserves Constitution versions, adoption history and Feature acceptance. Neither separation nor an agreed Stack choice installs, migrates or implements technology.
- **Transparent decisions:** Recommend only materially useful dependencies, development and test tools, MCP servers, or external services. Explain trade-offs, distinguish agreed, detected, proposed and actually used tooling, and ask in ordinary conversation when a material choice is unresolved. Name conflicts with product principles before acting and hold the affected work.
- **Distribution:** Once the stable release is available, [install the verified wheel and explicitly refresh each integration](docs/standalone-cli.md#update-or-uninstall). [#130](https://github.com/Edulynch/OpenCode-EvoSpec/issues/130) tracks release evidence; full native OpenCode E2E and performance gains are not claimed.

## 0.8.0 — Agile & Human-First

- **Workflow:** Specify an outcome, implement and verify agreed work, then explicitly complete with current evidence. Increments, Tasks, and check bindings can be planned as needed. Living Features evolve in place without losing accepted history.
- **OpenCode:** The [14 native commands](docs/opencode.md#current-composed-integration) add `review`, `converge`, `complete`, and `list` and retire public `tasks`, `verify`, `pause`, and `close`. `implement` continues agreed work; `test` observes behavior without editing or recording verification. `complete` is an explicit, argument-free action with deterministic evidence checks, not a chat instruction.
- **Human-First:** Commands and plain language follow the same workflow rules, including natural-language adoption and clarification. Results lead with the outcome and preserve the invoked slash name and safe, meaningful arguments when available. The Constitution, optional Technology Stack, and Feature Markdown remain user-editable.
- **Onboarding:** Read the packaged companion with Read and distinguish a ready fresh project from genuine readiness failures. Locator ownership failures identify the rejected stage without weakening checks.
- **Distribution:** [Install or update from the verified wheel](docs/standalone-cli.md#uv-distribution) once the stable release is available, then refresh each project. [#125](https://github.com/Edulynch/OpenCode-EvoSpec/issues/125) tracks release evidence separately from [representative product acceptance](https://github.com/Edulynch/OpenCode-EvoSpec/issues/123#issuecomment-7691368492).

## 0.7.0 — 2026-12-12

- **Distribution:** [v0.7.0](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.7.0) uses a universal Python wheel, an sdist, and `SHA256SUMS` through GitHub Releases only. `uv tool` installs and removes all three entry points; EvoSpec only prints update guidance. The unpublished native installer candidate is superseded, not qualified. The published v0.6.0 portable archives remain available. Project refresh and removal remain explicit. See [uv distribution](docs/standalone-cli.md#uv-distribution).

## 0.6.0 — First public release

- **Composed continuity:** human-readable Feature documents, dynamic Tasks, revision-bound implementation mandates, and evidence linked to individual criteria. Verification and closure remain separate ([#74](https://github.com/Edulynch/OpenCode-EvoSpec/pull/74), [#75](https://github.com/Edulynch/OpenCode-EvoSpec/pull/75), [#76](https://github.com/Edulynch/OpenCode-EvoSpec/pull/76), [#77](https://github.com/Edulynch/OpenCode-EvoSpec/pull/77), [#79](https://github.com/Edulynch/OpenCode-EvoSpec/pull/79), [#80](https://github.com/Edulynch/OpenCode-EvoSpec/pull/80)).
- **Breaking — Composed-only workflow authority:** retired the legacy State runtime, its lifecycle commands, and request-scoped objective/browser lanes. Existing Composed history remains supported; preserve legacy State unchanged. There is no State fallback or automatic migration. Core modularization and method evolution use the supported Composed operations ([#81](https://github.com/Edulynch/OpenCode-EvoSpec/pull/81), [#82](https://github.com/Edulynch/OpenCode-EvoSpec/pull/82), [#83](https://github.com/Edulynch/OpenCode-EvoSpec/pull/83); [compatibility guide](docs/opencode.md#current-composed-integration)).
- **Scoped decisions:** revision-bound PROJECT/FEATURE decisions and same-scope supersession with [compact OpenCode chat confirmation](docs/opencode.md#confirm-a-scoped-decision) ([#86](https://github.com/Edulynch/OpenCode-EvoSpec/pull/86)).
- **Verification robustness:** suppress Python criterion-generated bytecode without excluding repository inputs ([#89](https://github.com/Edulynch/OpenCode-EvoSpec/pull/89)); accept the demonstrated Windows regular-file path/descriptor execute-bit representation difference while retaining strict identity and before/after checks ([#90](https://github.com/Edulynch/OpenCode-EvoSpec/pull/90)).
- **Recovery:** revalidate without unnecessary product rewrites ([#84](https://github.com/Edulynch/OpenCode-EvoSpec/pull/84)); distinguish same-mandate stale-evidence refresh from checkpointed revalidation, reopening, and unknown-outcome reconciliation ([#91](https://github.com/Edulynch/OpenCode-EvoSpec/pull/91)).
- **Distribution:** `.project-version` is the release identity for source, Python artifacts, native bundles, and the exact release tag. The [published v0.6.0 release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.6.0) contains two Windows/Linux x86_64 portable ZIPs and `SHA256SUMS`; the three version aliases work offline. Runtime placement, replacement, and removal are manual. OpenCode integration, refresh, and removal remain explicit. Source installation requires Python 3.11+; macOS remains deferred. See [release readiness](docs/release-readiness.md).
- **Evaluation limits:** scoped dogfood and fixture results are not full current native E2E qualification or demonstrated token savings. Additional efficiency work is parked and the measured benchmark remains on hold. See [roadmap](ROADMAP.md#current-focus) and [release readiness](docs/release-readiness.md).

### Earlier source history carried into 0.5.0 (pre-Composed retirement)

- **E0/E1:** owner-approved V2 methodology, durable Feature/Slice/Task/checkpoint agreements and recovery across sessions ([PR #3](https://github.com/Edulynch/OpenCode-EvoSpec/pull/3)); guarded accepted-Task progress ([PR #6](https://github.com/Edulynch/OpenCode-EvoSpec/pull/6)).
- **R3:** objective criterion receipts and separate, idempotent Slice outcome acceptance under explicit known-input coverage ([PR #14](https://github.com/Edulynch/OpenCode-EvoSpec/pull/14), [PR #16](https://github.com/Edulynch/OpenCode-EvoSpec/pull/16)); Windows executable fingerprint and mandatory native permission corrections ([PR #33](https://github.com/Edulynch/OpenCode-EvoSpec/pull/33), [PR #34](https://github.com/Edulynch/OpenCode-EvoSpec/pull/34)).
- **R4/R5:** active/multi-Slice acceptance indexes, independently approved subsequent Slices, read-only continuation and separate evidence/outcomes for a second Slice ([PR #19](https://github.com/Edulynch/OpenCode-EvoSpec/pull/19), [PR #21](https://github.com/Edulynch/OpenCode-EvoSpec/pull/21), [PR #23](https://github.com/Edulynch/OpenCode-EvoSpec/pull/23), [PR #25](https://github.com/Edulynch/OpenCode-EvoSpec/pull/25), [PR #27](https://github.com/Edulynch/OpenCode-EvoSpec/pull/27)).
- **R6:** independent human-confirmed Feature completion (schema 18) and explicit reopening cycles (schema 19) ([PR #29](https://github.com/Edulynch/OpenCode-EvoSpec/pull/29), [PR #31](https://github.com/Edulynch/OpenCode-EvoSpec/pull/31)).
- **Qualification evidence (not a release):** Windows OpenCode v2.3.2 R3-B and R5-C native tests passed under an explicitly owner-approved proportional permission oracle ([T2 #36](https://github.com/Edulynch/OpenCode-EvoSpec/issues/36), [T3 #37](https://github.com/Edulynch/OpenCode-EvoSpec/issues/37)). Normal read-only recovery across two independent native sessions passed ([T4 #38](https://github.com/Edulynch/OpenCode-EvoSpec/issues/38)). Windows power-loss durability remains untested.
- These merged changes and tests do **not** publish native assets or a GitHub/PyPI release. Release-candidate assessment remains a separate decision ([T6 #40](https://github.com/Edulynch/OpenCode-EvoSpec/issues/40)).

## 0.3.3 - Source history

- Report uninitialized lifecycle authority as the recoverable `INIT_REQUIRED` workflow result across status, protocol, and OpenCode context without treating integration registration as initialization.

## 0.3.2 - Source history

- Candidate source version adds `EvoSpec <resolved archive version> installed successfully.` after successful Windows installer cleanup.
- Updated onboarding and release-readiness documentation for the installer workflow.
- Added the Windows/Linux release-candidate workflow sources; this changelog does not claim a run or published assets.

## 0.3.1 - 2026-09-10

- Fixed the Windows one-line bootstrap to download a complete script, execute it in the invoking PowerShell 7 process, preserve output and failures, and remove its temporary file.
- Made the installer-owned `current` directory take precedence in process PATH immediately, with exact transactional rollback and owned-entry removal on uninstall.

## 0.3.0 - 2026-09-09

- Replaced `--root` with `--project`, removing the public `--root` option as a pre-1.0 compatibility change.
- Added integration registration, provider-less refresh, installer sources, and product-first onboarding.
- Improved cross-platform release and installed-runtime reliability.

## 0.2.0 - 2026-09-09

- Added standalone-native packaging support for Windows x86_64, Linux x86_64, macOS arm64, and macOS x86_64; no native assets are published by this source-only repository.
- Added the macOS-compatible `shasum -a 256` installer checksum fallback when GNU `sha256sum` is unavailable.
- No PyPI publication is claimed for this source snapshot; wheel/sdist packaging remains available through the release build tooling.

## 0.1.0 - 2026-09-07

- First pre-1.0 baseline with the Agile SDD workflow, Semantic Locks, provider-neutral protocol, OpenCode native integration, and External SDD awareness.
- Hardened source installation and recovery paths and included the MIT license.
