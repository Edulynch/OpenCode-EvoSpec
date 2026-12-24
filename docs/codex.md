# 🧩 EvoSpec in Codex

🌐 **English · [Español](codex.ES.md)** · [Back to EvoSpec](../README.md#codex)

Use the same Feature in Codex and OpenCode. Both read one project ledger and the same Markdown.
Each host keeps its own session. Finish reporting any in-flight Task before switching hosts.

> 🧪 **Experimental adapter since v0.19.0.** Older Core builds can reject confirmations from Codex.
> Update both integrations before recording decisions. Removing the adapter preserves those records.

## ⚡ Connect a project

Start in the root of a trusted Git project. Install [uv](https://docs.astral.sh/uv/) and Codex first.
Use a fresh sibling folder for the Python environment. Keep it while the project uses the integration.

If you installed the CLI from the README, skip the environment setup and choose a mode below.

**🪟 PowerShell**

```powershell
uv venv --python 3.11 ..\evospec-codex-venv
..\evospec-codex-venv\Scripts\Activate.ps1
uv pip install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@v0.20.0
```

**🐧 Bash**

```sh
uv venv --python 3.11 ../evospec-codex-venv
. ../evospec-codex-venv/bin/activate
uv pip install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@v0.20.0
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

Prefer the universal CLI for new work from source after v0.20.0. Keep the same project registration.
For published v0.20.0 or existing scripts, use the [Direct equivalents](standalone-cli.md#direct-migration).

Choose this mode for reads, plans, Task updates and review reports through the Codex shell.
Run these commands in the same environment you prepared above.

```sh
evospec integrate codex --direct --dry-run
evospec integrate codex --direct
evospec doctor
```

Look for `Codex readiness: READY (Direct, experimental)`. Start Codex at the project root with that
environment on `PATH`. The Codex shell must find the same `evospec`. Ask it to run
`evospec --client codex list --json` to check the connection. An empty project returns revision 0.
If the thread has no selection, use the list to identify the Feature before continuing.

🔎 **Is OpenCode's skill list empty?** It can take a moment to load the project.
[Check the same server](opencode.md#skill-discovery) for the skill under `.opencode/skills/`.

🔒 **Can read but can't save?** Changing directories in the shell does not expand the thread's
[write permissions](https://developers.openai.com/codex/permissions/). On `WRITE_PERMISSION_DENIED`

1. Open the same project folder as a writable workspace in Codex, or grant access to just that folder.
   Keep the original project in place. Copying its ledger breaks the project binding.
2. Run `evospec --client codex status --json` and check the Feature and revision. If the project is new or the
   thread has no selection, run `evospec --client codex list --json`.
3. Continue from that revision. If status shows `RECOVERY_REQUIRED`, inspect the pending change and
   follow the recovery instructions before making another edit.

🖐️ **What stays pending?** Direct previews protected changes. A chat reply, shell permission or
`direct decide` cannot approve them. Use a trusted host for project decisions, replacements, manual test
results, review verdicts, acceptance and closure.

### 🛑 Stop delivery

Use the protected Codex MCP decision form or the user's native OpenCode command to record
`CANCELED` or `NO_GO`. Direct can read the reason and history. Revisit the work as a new Feature.
See [discontinuation](agent-protocol.md#discontinuation).

### ✅ Is the work finished?

Run `evospec --client codex status --json` and check the Feature.

- 🔧 `technical_readiness` shows engineering blockers and the next step.
- 👤 `human_readiness` shows reviews and human acceptance.
- 🔒 `close_readiness` shows what still prevents closure.

For example, `COMPLETE` with acceptance `PENDING` means the engineering work is done.
Leave the Feature open for the decision and keep current evidence.
See [how readiness is calculated](agent-protocol.md#technical-readiness-and-human-decisions).

### 🧪 Capture a Python test result

Ask Codex to verify the Task after reporting the work. For example, “Run the bound export test
and reuse current evidence if available.” Direct supports trusted, self-contained Python
`unittest` modules that use only the standard library. It runs project code with host permissions.

Use `evospec --client codex test --revision N --data - --json` with the same four IDs as `verify_preflight`.
Direct chooses the module from the criterion and records the result automatically. Check
`observed_test.evidence_status` or `reused`. Unavailable results stay pending.
See [scope and limits](agent-protocol.md#observed-python-tests-in-direct).

<a id="routine-answers"></a>

### ⚙️ Project clarification policy

Refresh both integrations before saving new notes, observed evidence or decisions.
Older readers may reject that history even if you restore the original policy.

| Mode | What Direct does |
| --- | --- |
| `STANDARD` | Saves one answer at a time. This is the default. |
| `GROUPED` | Groups up to eight independent answers and reuses current agreements. |
| `EXPLICIT` | Leaves the clarification pending until protected confirmation. |

To change modes, look up the active Feature ID and revision. In OpenCode, run
`/evospec.policy GROUPED FEATURE_ID REVISION` yourself with those values.
In Codex MCP, confirm the `approval_policy` form. Direct can read the policy with
`evospec --client codex status --json`. The change affects the whole project.
[See the policy rules](agent-protocol.md#project-approval-policy-v1).

### 💬 Clarify in chat

Reply “CSV only” and ask to save it as a working note. Direct saves it without opening a dialog.
Codex and OpenCode show it as **agent-reported and unverified**. Use compatible versions of both
clients before saving your first note.

```powershell
$state = (evospec --client codex status --json | ConvertFrom-Json).continuity
$page = (evospec --client codex review $state.feature.id --view working_notes `
    --revision $state.revision --json | ConvertFrom-Json).continuity
@{
    feature_id = $page.feature_id
    note_basis = $page.note_basis
    question = 'Export format?'
    answer = 'CSV only'
} | ConvertTo-Json -Compress | evospec --client codex note --revision $page.revision --data - --json
```

To correct it, reread the page and add `supersedes` with the latest note ID.
Protected agreements take precedence. Use `change` to amend a requirement.
See [history and conflicts](agent-protocol.md#conversational-working-notes).

<a id="private-review"></a>

### 🖱️ One-click clarification · Windows experiment

You can confirm **one new Feature clarification** without MCP or Windows Hello. Use a trusted Python
installation of EvoSpec outside the project, a local mouse and the current Codex shell at the integrated
root. The shell needs access to the interactive desktop. Keep your usual security settings.

1. Check the selected Feature and the exact proposal. Only start when you are ready for a screen change.
2. In PowerShell 7, adapt the question and decision below. The private desktop appears for up to 35 seconds.

```powershell
$state = (evospec --client codex status --json | ConvertFrom-Json).continuity
$data = @{
    feature_id = $state.feature.id
    question = "Which export format will we use?"
    decision = "CSV only in this project."
} | ConvertTo-Json -Compress
$data | evospec direct confirm clarify --revision $state.revision --data -
evospec --client codex status --json
```

3. Check the project, Feature, revision, question, decision and files. Click **Confirm decision** once
   or press **Esc** to cancel. EvoSpec returns to your desktop and checks the proposal again before saving.
4. Verify the new revision and [decision history](agent-protocol.md#direct-clarification-history).
   `CONFIRMATION_REQUIRED` means nothing was saved or queued. If the shell blocks the switch, leave
   the decision pending. Never disable the sandbox or retry automatically.

🔎 A local click records the interaction. It cannot verify who clicked or protect against a compromised
host. Use compatible Core versions in both hosts. Older readers can reject the record.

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
