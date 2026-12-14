<div align="center">

# 🧬 EvoSpec

**Your intent. Your decisions. Your project. AI that can pick up where you left off.**

New session ≠ start from zero.

[![Latest release](https://img.shields.io/github/v/release/Edulynch/OpenCode-EvoSpec?style=flat-square)](https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest) [![CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/Edulynch/OpenCode-EvoSpec/actions/workflows/ci.yml) [![Windows and Linux](https://img.shields.io/badge/uv-Windows%20%26%20Linux-2563eb?style=flat-square)](docs/release-readiness.md) [![MIT](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)](LICENSE)

**[🎯 Try it](#your-first-task) · [⚡ Install](#fast-install) · [🧠 How it works](#how-it-works) · [🧭 Commands](#opencode-commands) · [🛠️ CLI](#evospec-cli) · [📚 Guides](#-documentation)**

</div>

<a id="your-first-task"></a>

## 🎯 Your First Task

This guide describes **v0.9.0**. [Install the wheel](#fast-install) once the stable release is available, or try the [isolated source trial](docs/opencode.md#try-the-source-candidate). Still on v0.8.0? Use the [v0.8.0 guide](https://github.com/Edulynch/OpenCode-EvoSpec/tree/v0.8.0).

🧭 **Optional project direction.** Use `/evospec.constitution` for product vision and principles and `/evospec.stack` to consult agreed technology choices in an optional, human-editable `specs/stack.md`. Describe changes in plain language. For an existing project, `/evospec.adopt` brings forward history without replacing originals.

🎯 **Specify.** Describe the behavior with `/evospec.specify`; checks, plan, and Tasks can wait:

> 📱 **Build:** Create a habit tracker with local storage and a simple daily check-in screen.

> ✨ **Improve:** Add dark mode to the dashboard. Keep it accessible and consistent with the current design.

🚀 **Implement.** Ask to implement the agreed work or use `/evospec.implement`. EvoSpec prepares what's missing, and the agent implements and verifies within scope and host permissions.

✅ **Complete.** Run `/evospec.complete` yourself, without arguments, for the selected Feature when its evidence is ready. The command checks recorded evidence; it does not run tests or rely on chat to complete work.

Already have an agreed Feature? Use `/evospec.implement` to continue it instead of creating a new one:

> 🔄 **Continue:** Pick up the agreed work from the previous session.

There is no separate Resume command. If implementation was already reported,
Implement can run the pending check without repeating the work. If you only
want to see what remains, use `/evospec.status`.

Want to exercise existing behavior without changing it? Use `/evospec.test`
or ask in chat. For changed requirements, evolve the same Feature with
`/evospec.change`; prior completion stays in history.

EvoSpec keeps the agreed outcome, decisions and progress with your project. OpenCode and its agents do the work; you stay in control of the scope and permissions.

## ⚡ Fast Install

<a id="fast-install"></a>

**Requirements:** [uv](https://docs.astral.sh/uv/getting-started/installation/) and OpenCode V2. EvoSpec uses Python 3.11+ internally; uv can manage the interpreter.

**1. Download and verify.** Once the [stable v0.9.0 release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.9.0) is publicly available, download `evospec-0.9.0-py3-none-any.whl` and `SHA256SUMS` from that release. If it is not available, use the [v0.8.0 guide](https://github.com/Edulynch/OpenCode-EvoSpec/tree/v0.8.0) for the previous release. In the download directory, compute the wheel's digest.

**Windows (PowerShell):**

```powershell
Get-FileHash -Algorithm SHA256 ./evospec-0.9.0-py3-none-any.whl
```

**Linux:**

```sh
sha256sum evospec-0.9.0-py3-none-any.whl
```

Compare with the wheel's exact entry in `SHA256SUMS`. Stop if the digest is missing, ambiguous or different.

**2. Install as your ordinary user (both platforms):**

```sh
uv tool install --no-index --python 3.11 ./evospec-0.9.0-py3-none-any.whl
```

✅ Open a fresh terminal and run:

```text
evospec version
evospec doctor
```

The version should be 0.9.0. If the command is missing, use `uv tool update-shell` and open a fresh terminal. If another installation takes precedence, resolve it before integrating; never force an unrelated launcher overwrite. [Installation and troubleshooting →](docs/standalone-cli.md#uv-distribution)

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
Specify → Implement and verify → Complete
```

🧠 You own the Constitution, optional Technology Stack, and Living Feature Markdown. Add Increments and Tasks only where planning helps. When the outcome changes, evolve the same Feature without losing its accepted history. Checking a box, permission to act, observed verification, and explicit closure are different things.

[Learn the methodology →](docs/methodology.md)

<a id="opencode-commands"></a>

## 🧭 OpenCode Commands

Speak naturally or use a command when you want a direct control point. You do not need to run them all.

| When | Commands |
| --- | --- |
| 🧭 Set project direction or adopt history | `constitution`, `stack`, `adopt` |
| 🎯 Define, build and finish | `specify` → `implement` → `complete` |
| 🔍 Optional controls | `clarify`, `plan`, `review`, `test`, `converge` |
| 🔄 Manage ongoing work | `list`, `status`, `use`, `change` |

Prefix each with `/evospec.` in OpenCode. Complete is always an explicit command.

[All 15 commands and their behavior →](docs/opencode.md#current-composed-integration)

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

Once the new stable release is available, [verify its wheel](#fast-install) and install the local copy. For v0.9.0:

```sh
uv tool install --no-index --python 3.11 ./evospec-0.9.0-py3-none-any.whl
evospec version
```

EvoSpec's `update` and `upgrade` commands print guidance; they do not replace the runtime. A fixed wheel source does not automatically follow new releases. After verifying the new version, refresh from the root of each integrated project:

```text
evospec integrate --refresh
```

Refresh does not move technology choices out of a v0.8.0 Constitution. [Consult and separate them explicitly →](docs/opencode.md#technology-stack)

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

Hosted Windows/Linux distribution evidence is specific to the tested release revision. It does not qualify full model-driven OpenCode end-to-end execution. [Qualification boundaries →](docs/release-readiness.md#product-and-platform-qualification-boundaries)

EvoSpec is provided under the [MIT License](LICENSE), without warranty.
