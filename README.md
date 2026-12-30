<div align="center">

# 🧬 EvoSpec

<img src="docs/assets/evospec-cover.png" alt="EvoSpec — an open book and a glowing DNA helix" width="100%">

**Your intent. Your decisions. Your project. AI that can pick up where you left off.**

🌐 **English · [Español](README.ES.md)**

**[⚡ Setup](#fast-install) · [🎯 First Feature](#your-first-task) · [🔄 Resume](#resume) ·
[🧭 Actions](#actions) · [🩺 Help](#help) · [📚 Docs](#guides)**

</div>

EvoSpec keeps requirements, decisions and progress in your project. Open the same folder in
OpenCode or Codex to see which checks passed and which decisions still need you.

**Just fixing a typo?** Ask in ordinary chat. The explicit integrations leave the change untracked
by EvoSpec. Invoke an action when you want a Feature, a plan or a record of the work.

**[Stable maintenance and on-demand evolution](ROADMAP.md#current-focus).** We prioritize reproducible bugs,
security fixes and compatibility with Codex and OpenCode. We add features when real projects reveal a concrete need.

<a id="fast-install"></a>

## ⚡ Setup

Choose the instructions that match your build. You need [uv][uv], Git and Python 3.11 or newer.

- 📦 **v0.25.0.**
  New projects inherit `auto`. Run `evospec integrate --approval manual` to decide in person.
  Follow the [installation guide][source] for the explicit actions below.
  Check `evospec init --help` before connecting a project.
- **Previous v0.20.0 installations.** The [previous guide][stable] covers the retired
  OpenCode plugin, MCP and Direct.
- 🔁 **Already connected?** Read the [migration guide](docs/migration.md) before switching modes.

From an empty or existing project directory, choose OpenCode, Codex or both.

```sh
evospec init
evospec doctor
```

Look for `Readiness: READY`. Reload the host at the same root. Setup installs only the chosen
actions. It leaves project history alone and creates no Feature. To bring in existing work, ask
`/evospec.adopt` or `$evospec-adopt` to inspect specific files. Review the proposal.
Finish adoption before creating the first Feature. See [chat
decisions](docs/standalone-cli.md#chat-decisions).

<a id="your-first-task"></a>

## 🎯 First Feature

A Feature describes a change and how to check it. Try one of these requests in your host.

- 🖥️ **OpenCode** · `/evospec.specify Keep today's check-in after I reopen the app offline.`
- 🧩 **Codex** · `$evospec-specify Keep today's check-in after I reopen the app offline.`

Agree on the result. Ask for `plan` if you need a breakdown, then request `implement`.
Try reopening the app offline. Use `review` to compare what happened with the agreed checks.
A report can be ready for your review while the Feature is still open.

**Manual approval in chat.** Use `/evospec.review 001` or `$evospec-review 001` to inspect and select
reports. Confirm the displayed selection. To accept and close the active Feature, invoke
`/evospec.complete` or `$evospec-complete` and confirm separately. Cancelling keeps prior approvals.
In [chat review](docs/standalone-cli.md#chat-review), you trust the agent to relay your answer.
Core cannot verify who replied. [Terminal review](docs/standalone-cli.md#terminal-review)
remains available for direct confirmation.

In development, `INDEPENDENT_ADVISOR` lets one thread finish with a fresh advisor for each action.
To require a separate session, run `evospec integrate --reviewer INDEPENDENT_SESSION`.
Add `--global` for the user default. [Review guide](docs/standalone-cli.md#independent-review).

**Automatic approval.** New projects use `auto`. An independent reviewer can approve eligible
reports, accept the Feature and close it. To decide yourself, run `evospec integrate --approval manual`
in the project or `evospec integrate --global --approval manual` for your account.
See [configuration and limits](docs/standalone-cli.md#delegation).

<a id="resume"></a>

## 🔄 Resume

- 📋 Find your code with `/evospec.list` or `$evospec-list`.
- 📍 Select it with `/evospec.use 001` or `$evospec-use 001`. Replace `001` with your code.
- 📊 Check `/evospec.status` or `$evospec-status`. Ask for a specific task or review page
  when the summary omits details. Documentation loads on demand.

Finish reporting a task in the session that began it before changing hosts. If work was interrupted,
inspect status first. Reconcile the checkpoint or pending publication before repeating any write.
After a permission denial, stop and request access to the same project.

<a id="how-it-works"></a>

The Feature index lives in `specs/README.md`. Each folder contains `spec.md`, `tasks.md` and,
when present, `plan.md`. Keep `.evospec/` with those documents. Never edit the ledger by hand.

<a id="opencode-commands"></a>
<a id="codex"></a>
<a id="actions"></a>

## 🧭 Actions

Choose the column for your host. The [OpenCode guide](docs/opencode.md) and
[Codex guide](docs/codex.md) explain setup and the limits of each mode.

| OpenCode | Codex | Purpose |
| --- | --- | --- |
| 🏛️ `/evospec.constitution` | `$evospec-constitution` | Read project rules or preview a revision. |
| 🧱 `/evospec.stack` | `$evospec-stack` | Read or propose technology choices. |
| 📥 `/evospec.adopt` | `$evospec-adopt` | Inspect selected sources and preview adoption. |
| 🎯 `/evospec.specify` | `$evospec-specify` | Define the outcome and checks. |
| 💬 `/evospec.clarify` | `$evospec-clarify` | Resolve questions and preview decisions. |
| 🗺️ `/evospec.plan` | `$evospec-plan` | Organize tasks and checks. |
| 🔐 `/evospec.delegation` | `$evospec-delegation` | Manage [delegation](docs/standalone-cli.md#delegation). |
| 🔎 `/evospec.review` | `$evospec-review` | Inspect evidence and approve selected reports. |
| 🛠️ `/evospec.implement` | `$evospec-implement` | Build and verify agreed work. |
| 🧪 `/evospec.test` | `$evospec-test` | Try existing behavior without recording evidence. |
| 🔧 `/evospec.converge` | `$evospec-converge` | Fix a demonstrated gap and retest. |
| ⚙️ `/evospec.policy` | `$evospec-policy` | Request a change to the working notes policy. |
| 🛑 `/evospec.discontinue` | `$evospec-discontinue` | [Cancel an unused correction](docs/migration.md#cancel). |
| ✅ `/evospec.complete` | `$evospec-complete` | Confirm acceptance and closure separately. |
| 📋 `/evospec.list` | `$evospec-list` | Find Features and their codes. |
| 📊 `/evospec.status` | `$evospec-status` | See progress, evidence and blockers. |
| 📍 `/evospec.use` | `$evospec-use` | Inspect or select a Feature for this session. |
| ✏️ `/evospec.change` | `$evospec-change` | Revise scope while preserving history. |

Both chats can apply project rules, technology choices, adoption, material clarifications,
notes policy and eligible cancellations. The CLI follows the effective approval mode.
Update all readers and refresh both integrations before writing new history. The [compatibility
matrix][matrix] separates
discovery, scripted CLI checks and live validation.

<a id="evospec-cli"></a>
<a id="help"></a>

## 🩺 Help

- 🔍 **Missing actions** · Run `evospec doctor` at the project root, then reload the host.
- 📖 **Syntax** · Try `evospec help implement` for intent or `evospec implement --help` for CLI flags.
- 🔄 **Outdated files** · Preview `evospec integrate --refresh --dry-run`. Preserve edits on conflict.
- 🧹 **Disconnect** · Follow [removal and rollback](docs/migration.md#rollback) to keep your history.

<a id="guides"></a>

## 📚 Documentation

- 🧭 [OpenCode](docs/opencode.md) · [Codex](docs/codex.md) · [Migration](docs/migration.md)
- 🛠️ [CLI reference](docs/standalone-cli.md) · [Updates](docs/standalone-cli.md#update-or-uninstall)
- 📐 [Methodology](docs/methodology.md) · [Architecture](docs/architecture.md) · [Protocol](docs/agent-protocol.md)
- 🛡️ [Security](SECURITY.md) · [Contributing](AGENTS.md) · [Roadmap](ROADMAP.md)
- 📦 [Latest release][latest] · [Changelog](CHANGELOG.md) · [Release evidence](docs/release-readiness.md)

Review host permissions and evidence before accepting work. EvoSpec uses the [MIT license](LICENSE)
and comes without warranty.

[uv]: https://docs.astral.sh/uv/getting-started/installation/
[stable]: https://github.com/Edulynch/OpenCode-EvoSpec/blob/v0.20.0/README.md
[source]: docs/standalone-cli.md#install-from-source
[matrix]: docs/migration.md#matrix
[latest]: https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest
