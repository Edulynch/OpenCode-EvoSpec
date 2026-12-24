<div align="center">

# 🧬 EvoSpec

<img src="docs/assets/evospec-cover.png" alt="EvoSpec — an open book and a glowing DNA helix" width="100%">

**Your intent. Your decisions. Your project. AI that can pick up where you left off.**

🌐 **English · [Español](README.ES.md)**

[![Latest release](https://img.shields.io/github/v/release/Edulynch/OpenCode-EvoSpec?style=flat-square)](https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest) [![Windows qualified](https://img.shields.io/badge/Windows-qualified-2563eb?style=flat-square)](docs/release-readiness.md#platform-checks) [![Linux (WSL 2)](https://img.shields.io/badge/Linux-WSL%202-2563eb?style=flat-square)](docs/release-readiness.md#platform-checks) [![OpenCode v2.6.7](https://img.shields.io/badge/OpenCode-v2.6.7-2563eb?style=flat-square)](https://github.com/anomalyco/opencode/releases/tag/v2.6.7) [![MIT](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)](LICENSE)

**[⚡ Install](#fast-install) · [🎯 First Feature](#your-first-task) · [🔄 Resume](#resume) ·
[🧭 OpenCode](#opencode-commands) · [🧩 Codex CLI](#codex) · [🛠️ CLI](#evospec-cli) ·
[🩺 Help](#help) · [📚 Docs](#guides)**

</div>

EvoSpec keeps requirements, decisions and progress in your project. When you return, you can see
what changed, which checks passed and what still needs your approval.

<a id="fast-install"></a>

## ⚡ Install or update

📦 **You’ll need** [uv](https://docs.astral.sh/uv/getting-started/installation/), Git, Python 3.11+
and your preferred client, OpenCode V2 or Codex CLI.

**1. Install the CLI** in your terminal. For a specific release, replace `v0.20.0` with its
[published tag][releases] (`vX.Y.Z`).

```sh
uv tool install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@v0.20.0
```

**2. Connect your project.** For [Codex CLI](#codex), choose Direct or MCP. For OpenCode,
run these commands at the project root.

```sh
evospec version
evospec integrate opencode
evospec doctor
```

✅ Look for `Readiness: READY`, then open or reload OpenCode in that folder.

> 🔄 **Already using EvoSpec?** Run `evospec update` to check for a newer release. For a Git install,
> close running EvoSpec processes and run the exact `uv tool install` command it prints.
> Check `evospec version`, then run `evospec integrate update` to refresh all indexed projects.
> [Updating a wheel or a single project →](docs/standalone-cli.md#update-or-uninstall)

<a id="your-first-task"></a>

## 🎯 Your first Feature

A **Feature** is a change you want to make, with criteria you can check. Try this in OpenCode.

```text
/evospec.specify Build a habit tracker. Keep today's check-in visible after I reopen the app offline.
```

| Step | In OpenCode | What to look for |
| --- | --- | --- |
| 🛠️ Build | `/evospec.implement` | The agent implements the agreed change and runs checks. |
| 🔎 Review | `/evospec.review` | Can you still see the check-in after reopening the app offline? |
| ✅ Accept | `/evospec.complete` | Run this yourself, without arguments, when you accept the result. |

💬 If a decision comes up, answer in chat. You can review several choices together.
Only you close the selected Feature, once the evidence and OpenCode permissions allow it.

📂 **Existing project?** Start with `/evospec.adopt` to review existing work and agree on what to keep.
You can define a product vision and choose technologies independently. Both are optional.

<a id="resume"></a>

## 🔄 Resume in a new session

Open the same project. Run `/evospec.list` to find the Feature code, then select it and check progress.
Replace `001` with the code from your list.

```text
/evospec.use 001
/evospec.status
```

💡 If the screen works but the offline check is still pending, run `/evospec.implement` to continue.
EvoSpec can reuse earlier checks when their results still apply to the agreed work.

<a id="how-it-works"></a>

## 🧠 Where does EvoSpec keep my work?

| Open this file | To find |
| --- | --- |
| 🗂️ `specs/README.md` | The index of Features and their folders. |
| 🎯 `spec.md` | The expected outcome and acceptance criteria. |
| 🗺️ `plan.md` | The delivery approach, if you created a plan. |
| 📋 `tasks.md` | Work completed and tasks still open. |

The last three files live in each Feature’s folder. Use `/evospec.status` for current evidence.
[Refresh existing Markdown →](docs/opencode.md#refreshing-composed-markdown)

<a id="opencode-commands"></a>

## 🧭 OpenCode commands

Start with `specify`, `implement` and `complete`. The other commands help when you need more detail.

### 🏗️ Project setup

| Command | When to use it |
| --- | --- |
| `/evospec.constitution` | Define or revise the product vision and principles. |
| `/evospec.stack` | Choose or change the technologies for your project. |
| `/evospec.adopt` | Start from existing code and project documents. |

### 🎯 Feature development

| Command | When to use it |
| --- | --- |
| `/evospec.specify` | Describe the outcome and acceptance criteria. |
| `/evospec.clarify` | Resolve an open question and record the decision. |
| `/evospec.plan` | Organize pending tasks and checks. |
| `/evospec.implement` | Build or resume the agreed work and verify it. |
| `/evospec.review` | Inspect requirements, progress and evidence without edits. |
| `/evospec.test` | Test existing behavior without editing the product or workflow. |
| `/evospec.converge` | Fix verified gaps within scope and check again. |
| `/evospec.complete` | Accept and close the selected Feature yourself. |
| `/evospec.policy` | Choose how the project records routine answers. |
| `/evospec.discontinue` | Record a cancellation or NO-GO without delivery. |

### 🔄 Continuity

| Command | When to use it |
| --- | --- |
| `/evospec.list` | List Features and their states. |
| `/evospec.use` | Check or change the selected Feature. |
| `/evospec.status` | See progress, evidence and blockers. |
| `/evospec.change` | Revise the agreed scope and preserve its history. |

[📖 All 17 commands →](docs/opencode.md#current-composed-integration)

<a id="codex"></a>

## 🧩 Codex CLI · experimental

🔄 Pick up a Feature you started in OpenCode. Both clients read the same decisions and tasks.
Report the result of any active task before switching clients.

🧭 **Choose one mode** and run its command at the project root.

| Mode | Command | Use |
| --- | --- | --- |
| 🧪 [Direct](docs/codex.md#direct) | `evospec integrate codex --direct` | Read and edit without MCP. |
| 🧩 MCP (default) | `evospec integrate codex` | Confirm decisions through supported forms. |

✅ Run `evospec doctor` and start a new session with `codex`. Try
`$evospec What is left on the current Feature?`

💬 [Clarify in chat](docs/codex.md#routine-answers) · Save working notes without a separate dialog.
Test evidence and human acceptance appear separately.

📌 Update both clients to the same EvoSpec version before recording decisions in Codex.
[Setup and update guide →](docs/codex.md)

🖐️ Direct leaves protected decisions pending by default. On Windows, you can try a
[one-click review](docs/codex.md#private-review) for a new Feature clarification.
[What works and what still needs validation →](docs/codex.md#coverage)

<a id="evospec-cli"></a>

## 🛠️ CLI commands

Run these in your terminal. Use the slash commands above inside OpenCode.

| Command | What it does |
| --- | --- |
| `evospec --help` | Show available commands. |
| `evospec version` | Show the installed version. |
| `evospec doctor` | Check project readiness without making changes. |
| `evospec review 005` | [Review reports and confirm closure locally](docs/standalone-cli.md#terminal-review) (master). |
| `evospec status` | Read current project status. |
| `evospec integrate opencode` | Connect this project to OpenCode. |
| `evospec integrate codex` | Connect Codex over MCP. Add `--direct` for the experimental CLI mode. |
| `evospec integrate --refresh` | Refresh this project’s connected hosts. |
| `evospec integrate list` | List indexed projects. |
| `evospec integrate update` | Refresh integrations across indexed projects. |
| `evospec update` | Check for a newer version and print installation steps. |

## 🔌 Project compatibility

| Project | How it works with EvoSpec |
| --- | --- |
| [🖥️ OpenCode V2][oc] | Runs the commands and controls permissions, models and providers. |
| [🧩 Codex][cx] | Uses the project skill and reaches the same Core through MCP or Direct. |
| [🏛️ Olympus Agents][oa] | A compatible client can skip EvoSpec lookups for independent research. |

💡 **Using Kael and Veyra?** A client must send metadata when a delegated task needs no workflow access.
OpenCode 2.5.1’s built-in delegation sends only text. [Integration details →][delegation]

<a id="help"></a>

## 🩺 Help and troubleshooting

| What happened? | Try this |
| --- | --- |
| Terminal can’t find `evospec` | Add the folder from `uv tool dir --bin` to your PATH. Reopen the terminal. |
| Commands are missing | Run `evospec doctor` in the project root and reload OpenCode. |
| Integration conflict | Run `evospec integrate opencode --dry-run` and review the files before retrying. |
| No Feature selected | Run `/evospec.list` and select a code with `/evospec.use`. |

[🩺 OpenCode troubleshooting →](docs/opencode.md#troubleshooting)

## 🗑️ Uninstall

Run `evospec integrate opencode --remove` or `evospec integrate codex --remove` for each connected host.
Your specs stay in place.
Once all projects are disconnected or use another working installation, run `uv tool uninstall evospec`.

<a id="guides"></a>

## 📚 Documentation

- ⚡ [CLI and wheel installation](docs/standalone-cli.md#uv-distribution) · [CLI reference](docs/standalone-cli.md)
- 🎯 [OpenCode](docs/opencode.md) · [Methodology](docs/methodology.md) · [Technical decisions][decisions]
- 🧭 [Constitution](docs/opencode.md#project-constitution) · [Technology Stack](docs/opencode.md#technology-stack)
- 🧩 [Architecture](docs/architecture.md) · [Agent protocol](docs/agent-protocol.md)
- 🛡️ [Security](SECURITY.md) · [Contributing](AGENTS.md) · [Roadmap](ROADMAP.md)
- 📦 [Latest release][latest] · [Changelog](CHANGELOG.md) · [Release evidence](docs/release-readiness.md)

## ⚖️ Use and responsibility

Review the permissions you grant in your host and check the evidence before accepting work.
For a published wheel, verify the Windows and Linux results for that exact release.
Native workflows and Git installs have [separate checks][checks].

EvoSpec is provided under the [MIT License](LICENSE), without warranty.

[cx]: https://developers.openai.com/codex/
[oc]: https://github.com/anomalyco/opencode
[oa]: https://github.com/Edulynch/OpenCode-OlympusAgents
[delegation]: docs/opencode.md#continuity-in-delegated-turns
[decisions]: docs/opencode.md#transparent-technical-decisions
[checks]: docs/release-readiness.md#product-and-platform-qualification-boundaries
[latest]: https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest
[releases]: https://github.com/Edulynch/OpenCode-EvoSpec/releases
