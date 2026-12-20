# 🧩 EvoSpec in Codex

🌐 **English · [Español](codex.ES.md)** · [Back to EvoSpec](../README.md#codex)

Use the same Feature in Codex and OpenCode. Both read one project ledger and the same Markdown.
Each host keeps its own session. Finish reporting any in-flight Task before switching hosts.

> 🧪 **Source preview.** The published `v0.18.1` lacks this adapter. Start in a disposable project.
> A Codex confirmation can add provenance older Core builds cannot read. Use the same new build
> for both hosts before recording decisions. Removing the adapter preserves those records.

## ⚡ Connect a project

Start in the root of a trusted Git project. Install [uv](https://docs.astral.sh/uv/) and Codex first.
Use a fresh sibling folder for the Python environment. Keep it while the project uses the integration.

**🪟 PowerShell**

```powershell
uv venv --python 3.11 ..\evospec-codex-venv
..\evospec-codex-venv\Scripts\Activate.ps1
uv pip install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@master
```

**🐧 Bash**

```sh
uv venv --python 3.11 ../evospec-codex-venv
. ../evospec-codex-venv/bin/activate
uv pip install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@master
```

## 🔌 Choose one mode

Use [Direct](#direct) for a project without MCP. For confirmation forms, follow the default setup below.

### 🧩 MCP · default

```sh
evospec integrate codex --dry-run
evospec integrate codex
evospec doctor
```

If OpenCode is already connected, review `evospec integrate --refresh --dry-run`, then run
`evospec integrate --refresh` from this environment. Reopen both hosts after refreshing.
To add OpenCode for the first time, run `evospec integrate opencode`.

Look for `Codex readiness: READY`. Start a new Codex thread at the project root.
Codex loads the project's MCP settings only after you trust the project.
[Skills](https://developers.openai.com/codex/skills/) · [MCP settings](https://developers.openai.com/codex/mcp/)

<a id="direct"></a>

### 🧪 Direct · experimental

Choose this mode for reads, plans, Task updates and review reports through the Codex shell.
Run these commands in the same environment you prepared above.

```sh
evospec integrate codex --direct --dry-run
evospec integrate codex --direct
evospec doctor
```

Look for `Codex readiness: READY (Direct, experimental)`. Start Codex at the project root with that
environment on `PATH`. The Codex shell must find the same `evospec`. Ask it to run
`evospec direct read list` to check the connection. An empty project returns revision 0.
If the thread has no selection, use the list to identify the Feature before continuing.

🔎 **Is OpenCode's skill list empty?** It can take a moment to load the project.
[Check the same server](opencode.md#skill-discovery) for the skill under `.opencode/skills/`.

🔒 **Can read but can't save?** Changing directories in the shell does not expand the thread's
[write permissions](https://developers.openai.com/codex/permissions/). On `WRITE_PERMISSION_DENIED`

1. Open the same project folder as a writable workspace in Codex, or grant access to just that folder.
   Keep the original project in place. Copying its ledger breaks the project binding.
2. Run `evospec direct read status` and check the Feature and revision. If the project is new or the
   thread has no selection, run `evospec direct read list`.
3. Continue from that revision. If status shows `RECOVERY_REQUIRED`, inspect the pending change and
   follow the recovery instructions before making another edit.

🖐️ **What stays pending?** Approving a proposal, accepting or rejecting a review, entering a test
result and closing a Feature require a trusted channel. Direct can show the proposal and record
ordinary progress. A chat reply or shell permission cannot confirm a decision. `CONFIRMATION_REQUIRED`
means the decision was neither saved nor queued. Reopen it in OpenCode or switch to MCP and review it there.

📖 **Previous decisions** · You can reopen a Feature clarification recorded by a local Direct experiment.
[Decision history](agent-protocol.md#direct-clarification-history) keeps the original confirmation method.
The experimental button is separate from the CLI. Older readers may reject the record.

### 🔁 Switch modes

Finish reporting any active Task. Run `evospec integrate codex --remove`, then follow the setup
for the mode you want and start a new thread. This preserves your work and the OpenCode integration.
Refresh keeps the chosen mode. Direct leaves `.codex/config.toml` and hooks untouched.

## 🎯 Try it

```text
$evospec Show the current Feature, open Tasks and pending decisions.
```

In a new project, try `$evospec Define a report export and a review criterion for its README.`
Ask for implementation separately. When you return, ask what changed and which checks are missing.

### 🧩 MCP tools

| Tool | What happens |
| --- | --- |
| 🔎 `read` | Reads status, reviews, check targets and proposed decisions. |
| ✍️ `write` | Sends a change at the current revision. A stale write stops for a fresh read. |
| 🖐️ `decide` | Asks for confirmation of the exact proposal. Declining leaves it pending. |

Reviewing a report and accepting the whole Feature require separate confirmations.
The server can check a file or collect a review report. For Python or Node tests you can enter an
exit code and output digest in a form. EvoSpec labels that evidence as forwarded and unattested.
The adapter never runs your shell or records OpenCode shell observations.

## 🧹 Refresh or disconnect

- 🔄 After moving the project or updating the environment, inspect `evospec integrate --refresh --dry-run`
  and apply with `evospec integrate --refresh`. The binding includes machine-specific paths.
- 🛡️ Both modes own `.agents/skills/evospec/SKILL.md`. Only MCP adds a marked block to `.codex/config.toml`.
  Keep the generated binding local. Review conflicts manually. Existing settings outside the block stay intact.
- 🗑️ Run `evospec integrate codex --remove` in the project before deleting the environment.
  If OpenCode uses it too, keep the environment until you refresh or disconnect that host.
- 🩺 If the tools are missing, check trust, restart at the exact root and run `evospec doctor`.
  If Direct reports `INVALID_SESSION`, use a Codex shell that supplies the thread ID. Never set it by hand.
  If it reports `INVALID_PROJECT`, check the mode, CLI path and root before refreshing.

<a id="coverage"></a>

## 🧪 Coverage

On Windows, the CLI and Desktop engines discovered both skills in separate test sessions.
The [repeatable test](../tests/codex_native_smoke.py) checks shared work with simulated form responses
and a simulated handoff of the thread ID to Direct. It starts zero model turns.
The graphical client, actual user approvals and live agent behavior fall outside this check.
See [release readiness](release-readiness.md#codex-preview) and [the tool contract](agent-protocol.md#codex-mcp).
