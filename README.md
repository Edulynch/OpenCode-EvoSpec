<div align="center">

# 🧬 EvoSpec

### Keep AI development aligned with what you actually meant.

**New session ≠ start from zero.**


EvoSpec keeps important decisions with the project so AI coding agents can continue without rebuilding context.
The model reasons. EvoSpec remembers and keeps the work aligned.

<p><a href="#-the-problem">Problem</a> · <a href="#quick-start">Quick Start</a> · <a href="#project-status">Status</a> · <a href="#-documentation">Docs</a></p>

</div>

## 💥 The Problem
AI can move your code quickly while the reason behind it slips out of view.
New sessions, handoffs, and parallel work can turn a clear goal into disconnected changes.

## 🧠 The Solution
EvoSpec gives OpenCode a durable, project-aware way to stay anchored to your intent.
Describe the outcome in plain language, then keep momentum without losing the decisions that matter.

```text
Your intent  →  Shared direction  →  Confident building  →  A result you recognize
```

## Quick Start

Install from source today with Git access and Python 3.11 or newer. The
v0.6.0 candidate targets [portable archives and checksum verification](docs/standalone-cli.md#native-distribution)
for Windows and Linux x86_64. No native archive or PyPI release is published
for this candidate.

1. **Clone and install EvoSpec from source.**

   ```sh
   git clone https://github.com/Edulynch/OpenCode-EvoSpec.git
   cd OpenCode-EvoSpec
   python -m pip install .
   ```

   Use a Python environment outside the target project's repository root; see
   the [CLI installation guidance](docs/standalone-cli.md#supported-cli-surface).

2. **Connect your project once.**

   ```text
   cd <your-project>
   evospec integrate opencode
   ```

3. **Open OpenCode and explicitly start Composed work.**
   Use `/evospec.specify` to create a Feature, with or without a Project
   Constitution. To agree on project-wide rules first, use
   [`/evospec.constitution`](docs/opencode.md#project-constitution); its first
   approved record can initialize the same workflow without a Feature.
   Status and consultation never initialize or recover.
   If old `.evospec/state.json` authority is present or the state is mixed or
   corrupt, stop and preserve it; AC4.R1 defines no migrator.

4. **Describe the work naturally.**
   > Add a dark mode to the dashboard. Keep it accessible and consistent with the current product.

   A request in plain language does **not** silently accept a Feature or close
   it. Agreement, current evidence, acceptance, and closure remain distinct;
   see the [Composed MVP contract](docs/ac0-consolidated-mvp.md).

5. **Optional: open the human dashboard.**

   ```text
   evospec ui
   ```

   The dashboard is local, loopback-only, read-only, and updates in realtime.

## 💬 Show Me EvoSpec
```text
You:      "Add a dark mode to the dashboard. Keep it accessible and consistent."
OpenCode: "I'll keep the work centered on that outcome as we investigate, build, and check it."
```

Start with the outcome; EvoSpec helps the conversation stay grounded. Human approval is still required for material agreements, protected test coverage and other gated decisions.

## ✨ What EvoSpec Helps With
- Keeping a product goal clear across long-running AI work.
- Giving handoffs a shared, understandable direction.
- Making changes easier to explain, review, and trust.
- Preserving project/work state across restarts.
- Showing current work, blockers, features, and progress in a human-readable dashboard.

## 🧬 How It Works
```text
Say what matters  →  Explore with context  →  Build with direction  →  Check the outcome
```

Core owns deterministic authority, lifecycle, recovery, and publication safety.
Agents provide attributable reasoning and use Core-owned operations instead of inventing project state.

Read the [EvoSpec Methodology](docs/methodology.md) for the deeper picture.

## Project Status

**Source/package version:** `0.6.0`, derived from [`.project-version`](.project-version).
No GitHub Release, portable archive, or PyPI distribution is claimed.

**Current focus — qualify the first portable release before experimental OlympusGate use.** AC7 Constitution and AC8 Project Adoption are integrated within their accepted scopes. AC9 operational Composed-only cutover and real self-dogfooding are `ACCEPTED_SCOPED` ([final review](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7454518714)); the canonical Adoption began at revision 1, and the first real Feature, Align Composed Command Contract, closed at revision 14. The owner-reported final local checks preserve the Constitution, eight archived originals, eight mappings, three open Knowledge Gaps, and all seventeen managed resources. Core-managed records and local authority are outside the release candidate.

The integrated baseline includes [PR #99](https://github.com/Edulynch/OpenCode-EvoSpec/pull/99) (native confirmation correction), [PR #101](https://github.com/Edulynch/OpenCode-EvoSpec/pull/101) (Spec Kit retirement), [PR #100](https://github.com/Edulynch/OpenCode-EvoSpec/pull/100) (roadmap reconciliation), and [PR #102](https://github.com/Edulynch/OpenCode-EvoSpec/pull/102) (local resource reconciliation). The [postmerge CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/47599525757) succeeded at `c676429b187cfdce328e646233b8a545090d78a9`, the base of this documentation update, not a new release qualification.

Operator evidence establishes [native discovery and read-only status](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7450660233) (fourteen current commands, no retired EvoSpec or Spec Kit commands) and [normal fresh-session continuity](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7451074093) without replay. The [closed Feature](https://github.com/Edulynch/OpenCode-EvoSpec/issues/96#issuecomment-7454332428) had one completed Task, one implementation attempt, three accepted review reports, and separate acceptance and closure. These scoped observations do not establish full native E2E, interactive ASK, or interrupted-publication/admission recovery. Composed is the sole supported workflow; historical evidence, supported older Composed formats, explicit upgrade and fail-closed guards are retained. Operational Zero Legacy Code acceptance is not a claim of universal dead-code elimination.

[#69](https://github.com/Edulynch/OpenCode-EvoSpec/issues/69) owns final release readiness: `G5=BLOCKED`, `G6=NOT_QUALIFIED`, `G7/G8=DEFERRED_PUBLICATION`, and `RELEASE_GO=NO`. Release approval and experimental OlympusGate use remain separate decisions. [#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68) owns remaining native UX and evaluation evidence; measured comparison remains on hold and residual efficiency work is parked without a demonstrated improvement.

See the [roadmap](ROADMAP.md#current-focus) for work priorities, [project context #72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72) for the current execution queue, and [release readiness](docs/release-readiness.md) for the planned Windows/Linux x86_64 assets, exact-candidate qualification and publication gates. Historical records below do not authorize new work.

**Earlier master history (before the selected AC4.R1 retirement):**

- **E0/E1:** owner-approved V2 methodology and durable, human-accepted Feature → Slice → Task/checkpoint, with read-only recovery across sessions ([E1 PR #3](https://github.com/Edulynch/OpenCode-EvoSpec/pull/3), [Task progress PR #6](https://github.com/Edulynch/OpenCode-EvoSpec/pull/6)). E0's proposed unprefixed UX commands are not necessarily installed commands.
- **R3-A/B:** deterministic criterion receipts and separately permissioned objective Slice outcome acceptance ([PR #14](https://github.com/Edulynch/OpenCode-EvoSpec/pull/14), [PR #16](https://github.com/Edulynch/OpenCode-EvoSpec/pull/16)).
- **R4-A/B:** read-only acceptance indexes for active and multiple Slices ([PR #19](https://github.com/Edulynch/OpenCode-EvoSpec/pull/19), [PR #21](https://github.com/Edulynch/OpenCode-EvoSpec/pull/21)).
- **R5-A/B/C:** a separately accepted next Slice, multi-Slice continuation and independent second-Slice test/outcome evidence ([PR #23](https://github.com/Edulynch/OpenCode-EvoSpec/pull/23), [PR #25](https://github.com/Edulynch/OpenCode-EvoSpec/pull/25), [PR #27](https://github.com/Edulynch/OpenCode-EvoSpec/pull/27)).
- **R6-A/B:** explicit human-confirmed Feature completion (schema 18) and human-authorized reopening cycles (schema 19), without implicitly promoting an accepted Slice into a finished Feature ([PR #29](https://github.com/Edulynch/OpenCode-EvoSpec/pull/29), [PR #31](https://github.com/Edulynch/OpenCode-EvoSpec/pull/31)).

**Historical native evidence, separate from CI:** R3-B criterion and outcome
testing through Windows OpenCode v2.3.2 ([T2 #36](https://github.com/Edulynch/OpenCode-EvoSpec/issues/36));
a second Slice with independent coverage, receipts and idempotent acceptance
([T3 #37](https://github.com/Edulynch/OpenCode-EvoSpec/issues/37)); and normal
recovery across two independent, read-only OpenCode sessions
([T4 #38](https://github.com/Edulynch/OpenCode-EvoSpec/issues/38)). These
historical tests do not qualify the complete current Composed-only workflow
or its native host behavior. See the [OpenCode integration](docs/opencode.md) for the
current boundary.

**Historical gate distinctions (pre-AC4.R1):** Task progress `REPORTED_UNVERIFIED` is not a criterion `VERIFIED`; a Slice outcome `CURRENT` is not a terminal Slice or completed Feature. Windows **physical power-loss durability remains NOT TESTED**, cross-computer synchronization is out of scope, and the local evidence/permission model is not cryptographic same-user attestation or an OS sandbox. The earlier **T5 documentation and T6 release assessment** are historical tracking. Historical installed-artifact and bundle evidence is recorded separately in [release readiness](docs/release-readiness.md); it does not qualify this candidate. No tag or release is authorized by test results.

The historical **v0.6.0 Autonomy Pass** remains paused in [ROADMAP.md](ROADMAP.md); it is not the scope of this first-release candidate.

## ⌨️ Optional Composed Commands
Natural language is the default. Use one of the installed Composed commands when you want a direct control point:

```text
/evospec.specify
/evospec.status
/evospec.implement
```

Useful CLI commands include:

```text
evospec status
evospec ui
```

See [OpenCode integration](docs/opencode.md) and the [Standalone CLI guide](docs/standalone-cli.md).

## Update

Update the source checkout and reinstall the package:

```sh
cd OpenCode-EvoSpec
git pull
python -m pip install .
```

For a portable runtime, verify and [replace the whole bundle manually](docs/standalone-cli.md#native-distribution).
Then use the intended runtime to refresh the integration in your project:

```text
cd <your-project>
evospec integrate --refresh
```

## 🗑️ Remove EvoSpec from a project
Remove EvoSpec's OpenCode integration from the project without disturbing unrelated setup:

```text
cd <your-project>
evospec integrate opencode --remove
```

This does not remove the runtime. See [manual runtime removal](docs/standalone-cli.md#native-distribution).

## 🧩 Already using another SDD tool?
Bring EvoSpec into an existing specification-driven workflow without erasing its history.
Detected existing SDD context is preserved and never silently replaced.

## 📚 Documentation
- [Roadmap](ROADMAP.md)
- [Release readiness](docs/release-readiness.md)
- [AC4.R1 legacy retirement decision](docs/ac4-r1-legacy-retirement.md)
- [Composed MVP contract](docs/ac0-consolidated-mvp.md)
- [OpenCode integration](docs/opencode.md)
- [EvoSpec Methodology](docs/methodology.md)
- [E0 V2 contract review and validation](docs/e0-v2-validation.md)
- [Standalone CLI](docs/standalone-cli.md)

## 🛠️ Development
For contributors working from a source checkout: Python 3.11+ is required.

```text
python -m pip install .
```

### Roadmap discipline

For this repository:

- every completed major task or feature updates `ROADMAP.md`;
- milestone changes also update the **Project Status** section above;
- validated major work should be integrated back to `master` so the default branch reflects current project truth.

## ❤️ License
EvoSpec is available under the [MIT License](LICENSE).
