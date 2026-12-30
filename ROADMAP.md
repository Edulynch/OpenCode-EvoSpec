# EvoSpec Roadmap

## Current focus

**Stable maintenance and on-demand evolution.** [v0.26.2](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.26.2)
is the stable baseline. We prioritize reproducible defects, security fixes and compatibility with Codex and OpenCode.
This patch verifies [isolated OpenCode advisors](docs/standalone-cli.md#independent-review) in the active profile (#307, #308).
Current work separates [host evidence and decision rules](docs/standalone-cli.md#independent-review) and checks direct JSON transport across both hosts.

- Propose a feature when a real project exposes a gap. Describe the workflow, what happened and what you needed.
- Keep changes small and test the affected behavior. Automate a task only when repetition justifies it.
- Follow **Zero Code Legacy**. Keep retired adapters out of the runtime and preserve existing Core history.

[#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72) records priorities and decisions.
See the [repository instructions](AGENTS.md) for maintenance rules.

## Delivered work and status

| Work | State |
| --- | --- |
| [Project delegation · #286](docs/standalone-cli.md#delegation) | v0.23.0 supports one-time chat confirmation or signed grants. Both clients require independent review and separate permissions for review, acceptance and closure. Human decisions remain the default. v0.23.1 corrects title-only participant matches (#290). |
| [Cancel an unused correction · Feature 008](docs/standalone-cli.md#cancel-an-unused-correction) | v0.22.0 supports permanent cancellation by explicit chat confirmation. v0.21.0 cannot read these new receipts. |
| [Chat decisions #300](https://github.com/Edulynch/OpenCode-EvoSpec/issues/300) | The [CLI](docs/standalone-cli.md#chat-decisions) applies adoption, Constitution, Stack, clarification, notes policy and eligible cancellation in registered chats. |
| [Chat review · Feature 007](docs/standalone-cli.md#chat-review) | Registered clients can relay approvals of selected reports and a separate acceptance and closure. Core checks scope and records the agent as intermediary. The [OpenCode Build trial](docs/release-readiness.md#live-chat) verified session continuity and separate decisions. Core cannot authenticate the speaker. [Global Kael trials](docs/release-readiness.md#global-validation) covered human and delegated decisions. |
| [Explicit actions #262](https://github.com/Edulynch/OpenCode-EvoSpec/issues/262) | One catalog generates the packaged OpenCode commands and explicit Codex skills. [Project setup #263](https://github.com/Edulynch/OpenCode-EvoSpec/issues/263) installs selected actions with `evospec init --agent opencode --agent codex`. [Shared CLI #264](https://github.com/Edulynch/OpenCode-EvoSpec/issues/264) supports session-bound work and bounded Python evidence. Terminal review supports grouped approval and separate closure. |
| [Explicit clients #265](docs/migration.md) | Source removes MCP, Direct, private confirmation and the OpenCode plugin. Retain Core readers. [Qualification #266](docs/release-readiness.md#explicit-source-integrations) checks installed clients, historical readers and protected decisions. Publication remains separate. |
| Agile command workflow | [#124](https://github.com/Edulynch/OpenCode-EvoSpec/pull/124) integrated the optional-stage workflow and intent-based decisions for v0.8.0. [#123](https://github.com/Edulynch/OpenCode-EvoSpec/issues/123) records representative product acceptance, not release qualification. |
| Composed-only workflow | [AC0](docs/ac0-consolidated-mvp.md) describes the MVP; [AC4.R1](docs/ac4-r1-legacy-retirement.md) records State retirement without a migrator. Existing supported Composed history remains. |
| Project governance and adoption | [AC7 #94](https://github.com/Edulynch/OpenCode-EvoSpec/issues/94) and [AC8 #95](https://github.com/Edulynch/OpenCode-EvoSpec/issues/95) integrated within accepted scopes. [AC9 #96](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7454518714) operational cutover and self-dogfooding are `ACCEPTED_SCOPED`, not full native qualification. |
| Guidance and documentation | [#153](https://github.com/Edulynch/OpenCode-EvoSpec/pull/153) integrates concise technical Markdown guidance and checkpoint-based Task and acceptance-criterion progress. It builds on the readable Feature and decision documents and optional planning guidance from [#146](https://github.com/Edulynch/OpenCode-EvoSpec/issues/146) ([#149](https://github.com/Edulynch/OpenCode-EvoSpec/pull/149)). [#111](https://github.com/Edulynch/OpenCode-EvoSpec/issues/111) simplifies packaged guidance and current references. Core remains authoritative. |
| Evidence and acceptance | [#156](https://github.com/Edulynch/OpenCode-EvoSpec/pull/156) integrates objective evidence reuse and grouped ordinary-chat acceptance tracked in [#154](https://github.com/Edulynch/OpenCode-EvoSpec/issues/154). Explicit human Complete remains separate. |
| Runtime distribution | [v0.20.0](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.20.0) predates explicit actions. [#139](https://github.com/Edulynch/OpenCode-EvoSpec/issues/139) tracks v0.9.2; [#132](https://github.com/Edulynch/OpenCode-EvoSpec/issues/132) records v0.9.1 publication; [#130](https://github.com/Edulynch/OpenCode-EvoSpec/issues/130) records v0.9.0 publication. [v0.7.0](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.7.0) introduced the uv distribution qualified on hosted Windows and Linux ([#107](https://github.com/Edulynch/OpenCode-EvoSpec/issues/107)). The v0.6.0 archives remain available; the unpublished native installer plan is superseded, not passed. [Release evidence](docs/release-readiness.md). |
| Product simplification | [#145](https://github.com/Edulynch/OpenCode-EvoSpec/pull/145) integrated [#135](https://github.com/Edulynch/OpenCode-EvoSpec/issues/135): autonomous Implement and explicit Complete. [#142](https://github.com/Edulynch/OpenCode-EvoSpec/pull/142) integrated [#133](https://github.com/Edulynch/OpenCode-EvoSpec/issues/133): lean Skills, retired compatibility guidance, and read-only update checks. [#134](https://github.com/Edulynch/OpenCode-EvoSpec/issues/134) simplifies onboarding with local project references and an optional Stack; [#136](https://github.com/Edulynch/OpenCode-EvoSpec/issues/136) is conditional follow-up. |
| Native UX and comparison | [#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68) records the completed consumer trials. Track new findings separately. Full native E2E remains unqualified. Comparison and residual technical efficiency work are on hold. |

## Historical milestones

- The original [001 Core bootstrap](https://github.com/Edulynch/OpenCode-EvoSpec/tree/5b84b51aa5889ca54730dc80b5448c0506d66dc1/specs/001-core-bootstrap)
  and [002 MVP workflow](https://github.com/Edulynch/OpenCode-EvoSpec/tree/5b84b51aa5889ca54730dc80b5448c0506d66dc1/specs/002-mvp-workflow)
  retain their original definitions, plans and Tasks in Git, not current Core authority.
- [E0 method validation](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/e0-v2-validation.md)
  and [E1 PR #3](https://github.com/Edulynch/OpenCode-EvoSpec/pull/3) record
  method approval and early implementation. The [previous roadmap](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/ROADMAP.md)
  retains the earlier State-era milestones and paused plans.
- [AC4.R3 method-evolution evidence](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/ac4-r3-method-evolution.md)
  and [AC5 compact confirmation evidence](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/ac5-compact-confirmation.md)
  record scoped results, not broader native or release qualification.
- [AC9 native discovery and read-only status](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7450660233),
  [normal fresh-session recovery](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7451074093),
  and [the bounded Feature closure at revision 14](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7454332428)
  are operator reports. They do not establish interactive ASK or interrupted-publication recovery.
- The [#69 release assessment](https://github.com/Edulynch/OpenCode-EvoSpec/issues/69)
  and [Mission C efficiency evidence](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/mission-c-execution-efficiency.md)
  are historical; neither qualifies v0.7.0 nor demonstrates an improvement.
