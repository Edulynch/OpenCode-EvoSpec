<div align="center">

# 🧬 EvoSpec

**Your intent. Your decisions. Your project. AI that can pick up where you left off.**

New session ≠ start from zero.

[![Latest release](https://img.shields.io/github/v/release/Edulynch/OpenCode-EvoSpec?style=flat-square)](https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest) [![CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/Edulynch/OpenCode-EvoSpec/actions/workflows/ci.yml) [![Windows and Linux](https://img.shields.io/badge/uv-Windows%20%26%20Linux-2563eb?style=flat-square)](docs/release-readiness.md) [![MIT](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)](LICENSE)

**[🎯 Try it](#your-first-task) · [⚡ Install](#fast-install) · [🧠 How it works](#how-it-works) · [🧭 Commands](#opencode-commands) · [🛠️ CLI](#evospec-cli) · [📚 Guides](#-documentation)**

</div>

<a id="your-first-task"></a>

## 🎯 Your First Task

After [installing EvoSpec](#fast-install) and connecting your project, open OpenCode.

**1. 🧭 Set the project direction.** Use `/evospec.constitution` with a request to create the Project Constitution:

> Define the project's purpose, development principles and important constraints.

Review and approve the proposed terms. This initializes a fresh project without creating a Feature. You normally do this once, then revisit it only when the project's rules change.

**2. 🎯 Define what to build.** Use `/evospec.specify` and describe the outcome:

> 📱 **Build:** Create a habit tracker with local storage and a simple daily check-in screen.

> ✨ **Improve:** Add dark mode to the dashboard. Keep it accessible and consistent with the current design.

**3. 🚀 Start the work.** Use `/evospec.implement` when you are ready to authorize the agreed work. Ask for updates in plain language; use `/evospec.status` whenever you need a clear progress report.

**4. ✅ Review and close.** Review the outcome and its evidence, then explicitly request `/evospec.close` when the agreed Feature is ready.

Already have an agreed Feature? Use `/evospec.resume` when you want to recover existing work instead of defining a new one.

EvoSpec keeps the agreed outcome, decisions and progress with your project. OpenCode and its agents do the work; you stay in control of the scope and permissions.

## ⚡ Fast Install

<a id="fast-install"></a>

**Requirements:** [uv](https://docs.astral.sh/uv/getting-started/installation/) and OpenCode V2. EvoSpec uses Python 3.11+ internally; uv can manage the interpreter. The v0.7.0 package lifecycle is qualified on hosted Windows and Linux.

**1. Download and verify.** Get the [v0.7.0 wheel](https://github.com/Edulynch/OpenCode-EvoSpec/releases/download/v0.7.0/evospec-0.7.0-py3-none-any.whl) and [SHA256SUMS](https://github.com/Edulynch/OpenCode-EvoSpec/releases/download/v0.7.0/SHA256SUMS) from the same release. In the download directory, compute the wheel's digest.

**Windows (PowerShell):**

```powershell
Get-FileHash -Algorithm SHA256 ./evospec-0.7.0-py3-none-any.whl
```

**Linux:**

```sh
sha256sum evospec-0.7.0-py3-none-any.whl
```

Compare with the wheel's exact entry in `SHA256SUMS`. Stop if the digest is missing, ambiguous or different.

**2. Install as your ordinary user (both platforms):**

```sh
uv tool install --no-index --python 3.11 ./evospec-0.7.0-py3-none-any.whl
```

✅ Open a fresh terminal and run:

```text
evospec version
evospec doctor
```

The version should be 0.7.0. If the command is missing, use `uv tool update-shell` and open a fresh terminal. If another installation takes precedence, resolve it before integrating; never force an unrelated launcher overwrite. [Installation and troubleshooting →](docs/standalone-cli.md#uv-distribution)

**3. Connect your project.** From its root:

```text
evospec integrate opencode
```

Open or reload OpenCode in an idle session. Installing the CLI does not change your projects; integration is explicit.

🔄 **Coming from v0.6.0?** [Switch safely from a portable installation →](docs/standalone-cli.md#switch-from-v060)

## 🧠 Why EvoSpec?

| | What you get |
| --- | --- |
| 🎯 **Clear outcomes** | Keep the work tied to what you actually asked for. |
| 🧭 **Shared decisions** | Capture the choices and constraints that matter. |
| 🔄 **Continuity** | Resume after an interruption or handoff with project-owned context. |
| 🧪 **Evidence** | Keep observed checks connected to the agreed acceptance criteria. |
| 🪶 **Less ceremony** | Use only the structure your task needs; small changes need not become big specifications. |

<a id="how-it-works"></a>

## 🔄 How It Works

```text
Describe the goal → Agree on scope → Build → Verify → Resume or close
```

🧠 EvoSpec records Features, decisions, Tasks and evidence through its Core and managed project documents. OpenCode provides the reasoning and execution. Agreement, execution permissions, evidence and closure remain distinct.

[Learn the methodology →](docs/methodology.md)

<a id="opencode-commands"></a>

## 🧭 OpenCode Commands

Use these commands when you need a direct control point. You do not need to run every command in sequence: describe your intent naturally and let the agent handle the detailed workflow.

### 🧭 Initialize a project

| Command | When to use it |
| --- | --- |
| `/evospec.constitution` | Create and approve the project's guiding rules, or consult and amend existing rules. |
| `/evospec.adopt` | Bring an existing, not yet initialized project into EvoSpec while preserving its original records. |

Choose adoption first if you need to bring existing project history into a fresh EvoSpec root. Constitution-first is the recommended path for a new project, not a mandatory prerequisite for every Feature. [Project Constitution →](docs/opencode.md#project-constitution) · [Adoption →](docs/opencode.md#adopt-an-existing-project)

### 🎯 Build a Feature

| Order | Command | When to use it |
| --- | --- | --- |
| 1 | `/evospec.specify` | Define the outcome, scope and acceptance criteria. |
| 2 | `/evospec.implement` | Request implementation of the agreed work. |
| 3 | `/evospec.close` | Explicitly request closure after reviewing the outcome and evidence. |

### 🔄 Manage ongoing work

| Command | When to use it |
| --- | --- |
| `/evospec.status` | Check progress, evidence and blockers without changing anything. |
| `/evospec.use` | Choose which existing Feature to work on. |
| `/evospec.change` | Request a correction or a change to the agreed scope. |
| `/evospec.pause` | Record an intentional pause or detour. |
| `/evospec.resume` | Recover agreed work explicitly and continue within its existing scope. |

🤖 **Let the agent handle the details.** Clarification, planning, Task management and criterion checks are normally part of the agent's workflow. You can request them in natural language; there is no need to memorize additional commands or manually drive each internal step.

[Complete command reference →](docs/opencode.md#current-composed-integration)

<a id="evospec-cli"></a>

## 🛠️ EvoSpec CLI

| Command | What it does |
| --- | --- |
| `evospec --help` | View available commands. |
| `evospec version` | Show the installed version. |
| `evospec doctor` | Check runtime and project integration without writing. |
| `evospec status` | Read current project status. |
| `evospec integrate opencode` | Connect the current project to OpenCode. |
| `evospec integrate --refresh` | Refresh its existing integration. |
| `evospec integrate list` | List explicitly enrolled projects. |
| `evospec update` | Show runtime update instructions. |

[CLI reference →](docs/standalone-cli.md)

## 🔄 Update

Choose and verify the newer wheel from [GitHub Releases](https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest), then install it with `uv tool install --no-index` using the verified local file. EvoSpec's `update` and `upgrade` commands print guidance; they do not replace the runtime. A fixed wheel source does not automatically follow new releases.

Refresh each project explicitly after verifying the new version:

```text
evospec integrate --refresh
```

[Update and batch refresh guide →](docs/standalone-cli.md#update-or-uninstall) · [Refresh enrolled projects →](docs/opencode.md#refresh-enrolled-projects)

## 🗑️ Uninstall

To disconnect a project, run from its root:

```text
evospec integrate opencode --remove
```

Once your projects are disconnected or bound to another working runtime:

```text
uv tool uninstall evospec
```

Only owned integration resources are removed by the project command. Specifications, workflow authority and unrelated user files are preserved. [Removal details →](docs/standalone-cli.md#update-or-uninstall)

## 📚 Documentation

| | Start here |
| --- | --- |
| ⚡ **Install / update / remove** | [Runtime setup and CLI](docs/standalone-cli.md) |
| 🎯 **Use EvoSpec** | [OpenCode workflow and commands](docs/opencode.md) · [Methodology](docs/methodology.md) |
| 🧩 **Architecture** | [Core and persistence](docs/architecture.md) · [Agent protocol](docs/agent-protocol.md) |
| 🛡️ **Security** | [Report a security issue](SECURITY.md) |
| 🧑‍💻 **Contribute** | [Repository instructions](AGENTS.md) · [Roadmap](ROADMAP.md) |
| 📦 **Releases** | [Latest stable release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest) · [Changelog](CHANGELOG.md) · [Release evidence](docs/release-readiness.md) |

## ⚖️ Use and Responsibility

EvoSpec is a local specification and continuity framework, not a sandbox or an agent orchestrator. OpenCode and its permissions govern what agents can execute. Review material decisions and relevant evidence before accepting work.

The published uv distribution is qualified on hosted Windows and Linux. Full model-driven OpenCode end-to-end execution is not yet qualified. [Qualification boundaries →](docs/release-readiness.md#product-and-platform-qualification-boundaries)

EvoSpec is provided under the [MIT License](LICENSE), without warranty.
