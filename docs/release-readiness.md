# Release Readiness

## Explicit source integrations

The [current matrix](migration.md#matrix) separates binary discovery from model execution.
Run `python -I -B tests/explicit_native_smoke.py` with both hosts on PATH for isolated discovery.
The source distribution omits MCP, Direct, private confirmation and the OpenCode plugin.
Earlier adapter observations below describe their recorded builds only. They do not qualify
this source. [#266](https://github.com/Edulynch/OpenCode-EvoSpec/issues/266) tracks qualification.

### Qualification of explicit actions

[Issue #266][qualification] records the exact source commit, hosted runs, package hashes and
any failures. Run manual **CI** on the candidate ref and compare its head SHA before using
the results. Download the audited distribution input by artifact ID. Verify `SHA256SUMS`
and run [installed smoke](../tests/installed_runtime_smoke.py) with the recorded commit and
manifest digest. A version label alone cannot identify a development wheel.

| Action | OpenCode bytes | Codex bytes | Source capability and limit |
| --- | ---: | ---: | --- |
| constitution | 2012 | 1794 | Consult, preview and apply amendments in chat. |
| stack | 2007 | 1782 | Consult and publish against the exact basis. |
| adopt | 2044 | 1819 | Discover, preview and publish before initialization. |
| specify | 1712 | 1489 | Explicit creation with scoped criteria and revision. |
| clarify | 2080 | 1857 | Record notes or apply a scoped decision. |
| plan | 1623 | 1397 | Initial plan. Amend through change. |
| delegation | 3051 | 3016 | Enroll auto or manage explicit grants. Require independent review. |
| review | 2673 | 2449 | Route eligible reports to a reviewer or ask for human approval. |
| implement | 2079 | 1858 | Inspect scope, mandate, begin, report and bounded evidence. |
| test | 1747 | 1521 | Host observation only. CLI test is a separate Python check. |
| converge | 1664 | 1442 | Scoped corrections with criterion links. No new dependencies. |
| policy | 2037 | 1813 | Change working notes policy under current authority. |
| discontinue | 2460 | 2241 | Cancel an unused correction under the effective chat mode. NO_GO remains pending. |
| complete | 2678 | 2303 | Route acceptance and closure according to the active authority. |
| list | 1513 | 1287 | Read available Features without initializing. |
| status | 1559 | 1335 | Read compact progress. Fetch pages at the same revision. |
| use | 1621 | 1394 | Inspect or explicitly select in one session. |
| change | 1656 | 1432 | Revise authorized scope while retaining history. |

This table describes catalog intent and the shared CLI boundary. Run
`python -B -m tests.test_action_catalog` to measure each UTF-8 Markdown entry including metadata.
The 18 commands total 36,216 bytes. The 18 skills including their invocation policies total
33,003 bytes. The synthesized name/help index is 1,007 bytes per host. These are source sizes.
Discovery checks the Codex initial prompt for zero EvoSpec action names and bodies using visible
and hidden controls. OpenCode reports invocation metadata only. Its initial prompt size, actual
model behavior, billed tokens, native permission UI and personal approval remain unverified.

The Windows Codex history hotfix was exercised with nine new CSV fixtures on
Codex Desktop 26.1218.14179.0. All reached revision 12 with distinct real advisors
for review, acceptance and closure. The same thread contained older mixed local
drive paths. The original nine blocked fixtures stayed at revision 9. A separate
OpenCode 2.6.7 trial (commit `e78283a2217c8c7501c5b45a4687ab1781f8e8c2`) lost
its session handle before review. A fresh fixture with explicit session handling
closed at revision 12 with three native advisors. Stable 2.7.0 was not tested live.

During development of #310, isolated Windows trials reached review, acceptance and
closure at revision 12 with real advisors in Codex Desktop 26.1218.14179.0 (native
and Olympus advisor roles in one host) and OpenCode 2.6.7 (default and Olympus
profiles, host commit `e78283a2217c8c7501c5b45a4687ab1781f8e8c2`). These trials
used synthetic documentary evidence and automatic independent advisors. Earlier
refusals remained unapplied in separate fixtures. OpenCode 2.7.0 was not tested live.

On Windows, EvoSpec `42f2b2d` and OlympusAgents `22b3ddc` exercised live OpenCode
2.6.7 (`e78283a2217c8c7501c5b45a4687ab1781f8e8c2`) in a disposable CSV project.
Kael used one Kovan and three distinct tool-free Vera sessions. Four reports at revision 9
reached delegated review, acceptance and closure at revisions 10, 11 and 12. Each receipt
matched its preview and native verdict. Separate negative verdicts in earlier fixtures
left those Features open. This evidence covers the pinned launcher and CLI sources,
not live Olympus execution on OpenCode 2.7.0.

For the v0.26.1 fix on Windows, Codex Desktop 26.1218.14179.0 closed an isolated
four-report Feature at revision 12. The acceptance advisor inherited the parent rollout
with the child boundary at ordinal 675. A read-only replay of the original failure with
boundary 134 also validated. OpenCode 2.6.7 (`e78283a2217c8c7501c5b45a4687ab1781f8e8c2`)
stopped at revision 10 on an explicit negative acceptance verdict. In a different
single-report fixture, OpenCode 2.7.0 closed at revision 9. The tests used native
children with a CLI helper. All seven applied proposals matched their child records.

For #303 on Windows, Codex Desktop 26.1218.14179.0 and OpenCode 2.7.0
(`0bca64a044e2313bc4120aabb9b7eef995dcee1c`) each used one implementing conversation and
three tool-free children in an isolated CLI fixture. Four CSV reports at revision 9 received
four approvals at 10, acceptance at 11 and closure at 12. This exercised native child records
with a CLI helper. It does not qualify automatic skill discovery, other host versions or a release.

Run the [delegation fixtures](../tests/test_delegation.py) with system OpenSSH on both platforms.
Require the chat and signed lifecycle tests and rejection cases to execute. A skip is not qualification.
The fixtures use disposable keys, isolated trust directories and synthetic host sessions.

For [chat review](standalone-cli.md#chat-review), the [scripted clients](../tests/test_explicit_workflow.py)
share ten Tasks and 30 reports. Check the 15-report selection, remaining 15, stale proposal
refusal, separate closure and reread from the other client. The installed smoke reverses the
order of clients. Both use synthetic decisions. Core records the agent as intermediary and
cannot verify the speaker. Keep live user observations separate from these checks.

At [b24582b][baseline], the five adapter resources totalled 138,221 bytes including the
86,457-byte plugin, the 26,673-byte OpenCode skill and the 7,463-byte Direct skill.
Compare the five files under `evospec/resources` excluding AGENTS.md with the 54 current
action files. The distribution changed scope. Neither total measures text sent to a model.

Run `python -B -m unittest tests.test_explicit_workflow.ExplicitWorkflowTests.test_summary_large_utf8_and_lossless_pages`.
Use the same 72-row UTF-8 fixture and Codex selection as the baseline Direct test of the same
name. With the same JSON envelope both give 138,058 bytes for the unpaged control, 34,343
for the bounded projection and 1,854 for the summary. Only the control raises the inline limit.
CLI v1 status adds 44 bytes for a total of 1,898 before the newline. Subsequent pages cost
additional bytes. The earlier 45,790/4,330 estimate used a different fixture and is excluded.

### Live chat

[PR #279](https://github.com/Edulynch/OpenCode-EvoSpec/pull/279) records the Windows
OpenCode V2 2.6.7 Build trial in a disposable project. In the same session, the agent
reviewed two reports at revision 6. Approval left the Feature open at revision 7.
A separate reply authorized closure, verified at revision 8. The replies were relayed
from Codex into the OpenCode CLI conversation. This trial did not exercise Desktop V1,
authenticate the speaker or qualify [Kael](https://github.com/Edulynch/OpenCode-OlympusAgents/issues/486).

<a id="global-validation"></a>

### Global installations and live decisions

- [OlympusGate with Codex](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-8085060885)
  used v0.22.0 to cancel unused correction 019 at revision 442. Core preserved 015
  and the project history. Cancellation granted neither acceptance nor closure.
- [OpenCode Build](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-8085218915)
  blocked an ordinary Feature and canceled an unused correction.
  [Follow-up](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-8085727202)
  checked the authorization instructions. [Isolated Kael](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-8085999948)
  exercised approval, closure and cancellation. A [separate global trial](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-8088806827)
  confirmed cancellation but exposed a proposal ID mismatch at closure. Core rejected that write.
- [Global retests](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68#issuecomment-8116684393)
  used Windows, OpenCode CLI 2.6.7 and OlympusAgents 0.23.0 with Kael and one resumed
  Kovan per project, without local agents. With EvoSpec v0.23.0 and an explicit reminder
  to preserve the proposal ID, [two reports passed at revision 7](https://github.com/Edulynch/OpenCode-OlympusAgents/issues/491#issuecomment-8116679971).
  A separate human reply authorized acceptance and closure at revision 8.
  In another project, [the build at 8f05347](https://github.com/Edulynch/OpenCode-OlympusAgents/issues/495#issuecomment-8116680189)
  recorded one grant at revision 6 and independent review, acceptance and closure
  with `DELEGATED` receipts at revisions 7, 8 and 9. The kit had no participant attempts.
  [#290](https://github.com/Edulynch/OpenCode-EvoSpec/issues/290) covers title matching.

These CLI observations cover specific conversations. They do not establish speaker identity,
desktop behavior, comparative performance or qualification of a new release artifact.

### Retirement and release boundaries

- **Removed.** MCP, Direct, private desktop, plugin and hooks have no packaged executors.
  The Python framework needs no Bun. Consumer project checks can have separate prerequisites.
- **Retained.** The two neutral JSON entry points support independent Composed reads and writes.
  Installed tests exercise both aliases and reject protected operations and retired flags.
  A supplied session identifier is a correlation key, never permission or proof of identity.
- **History.** Follow [reader minimums and rollback](migration.md). Old registrations block
  setup and refresh. Disconnect with the original executable. Preserve unrelated files,
  documents and evidence sources. Older readers can reject new records after disconnection.
- **v0.23.0.** Delegation tests use simulated clients and disposable signing keys.
  Native model execution remains outside this qualification.
- **v0.22.0.** [Release notes](../CHANGELOG.md) cover cancellation and reader compatibility.
  [Scripted clients](../tests/test_explicit_workflow.py) exercise cancellation with synthetic
  replies. See [live cancellation trials](#global-validation) for separate client evidence.
  Follow the [release checklist](#future-release-checklist) for each candidate.
  Technical qualification cannot authorize publication.

[qualification]: https://github.com/Edulynch/OpenCode-EvoSpec/issues/266
[baseline]: https://github.com/Edulynch/OpenCode-EvoSpec/tree/b24582b585fe246f685c3b3e50371fe63363daba

## v0.20.0 candidate checks

The eight changes in [#236](https://github.com/Edulynch/OpenCode-EvoSpec/issues/236)
landed in PRs #245–#252. The Windows checks below used disposable profiles and the candidate
source based on `9ece846`. No model turn or real approval was used.

- [Codex CLI 0.180.0](https://github.com/openai/codex/commit/cc8ab2ea5654c15673ca3095fee461c88429a0c3)
  discovered both skills. Four scripted forms exercised MCP. Direct and the OpenCode protocol
  read the same closed Feature at revision 8. MXC denied an external write, allowed the explicit
  project root and recovered interrupted publication at revision 3.
- [OpenCode 2.6.7](https://github.com/anomalyco/opencode/commit/e78283a2217c8c7501c5b45a4687ab1781f8e8c2)
  passed all five native skill discovery scenarios below, including refresh and removal.
  The README badge refers to this discovery check.
- These checks cover host integration. Interactive prompts, live model behavior and human acceptance
  remain outside the test. Distribution qualification runs separately for each candidate commit.

## OpenCode badge

On Windows, [OpenCode v2.6.0](https://github.com/anomalyco/opencode/commit/9399e28ed575268f8fedd04d790b7c32c0352b54)
loaded the integration from the published [EvoSpec v0.18.1 wheel](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.18.1)
in an isolated project. A local simulated model called `evospec_continuity` with `status`.
Core returned `CONTINUITY_NOT_INITIALIZED` as expected for an empty project.
This checks tool discovery and a read-only request. Provider behavior, permission
dialogs and full workflow execution remain unverified by this check.

## Codex preview

[Issue #221](https://github.com/Edulynch/OpenCode-EvoSpec/issues/221) introduced the Codex adapter.
Starting with v0.19.0, follow the [setup guide](codex.md) for the experimental adapter.

On Windows with Codex App Server 0.179.0, the isolated check discovered the project skill,
connected the three tools, rejected a stale write and denied a form with approvals disabled.
A disposable session exercised a declined form, an approved clarification, Task execution records,
review and completion. The OpenCode protocol read the same closed Feature at revision 8.
The four interactive form responses were scripted. No model turn was started.

[Issue #223](https://github.com/Edulynch/OpenCode-EvoSpec/issues/223) adds experimental Direct.
On Windows, CLI 0.179.0 and the Desktop engine 0.179.0-alpha.5.1 discovered both skills in
separate sessions. The original smoke delivered a new thread ID to Direct in a test harness
and checks the closed Feature by ID at revision 8 with no EvoSpec MCP server connected.

A separate offline check drove each engine with fixed responses on loopback and a temporary wheel.
The real Codex shell read an empty list, created a Feature bound to the host thread and returned
`CONFIRMATION_REQUIRED` for a clarification. Seven project files remained byte-identical across that
refusal in each fixture. Shell permissions were scripted for those commands only. This checks the
engine and shell boundary. It establishes neither GUI behavior nor human confirmation.

[Issue #225](https://github.com/Edulynch/OpenCode-EvoSpec/issues/225) covers Direct outside a writable
workspace. On Windows with [MXC](https://developers.openai.com/codex/windows/), CLI 0.179.0 and the
Desktop engine 0.179.0-alpha.5.1, an external project remained byte-identical after a denied plan.
Adding that project as a writable root allowed revision 2. A journal-only grant left the next change
pending. Restoring project access let Core recover it at revision 3, verified by the OpenCode protocol.
Run `python -I -B tests/codex_windows_sandbox.py` with MXC and a compatible `codex.exe` on PATH.
The [test](../tests/codex_windows_sandbox.py) uses temporary profiles, a synthetic thread ID and
zero model turns. It does not test the graphical permission prompt.

[Issue #231](https://github.com/Edulynch/OpenCode-EvoSpec/issues/231) adds the opt-in Windows
[private review](https://github.com/Edulynch/OpenCode-EvoSpec/blob/f910b34/docs/codex.md#private-review) for one new Feature clarification. CI checks synthetic
input, cancellation, recovery, binding, replay and the installed CLI's rejection of supplied receipts.
It never activates a desktop.

In a separate manual check, a temporary wheel returned from a disabled-button rehearsal without writing.
A physical click on the local Windows console then moved one temporary Feature from revision 1 to 2.
Only the ledger and that Feature's decision document changed. Direct, the OpenCode protocol and both
MXC engines above read one active decision. Neither restricted engine had the original desktop switch
rights. Leave the decision pending there. A click does not qualify identity verification, automated
agent behavior, other protected decisions or a release.

See the [historical validation notes][archive] for the original adapter checks and limitations.

[archive]: https://github.com/Edulynch/OpenCode-EvoSpec/blob/f910b34/docs/release-readiness.md

## Current distribution and decision

**v0.18.0 release preparation.** The [delegated turn contract](https://github.com/Edulynch/OpenCode-EvoSpec/blob/f910b34/docs/opencode.md#continuity-in-delegated-turns)
adds opt-in continuity filtering for compatible prompt API clients (#207).
Full Linux discovery runs across three groups (#209). The distribution checks
cover installed packages and adapter fixtures. Live model behavior and native
permission dialogs require separate evidence. See the [release checklist](#future-release-checklist).

**[v0.17.0](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.17.0).** Includes compact receipts (#201), Clarify continuity
(#202), Implement guidance (#204) and simpler Adopt (#205). Keep Core and
the OpenCode integration in sync. See [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72)
for evidence and limitations. Source checks, installed distribution checks
and native model behavior are separate results. Publication requires the
[release checklist](#future-release-checklist).

**v0.16.0 release preparation** is tracked in
[#196](https://github.com/Edulynch/OpenCode-EvoSpec/issues/196).
Qualification covers the exact candidate and its installed distribution.
The isolated dashboard Plan trial exercises a single workflow. It does
not qualify every agent, model or native command.

**v0.15.0 release preparation:** [#160](https://github.com/Edulynch/OpenCode-EvoSpec/pull/160)
and [#161](https://github.com/Edulynch/OpenCode-EvoSpec/pull/161) integrated Task review
coverage and readable Feature Markdown. [Source CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/49703485089)
passed at `efbe4870a1803f8afa7dbad7390f9da4b84a75d8`.
See [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72) for qualification and publication evidence.
Native OpenCode inference is separate from distribution checks.

**v0.14.0 release preparation:** [#154](https://github.com/Edulynch/OpenCode-EvoSpec/issues/154)
tracks objective evidence reuse and grouped ordinary-chat acceptance.
[#156](https://github.com/Edulynch/OpenCode-EvoSpec/pull/156) integrated
the reviewed tree at `3b89f49cf53ae7b8adfeb7332cb82282af3a5f88`.
[Ordinary Windows/Linux push CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/49667929068)
passed for that commit; it did not qualify release artifacts. Live native
OpenCode qualification was not performed. The
[publication checklist](#future-release-checklist) applies to the exact final candidate.

**v0.13.0 release preparation:** [#152](https://github.com/Edulynch/OpenCode-EvoSpec/issues/152)
tracks technical Markdown guidance and checkpoint-based progress.
[#153](https://github.com/Edulynch/OpenCode-EvoSpec/pull/153) integrated
the reviewed tree at `703da6712dba5e3ae31d81145a3471c229590976`.
[Ordinary Windows/Linux push CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/49614795016)
passed for that commit; it did not qualify release artifacts. Live native
OpenCode and editor qualification was not performed. The
[publication checklist](#future-release-checklist) applies to the exact final candidate.

**v0.12.0 release preparation:** [#146](https://github.com/Edulynch/OpenCode-EvoSpec/issues/146)
tracks the human-first document improvements. [#149](https://github.com/Edulynch/OpenCode-EvoSpec/pull/149)
integrated the reviewed tree at `92868720494dd56ce10e3f73d2b5c075de508333`.
[Ordinary Windows/Linux push CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/49576658459)
passed for that commit; it did not qualify release artifacts. Live native
OpenCode qualification was not performed. The [publication checklist](#future-release-checklist)
applies to the exact final candidate.

**v0.11.0 release preparation:** [#135](https://github.com/Edulynch/OpenCode-EvoSpec/issues/135)
records the workflow simplification. [#145](https://github.com/Edulynch/OpenCode-EvoSpec/pull/145)
integrated it at `273c7000e437e9b4f660771ffb4a38d4bf4e4c26`; the
[ordinary Windows/Linux push CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/49496719374)
passed for that commit. That run does not qualify the final v0.11.0 artifacts.
Live native OpenCode qualification was unavailable and is not claimed. The
[publication checklist](#future-release-checklist) applies to the final
candidate. Check [GitHub Releases](https://github.com/Edulynch/OpenCode-EvoSpec/releases)
for public availability.

For the prior milestone, [#133](https://github.com/Edulynch/OpenCode-EvoSpec/issues/133)
records the v0.10.0 scope. [#142](https://github.com/Edulynch/OpenCode-EvoSpec/pull/142)
integrated it at `1450ce6e80da84bc86910ba0371f95cb478f90b9`, with
[ordinary Windows/Linux push CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/49420176048)
for that commit only.

The focused flexible Constitution correction passed native creation and read-only
consultation in the disposable OlympusGate acceptance project at [#140](https://github.com/Edulynch/OpenCode-EvoSpec/pull/140).
This is not full native workflow qualification. See [#132](https://github.com/Edulynch/OpenCode-EvoSpec/issues/132)
for v0.9.1 publication evidence.

The focused Windows inventory correction passed real-profile acceptance at
[#137](https://github.com/Edulynch/OpenCode-EvoSpec/pull/137). This does not
qualify the full native workflow. See [#130](https://github.com/Edulynch/OpenCode-EvoSpec/issues/130)
for v0.9.0 publication evidence.

For v0.8.0, see [release tracking in #125](https://github.com/Edulynch/OpenCode-EvoSpec/issues/125)
and [representative product acceptance in #123](https://github.com/Edulynch/OpenCode-EvoSpec/issues/123#issuecomment-7691368492).

**[v0.7.0 introduced the published uv distribution](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.7.0).**
Distribution is through GitHub Releases only, not PyPI; see the [CLI guide](standalone-cli.md#uv-distribution).
The earlier [v0.6.0 portable release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.6.0)
remains unchanged. The unpublished native installer plan is superseded, not passed.
There is no native campaign required for this uv distribution.

The exact v0.7.0 release commit is `aac71873fd8d43ce335a997f867417abc32b9548`.
The [publication receipt in #107](https://github.com/Edulynch/OpenCode-EvoSpec/issues/107#issuecomment-7663179118)
records the completed delivery. Hosted Windows/Linux uv distribution is qualified;
full native model-driven OpenCode E2E is not. The evidence below applies to the
tagged release, not every subsequent master commit.

## GitHub-hosted CI

[CI](../.github/workflows/ci.yml) uses only GitHub-hosted
`ubuntu-22.04` and `windows-2022` runners, with `contents: read` and SHA-pinned actions.

### Protected branches and tags

- Open contributor PRs against `develop`. Both `develop` and `master` require a PR and
  `FAST / Windows`. This aggregate requires **both** Windows and Linux source checks to pass.
  A failed, cancelled or skipped matrix cannot satisfy the aggregate. See the
  [first hosted run](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/50009235568).
- Promote `develop` to `master` with a merge commit. Other non-master branches in the same
  repository are eligible too. The [promotion guard](../.github/workflows/promotion-guard.yml)
  sets `Promotion source` to pending for valid drafts and rechecks the head on ready for review.
  Invalid sources still fail. Converting back to draft restores pending.
  Runs serialize per PR and read live metadata with `pull-requests: read`. The guard ignores
  superseded heads, never checks out PR code and writes only commit statuses.
- Both branches block deletion and force pushes. Version tags matching `v*` block updates
  and deletion. The rules allow tag creation. Ordinary merges do not publish releases.

### Workflow coverage

- **Ordinary validation:** Pull requests and pushes to `master`, including docs/specs-only changes,
  run only the deterministic Python 3.11 unittest subset on both platforms, including guide checks
  and explicit actions with simulated clients. The aggregate
  checks the matrix result. Ordinary validation does not build or upload artifacts.
- **Targeted qualification:** Distribution qualification runs on manual dispatch with no inputs or during automatic release.
  A build job audits the wheel and sdist and checksums both in the `distribution-input` artifact.
  While the build runs, Linux runs full unittest discovery, including the portable permutations.
  Three parallel groups cover the shared client round trip, the other explicit integration tests,
  and all other discovered cases. Each runner rejects discovery errors, duplicate IDs and empty groups.
  Only the last group fetches full history for the pinned adoption test.
  Windows runs the focused source set in three parallel shards. A covers refresh and worktrees, B covers
  integration registration, Unicode pipes, and unsafe locators, and C checks hygiene and persistence
  together with the remaining platform and integration checks. Independent Linux and Windows jobs
  wait only for the build, typecheck the checkout, then download the same artifact by ID and verify
  the exact checkout commit, manifest digest, and package contents. Both rebuild a wheel from that
  sdist and exercise the isolated uv tool lifecycle and installed runtime outside the checkout.
- **Candidate assembly:** After the build, all six source lanes, and both installed-smoke jobs pass,
  the workflow uploads the same three files as `release-candidate`. It downloads that artifact by ID,
  checks exact file names and all three digests, verifies `SHA256SUMS`, and reaudits the wheel and sdist.
- **Version tags:** `v*` tag pushes run only the exact-tag identity job. CI does not publish a release
  or create a tag.

An ordinary CI measurement does not qualify a release. Run full qualification on the exact final
candidate commit and satisfy the separate [publication gates](#future-release-checklist).

The workflow no longer selects or depends on self-hosted runners. This CI migration does not delete
or deregister any existing runner. The tracked `ops/actions-runner` tooling is retained because
runner lifecycle and maintenance remain separate from workflow execution.

## v0.7.0 release evidence

| Check | Result |
| --- | --- |
| [Ordinary CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/49044570462) | PASS, 20 seconds |
| [Manual qualification](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/49044770177) | PASS, 121 seconds; all eight applicable jobs |
| Static analysis | BasedPyright 1.39.10, zero errors and warnings under the configured policy |
| Hosted package lifecycle | Windows/Linux installed uv smoke PASS, same distribution build |
| [Tag identity CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/49047676458) | PASS, 11 seconds; annotated tag points to approved commit |
| [Qualified candidate](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/49044770177/artifacts/16646128676) | Exact three-file set verified; published without rebuilding |
| Public asset verification | All three GitHub asset digests match the qualified files; independent public download checks reported PASS |

## Historical exact-source CI evidence

The earlier #69 first-release snapshot recorded `G5=BLOCKED`,
`G6=NOT_QUALIFIED`, `G7/G8=DEFERRED_PUBLICATION`, and `RELEASE_GO=NO`.
GitHub Releases were empty at the 2026-12-03 audit; the tag inventory and
external package registries were not independently audited. This is
historical evidence, not the current distribution status.

[PR #92's exact-base CI run 47187386383](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/47187386383)
is historical candidate-input evidence only. Neither that run nor the
reference below qualifies v0.7.0; its exact-release qualification is recorded above.

The frozen [#93](https://github.com/Edulynch/OpenCode-EvoSpec/pull/93)
snapshot `dbeea3dfâ€¦` had G1â€“G3 PASS and a controlled G4 pass. Those historical
results do not transfer to the #69 candidate.

Reference snapshot: master [`00875503b881b1d7c5f834e44d2406b809546ec7`](https://github.com/Edulynch/OpenCode-EvoSpec/commit/00875503b881b1d7c5f834e44d2406b809546ec7),
after [PR #91](https://github.com/Edulynch/OpenCode-EvoSpec/pull/91). The [postmerge push run 47158080934](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/47158080934)
completed successfully: five jobs passed, two manual runner-smoke jobs were
skipped. This evidence belongs only to that source snapshot, not to a later
documentation commit or future tagged candidate.

| Gate | Evidence at the reference snapshot |
| --- | --- |
| Windows and Linux source validation | PASS: Python 3.11 source tests and typecheck. |
| Python distribution | PASS: wheel/sdist build and installed-artifact smoke on both platforms; audit of package metadata, MIT license, entry points and resources, rebuild wheel from sdist and exercise both wheels outside the checkout. |
| Native Windows x86_64 | PASS: bundle build/smoke, PowerShell installer tests, documented native bootstrap fixture, versioned archive validation. |
| Native Linux x86_64 | PASS: bundle build/smoke, POSIX installer tests, versioned archive validation. |
| Release-candidate assembly | PASS: both native archives, SHA256SUMS and installer scripts assembled as an internal Actions artifact. |
| Tag identity | SKIPPED: the reference workflow was an untagged push. |
| Manual runner smoke | SKIPPED by design on the push workflow; not a native-host qualification. |

The run listed three unexpired Actions artifacts at audit time, including
`release-candidate` (ID `15753205209`, GitHub-reported artifact digest
`sha256:863dc4d3eea638ab534c9d7b6c632a34923471680b5f10abb2885e977b57d106`).
These are artifact metadata observations, not independent downloads or
rehashing of individual asset contents. That historical release-candidate
artifact contained the native distribution set assembled by CI, not the
separately validated Python artifacts. See [current CI behavior](#github-hosted-ci).

## v0.7.0 release assets

- `evospec-0.7.0-py3-none-any.whl`
- `evospec-0.7.0.tar.gz`
- `SHA256SUMS`

`SHA256SUMS` covers the two payloads, not itself. GitHub's generated source archives
are not uploaded EvoSpec release assets. Release-provided checksums do not
independently authenticate a publisher. See [uv distribution](standalone-cli.md#uv-distribution).

## Platform checks

The README badges cover the [v0.18.0 wheel](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.18.0).
We checked its SHA-256 against the published checksums and installed it with uv in isolated environments.

| Platform | Python | Result |
| --- | --- | --- |
| Windows | 3.11.16 | READY |
| Linux on WSL 2 (Ubuntu 24.04) | 3.12.3 | READY |

In each disposable project, we checked the version, ran `evospec integrate opencode`, confirmed
`Readiness: READY` with `evospec doctor` and removed the integration. Live model calls and native
OpenCode permission dialogs are outside these checks.

## Product and platform qualification boundaries

- **Current Composed workflow:** source/Core/protocol/adapter fixtures and
  reported longitudinal functional evidence are scoped. The compact
  confirmation qualification accepted a reported native positive and
  deterministic negatives; it did not qualify native negative adapter
  dispatch or the permission UI. See [AC5 evidence](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/ac5-compact-confirmation.md)
  and [#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68). Complete native OpenCode E2E remains
  `NATIVE_E2E=NOT_QUALIFIED`. Distribution CI does not run the model-driven OpenCode workflow
  or observe a native permission prompt.
- **Historical qualification:** Windows OpenCode v2.3.2 R3-B and second-Slice
  R5-C passed the separately approved proportional native checks
  ([T2 #36](https://github.com/Edulynch/OpenCode-EvoSpec/issues/36), [T3 #37](https://github.com/Edulynch/OpenCode-EvoSpec/issues/37)); normal read-only
  recovery across two independent sessions was reported in [T4 #38](https://github.com/Edulynch/OpenCode-EvoSpec/issues/38).
  Those State-era checks are historical, not qualification of the current
  Composed-only runtime.
- **Compatibility:** no automatic State migration, no cross-computer
  synchronization, and no claim of Windows physical power-loss durability.
  Existing supported Composed history is preserved; follow the explicit
  document upgrade contract, and do not downgrade after adding scoped
  decisions. EvoSpec is a trusted-local methodology, not a sandbox or
  cryptographic human-authentication boundary.
- **Distribution:** The reference installer results are historical. The
  v0.7.0 Python assets passed hosted Windows/Linux qualification. Keep the
  runtime separate from the consumer root; other platforms are not qualified here.
- **Efficiency:** the exploratory pilot is not a controlled benchmark.
  Additional efficiency work is parked with two completed fixture baselines,
  no candidate, and unresolved termination of the third timed workload.
  No token or user-latency improvement is claimed. [PR #85](https://github.com/Edulynch/OpenCode-EvoSpec/pull/85)
  and [#78](https://github.com/Edulynch/OpenCode-EvoSpec/issues/78) remain on hold.
  [Mission C fixture evidence](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/mission-c-execution-efficiency.md)
  is historical and is not a release gate or measured product improvement.

## Future release checklist

The following applies to a new release, not outstanding work for v0.7.0:

- Confirm supported scope and document the actual qualification limits. Reconcile
  current documentation and changelog with the candidate.
- Update `.project-version` (exactly `vX.Y.Z`, no newline) and put a single
  `## X.Y.Z - Title` section with release notes first in `CHANGELOG.md`.
  The version must exceed both the previous master version and the latest release.
- Open a same-repository PR to `master` titled exactly `release: vX.Y.Z`.
  The repository owner's merge of this named PR explicitly authorizes publication.
  Keep both changes in that merge. Never merge a version bump as routine maintenance.
- [Automatic promotion](../.github/workflows/release.yml) starts after successful
  master push CI. It checks the exact FAST attempt and invokes the same
  [qualification](#github-hosted-ci) as a manual rehearsal on that commit.
  Verify source checks, typecheck, package metadata/license/resources/entry points,
  archive safety, both installed uv lifecycles and the three-file candidate round trip.
  Record commit, artifact ID and all three SHA-256 digests; do not reuse PASS across
  different source commits.
- The workflow creates or verifies the annotated tag, runs the exact-tag validator
  in a read-only job and attaches the qualified files to a draft. It verifies
  the draft digests and master SHA before publishing. No rebuild or PyPI upload.
- Keep immutable releases enabled. Set `EVOSPEC_RELEASE_IMMUTABILITY_CONFIRMED=true`
  after an administrator verifies the setting. Clear it if that setting changes.
  On failure inspect the run, tag and draft. Retry a failed job only for the same
  master SHA. Stop on conflicting tags or existing drafts and never replace assets.
- The read-only verification job authenticates the GitHub API request for release
  metadata with the workflow token. A separate step downloads all three public
  files without credentials. For a 403, check which step failed and the asset
  name in the log. Retry only the failed verification after confirming publication.
- Verify the public tag, asset inventory, and each downloaded file's SHA-256
  against the qualified candidate and `SHA256SUMS`. Do not rebuild or overwrite
  published assets just to reproduce the recorded result.
- Record the OpenCode version and evidence scope only when claiming native
  compatibility. Full model-driven E2E and benchmarks are separate from distribution.

## Release Policy

Versions follow Semantic Versioning. Until `1.0.0`, incompatible changes can
occur in minor releases; patch releases remain backwards-compatible fixes.
A release tag must be an annotated `v<version>` tag whose version exactly
matches `.project-version`. Create it only after the pre-publication gates pass
and the owner authorizes it. The release identity validator checks the
exact stable tag name, annotated object type and target at HEAD. Alternate
spellings, prereleases and build metadata are refused. It is read-only. CI builds and validates candidates. Only the separate
release workflow can create tags and publish qualified GitHub assets.

The inspected reference source contains no `uv.lock`. Do not claim
lockfile-based reproducibility or change dependency authority during
release-only work without authorization.

## License Readiness - MIT

EvoSpec is licensed under the MIT License, declared through PEP 639 project
metadata and distributed in the root `LICENSE` file. `THIRD_PARTY_NOTICES.md`
records provenance and remains alongside the project license.
