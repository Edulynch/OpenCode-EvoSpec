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

The [published v0.6.0 release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.6.0)
has portable archives for Windows and Linux x86_64. The v0.7.0 `uv` distribution
candidate is not published.

1. **Install the runtime.**

   [Verify and unpack the published v0.6.0 archive](docs/standalone-cli.md#manual-archive-installation),
   or [install from a trusted source checkout](docs/standalone-cli.md#install-from-source).
   Once v0.7.0 is published, use
   [the verified GitHub Release wheel with uv](docs/standalone-cli.md#uv-distribution).

2. **Connect your project once.**

   After runtime setup, confirm `evospec --version` in the shell you intend
   to use. If the short command is unavailable or resolves to another runtime,
   use the intended executable by full path.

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
- Showing current work, blockers, and progress through Composed status.

## 🧬 How It Works
```text
Say what matters  →  Explore with context  →  Build with direction  →  Check the outcome
```

Core owns deterministic authority, lifecycle, recovery, and publication safety.
Agents provide attributable reasoning and use Core-owned operations instead of inventing project state.

Read the [EvoSpec Methodology](docs/methodology.md) for the deeper picture.

## Project Status

**Published portable release:** `v0.6.0`. **Unpublished uv candidate:**
`v0.7.0`, derived from [`.project-version`](.project-version). No PyPI
distribution is claimed.

Composed is the sole supported workflow. See [release readiness](docs/release-readiness.md)
for exact-candidate qualification and publication gates. The [roadmap](ROADMAP.md)
summarizes project state; [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72)
owns the work queue and priorities.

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
evospec doctor
```

Doctor finds the nearest project from a nested directory. To check a specific
project, use `evospec --project <root> doctor`; outside a project the result is
runtime-only. For Python criteria, [activate the project's test environment](docs/opencode.md#python-criterion-checks)
before starting OpenCode.

See [OpenCode integration](docs/opencode.md) and the [Standalone CLI guide](docs/standalone-cli.md).

## Update

EvoSpec does not update itself. For a uv-installed release, choose and verify
the [newer versioned GitHub Release wheel](docs/standalone-cli.md#update-or-uninstall),
then give that explicit source to `uv tool install`. A plain `uv tool upgrade evospec`
does not switch a pinned wheel URL. If you use the v0.6.0 ZIP, follow the
[portable transition instructions](docs/standalone-cli.md#switch-from-v060).

Confirm `evospec --version` selects the intended runtime (or use its full path)
before explicitly refreshing each project you want to move.

```text
cd <your-project>
evospec integrate --refresh
```

Use `evospec integrate list` to see your explicitly enrolled project directories.
To preview a refresh across those directories, use the intended runtime with
`evospec integrate update --dry-run`. See [project refresh and worktrees](docs/opencode.md#refresh-enrolled-projects).

## 🗑️ Remove EvoSpec from a project
Remove EvoSpec's OpenCode integration from the project without disturbing unrelated setup:

```text
cd <your-project>
evospec integrate opencode --remove
```

This does not remove the runtime or workflow authority. See
[runtime removal](docs/standalone-cli.md#update-or-uninstall).

## 🧩 Already using another SDD tool?
Bring EvoSpec into an existing specification-driven workflow without erasing its history.
Detected existing SDD context is preserved and never silently replaced.
See [adopt an existing project](docs/opencode.md#adopt-an-existing-project).

## 📚 Documentation
- [EvoSpec Methodology](docs/methodology.md)
- [OpenCode integration](docs/opencode.md)
- [Standalone CLI](docs/standalone-cli.md)
- [Architecture](docs/architecture.md)
- [Agent protocol](docs/agent-protocol.md)
- [Release readiness](docs/release-readiness.md)

## 🛠️ Development
For contributors working from a source checkout: Python 3.11+ is required.

```text
python -m pip install .
```

Follow the [repository development instructions](AGENTS.md).

## ❤️ License
EvoSpec is available under the [MIT License](LICENSE).
